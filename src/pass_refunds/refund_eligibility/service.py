from collections import Counter

from .contracts import PassRefundRouteScreening
from .conditions import check_refund_eligibility 


def visible_pass_refund_routes(refund_edition, refund_query):
    return refund_edition.pass_refund_route_records, {}


def review_refund_match(refund_match, refund_query, refund_rules):
    return check_refund_eligibility(refund_match.pass_refund_route, refund_query, refund_rules)


def screen_pass_refund_routes(refund_matches, refund_query, refund_rules):
    refund_rejections = Counter()
    refund_eligible_pool = []
    for refund_match in refund_matches:
        refund_verdict = review_refund_match(refund_match, refund_query, refund_rules)
        if refund_verdict.usable:
            refund_eligible_pool.append(refund_match.enrich(continue_clearance_quantity=refund_verdict.quantity, checks=refund_verdict.details))
        else:
            refund_rejections[refund_verdict.code] += 1
    return PassRefundRouteScreening(tuple(refund_eligible_pool), dict(refund_rejections))


def refund_eligibility_summary(refund_result):
    return {'eligible': len(refund_result.refund_eligible), 'excluded': sum(refund_result.refund_rejections.values()),
            'reason_codes': tuple(sorted(refund_result.refund_rejections))}
