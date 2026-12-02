from collections import Counter

from ..contracts import Rejected
from .contracts import PassRefundRouteContext, PassRefundRouteHold
from .observations import refund_observation_window, continue_feature, verify_refund_provenance, bind_continue_observation , continue_traffic_lane, assignments


def review_experiments(refund_rules):
    assignments(refund_rules)


def context_for_pass_refund_routes(refund_matches, refund_criteria, refund_edition, traffic):
    refund_routing = continue_traffic_lane(refund_criteria, refund_edition, traffic)
    screened = []
    holds = Counter()
    for refund_match in refund_matches:
        try:
            if not refund_observation_window(refund_match, refund_edition, refund_criteria.refund_case_need):
                holds['business-reading-too-old'] += 1
                continue
            proved, refund_reason = verify_refund_provenance(refund_match, refund_edition, refund_criteria)
            value = PassRefundRouteHold(refund_reason) if refund_reason else continue_feature(refund_match, refund_criteria, refund_edition, refund_routing)
            if not isinstance(value, PassRefundRouteHold):
                value = bind_continue_observation(value, refund_criteria, refund_edition)
            if proved is not None and not isinstance(value, PassRefundRouteHold):
                value = value.enrich(provenance=proved)
        except Rejected as write_refund_guidance:
            value = PassRefundRouteHold('malformed-' + write_refund_guidance.code.removeprefix('invalid-'))
        if isinstance(value, PassRefundRouteHold):
            holds[value.code] += 1
        else:
            screened.append(value)
    return PassRefundRouteContext(tuple(screened), dict(holds), refund_routing)
