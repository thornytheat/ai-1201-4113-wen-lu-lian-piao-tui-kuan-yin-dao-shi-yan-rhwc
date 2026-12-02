from collections import Counter
from decimal import Decimal, ROUND_HALF_UP

from ..contracts import Rejected
from .contracts import RefundGuidance, SUBJECT_FIELD


def title_row(item):
    return {SUBJECT_FIELD: item.key, 'refund_caption': item.pass_refund_route['refund_caption'], 'row_version': item.pass_refund_route['_revision'],
            'recall_channels': list(item.refund_channels), 'order_score': item.refund_signals['continue_priority_score']}


def cash(value):
    return str(Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def reconcile_reasons(refund_options, screened, refund_context, refund_selection):
    refund_rejections = Counter(screened.refund_rejections)
    refund_rejections.update(refund_context.held)
    refund_rejections.update(refund_selection.holds)
    if refund_options.malformed:
        refund_rejections['unindexable-label'] += refund_options.malformed
    return dict(sorted(refund_rejections.items()))


def refund_proof_marker(refund_match):
    return { 'context': refund_match.refund_signals['continue_observation_mode'], 'checks': list(refund_match.refund_signals.get('checks', ())) }


def handoff_note(refund_edition, refund_query, items, refund_rejections):
    messages = refund_edition.refund_rules.get('continue_handoff_directory', {})
    if not isinstance(messages, dict):
        raise Rejected('invalid-handoff-rules', 'handoff_messages must be an object')
    if items:
        return None
    action = None
    if refund_query.write_refund_guidance in messages:
        action = messages[refund_query.write_refund_guidance]
    else:
        for code, _ in Counter(refund_rejections).most_common():
            if code in messages:
                action = messages[code]
                break
    if action is None:
        action = messages.get('default')
    if action is None:
        return None
    if not isinstance(action, dict) or set(action) != {'team', 'action'} or any(
        not isinstance(value, str) or not 0 < len(value) < 200 for value in action.values()
    ):
        raise Rejected('invalid-handoff-rules', 'a handoff requires a team and action')
    return action


def format_refund_guidance(refund_selection, refund_query, refund_edition):
    refund_routing = dict(refund_selection.route)
    items = []
    for refund_match in refund_selection.found:
        path = refund_match.pass_refund_route.get('target')
        if not isinstance(path, str) or not path.startswith('/refund/') or chr(92) in path:
            raise Rejected('invalid-refund-path', 'refund channel must stay within the service')
        if refund_match.pass_refund_route.get('variant') != refund_routing.get('variant'):
            raise Rejected('refund-channel-mismatch', 'selected route differs from its traffic assignment', 500)
        items.append(title_row(refund_match) | {'next_step': path, 'entry_channel': refund_match.pass_refund_route['channel'],
                                       'estimated_steps': refund_match.pass_refund_route.get('steps', 1),
                                       'variant': refund_routing['variant']})
    refund_decision = refund_query.refund_case_need.options.get('booking_status', 'unredeemed')
    if not items:
        refund_routing.update(recordable=False)
    return RefundGuidance(items, {'experiment': refund_routing, 'redemption_status': refund_decision,
                          'entitlement_changed': False, 'manual_channel_available': not items or refund_routing['variant'] == 'control'})


def document_refund_evidence(records, selected):
    decisions = {refund_match.key: refund_match for refund_match in selected}
    for item in records:
        handle = item[SUBJECT_FIELD]
        refund_verified = decisions.get(handle)
        if refund_verified is None:
            raise Rejected('unknown-refund-decision', 'a receipt refers to a record outside the selected set', 500)
        lineage = refund_verified.refund_signals.get('pass_refund_route_evidence', [])
        value = refund_verified.refund_signals.get('projected_assistance_wait_minutes')
        if value is None:
            continue
        refund_version = refund_verified.refund_signals['continue_rules_release']
        item['refund_context'] = {
            'projected_assistance_wait_minutes': value, 'unit': refund_verified.refund_signals['continue_measure_unit'],
            'rules_revision': refund_version, 'source_observations': lineage,
        }


def plan_service_report(refund_docket, refund_selection, refund_query, refund_edition):
    selected = {refund_match.key: refund_match for refund_match in refund_selection.found}
    event = refund_docket.extra['experiment']
    assistance = {}
    for refund_record in refund_docket.items:
        channel = selected[refund_record[SUBJECT_FIELD]]
        assistance = {'channel': channel.key, 'accepted_redemption_statuses': channel.pass_refund_route['redemption_statuses'],
                      'refund_maximum_age_s': channel.pass_refund_route['maximum_booking_age'],
                      'manual_group_supported': channel.pass_refund_route['group_supported']}
    return {'available_continuity': assistance, 'out_of_experiment': not event['recordable'],
            'assistance_options': ['/refund/call-desk', '/refund/write-support']}



def refund_release_consistency(items, refund_edition_id):
    superseded = []
    for item in items:
        updated = item['row_version']
        if updated > refund_edition_id:
            raise Rejected('future-receipt-row', 'a result cannot refer to a row from a future publication', 500)
        if updated < refund_edition_id:
            superseded.append(item[SUBJECT_FIELD])
    return {'unchanged_refund_keys': sorted(superseded), 'last_rule_release': refund_edition_id}
