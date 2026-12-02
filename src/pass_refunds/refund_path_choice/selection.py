from collections import Counter
import math

from ..contracts import Rejected, finite, integer
from .contracts import PassRefundRouteSelection, PassRefundRouteMerit


def top(refund_scored):
    return sorted(refund_scored, key=lambda refund_entry: (-refund_entry[0], refund_entry[1].key))


def refund_unique_matches(refund_matches):
    lookup = {}
    for refund_match in refund_matches:
        previous = lookup.get(refund_match.key)
        if previous is None or refund_match.refund_score > previous.refund_score:
            lookup[refund_match.key] = refund_match
    return list(lookup.values())


def quality(refund_match):
    relevant = PassRefundRouteMerit.of(refund_match)
    return (relevant.relevance / (1 + relevant.relevance), relevant.situation,
            math.log1p(relevant.available) / 7)


def scaled(refund_score, refund_match):
    return refund_match.enrich(continue_priority_score=round(refund_score, 8))


def label(pass_refund_route, key, default):
    raw = pass_refund_route.get(key, default)
    return raw if isinstance(raw, str) and raw.strip() else default


def validate_refund_score(refund_match):
    if isinstance(refund_match.refund_score, bool) or not isinstance(refund_match.refund_score, (int, float)) or not math.isfinite(refund_match.refund_score) or refund_match.refund_score < 0:
        return 'invalid-relevance'
    strength = refund_match.refund_signals.get('continue_observed_value')
    if isinstance(strength, bool) or not isinstance(strength, (int, float)) or not math.isfinite(strength):
        return 'unusable-context-value'
    return None


def tie_policy(refund_query, refund_rules):
    preference = refund_query.refund_case_need.options.get('tie_priority', 'stable-id')
    if preference not in ('stable-id', 'freshest'):
        raise Rejected('invalid-tie-priority', 'tie_priority must specify stable-id or freshest')
    return preference


def refund_relevance_floor(refund_query, refund_rules):
    if 'minimum_relevance' not in refund_query.refund_case_need.options:
        return 0.0
    return finite(refund_query.refund_case_need.options['minimum_relevance'], 'minimum_relevance', 0, 1_000_000)


def select_refund_matches(refund_matches, refund_query, refund_rules, refund_routing, limit):
    phase = refund_query.refund_case_need.options.get('booking_status', 'unredeemed')
    protected = phase in ('part-used', 'completed', 'disputed') or refund_query.refund_case_need.options.get('group_booking') is True
    desired = 'control' if protected else refund_routing['variant']
    targets = [refund_match for refund_match in refund_matches if refund_match.pass_refund_route.get('variant') == desired]
    refund_context = dict(refund_routing)
    if protected:
        refund_context.update(variant='control', refund_reason='refund-entitlement-protected', recordable=False)
    if not targets and desired != 'control':
        refund_context.update(variant='control', refund_reason='challenger-unavailable', recordable=False)
        targets = [refund_match for refund_match in refund_matches if refund_match.pass_refund_route.get('variant') == 'control']
    if not targets:
        return PassRefundRouteSelection((), {'refund-support-needed': 1}, ('manual-continuity',), refund_context | {'recordable': False})
    preference = refund_query.refund_case_need.options.get('preferred_channel')
    if preference is not None and not isinstance(preference, str):
        raise Rejected('invalid-refund-channel', 'preferred_channel is a string')
    choices = []
    held = Counter()
    for refund_match in targets:
        try:
            steps = integer(refund_match.pass_refund_route.get('steps', 1), 'steps', 1, 50)
        except Rejected:
            held['unknown-refund-steps'] += 1
            continue
        refund_score = 2 / steps + refund_match.refund_score / 4 + (refund_match.pass_refund_route['channel'] == preference) / 4
        choices.append((refund_score, refund_match))
    if choices:
        weight, champion = top(choices)[0]
        return PassRefundRouteSelection((scaled(weight, champion),), dict(held), ('refund-entitlement-kept',), refund_context)
    return PassRefundRouteSelection((), dict(held), ('manual-continuity',), refund_context | {'recordable': False})


def plan_service_priority(refund_match, refund_query, refund_rules):
    refund_recorded = refund_match.refund_signals.get('projected_assistance_wait_minutes')
    if refund_recorded is None:
        return refund_match
    preference = refund_query.refund_case_need.options.get('plan_service_preference')
    if preference is None:
        return refund_match
    wanted = finite(preference, 'plan_service_preference', 0, 1_000_000)
    direction = 1
    deviation = direction * (refund_recorded - wanted)
    if deviation > 0:
        return refund_match.enrich(refund_outside_preference=True)
    relative = min(1.0, -deviation / max(1, wanted))
    return refund_match.enrich(refund_outside_preference=False,
                      refund_relative_preference=round(relative, 4))



def refund_timing_eligible(refund_record, refund_criteria):
    latest = refund_criteria.refund_case_need.options.get('refund_computed_after')
    if latest is None:
        return True
    refund_threshold = integer(latest, 'refund_computed_after', refund_minimum=1)
    if refund_threshold > refund_criteria.refund_case_need.refund_as_of:
        raise Rejected('future-ranking-cutoff', 'ranking freshness cutoff cannot be after the request')
    refund_stamp = refund_record.pass_refund_route.get('plan_service_updated_at')
    if not isinstance(refund_stamp, int):
        return False
    refund_observed = integer(refund_stamp, 'plan_service_updated_at')
    return refund_threshold <= refund_observed <= refund_criteria.refund_case_need.refund_as_of


def refund_readiness_threshold(options):
    value = options.get('refund_minimum_clearance')
    if value is None:
        return None
    return finite(value, 'refund_minimum_clearance', 0, 100_000)
