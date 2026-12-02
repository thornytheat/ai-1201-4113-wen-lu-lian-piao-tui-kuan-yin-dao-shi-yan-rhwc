from collections import Counter

from ..contracts import Rejected
from .contracts import PassRefundRouteSelection
from .selection import refund_timing_eligible, refund_readiness_threshold, refund_relevance_floor, select_refund_matches, validate_refund_score, tie_policy, refund_unique_matches, plan_service_priority


def order_refund_matches(refund_context, refund_query, refund_rules):
    valid = []
    refund_omitted = Counter()
    refund_threshold = refund_relevance_floor(refund_query, refund_rules)
    clearance = refund_readiness_threshold(refund_query.refund_case_need.options)
    for refund_match in refund_unique_matches(refund_context.refund_matches):
        write_refund_guidance = validate_refund_score(refund_match)
        if write_refund_guidance:
            refund_omitted[write_refund_guidance] += 1
        elif not refund_timing_eligible(refund_match, refund_query):
            refund_omitted['older-than-requested-observation'] += 1
        elif clearance is not None and (refund_match.refund_signals.get('continue_clearance_quantity') or 0) < clearance:
            refund_omitted['requested-clearance-unavailable'] += 1
        elif refund_match.refund_score < refund_threshold:
            refund_omitted['insufficient-relevance'] += 1
        else:
            refund_option = plan_service_priority(refund_match, refund_query, refund_rules)
            if refund_option.refund_signals.get('refund_outside_preference'):
                refund_omitted['refund-request-preference'] += 1
            else:
                valid.append(refund_option)
    limit = refund_query.refund_case_need.limit
    if not valid:
        return PassRefundRouteSelection((), dict(refund_omitted), ('no-eligible-candidates',), refund_context.refund_decision)
    refund_outcome = select_refund_matches(valid, refund_query, refund_rules, refund_context.refund_decision, limit)
    refund_priority = tie_policy(refund_query, refund_rules)
    found = refund_outcome.found
    if refund_priority == 'freshest' and len(found) > 1 and len({refund_match.refund_signals['continue_priority_score'] for refund_match in found}) == 1:
        found = tuple(sorted(found, key=lambda refund_match: (-refund_match.pass_refund_route['_revision'], refund_match.key)))
    returned = {refund_match.key for refund_match in found}
    refund_eligible = {refund_match.key for refund_match in valid}
    if len(returned) != len(refund_outcome.found) or len(returned) > limit or not returned <= refund_eligible:
        raise Rejected('invalid-selection-set', 'selection violated uniqueness, capacity or eligibility', 500)
    refund_omitted.update(refund_outcome.holds)
    return PassRefundRouteSelection(found, dict(refund_omitted), refund_outcome.notes, refund_outcome.route)
