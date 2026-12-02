from .contracts import PassRefundRouteRecall, PassRefundRouteIndex, checked_refund_matches, index_pass_refund_route as index_pass_refund_route, permitted_sources
from .matching import refund_field_presence, cap, find_pass_refund_routes, pass_refund_route_sources


def retrieve_pass_refund_routes(refund_criteria, refund_edition, visible_pass_refund_routes):
    refund_scope = permitted_sources(visible_pass_refund_routes, refund_criteria, refund_edition.refund_rules)
    refund_options = pass_refund_route_sources(refund_scope, refund_criteria.refund_case_need, refund_edition.refund_rules)
    refund_index = PassRefundRouteIndex.refund_scope(refund_field_presence(refund_options, refund_criteria.refund_case_need), refund_edition.postings)
    if refund_criteria.write_refund_guidance:
        return PassRefundRouteRecall((), len(refund_index.pass_refund_route_records), refund_index.bad)
    refund_options = find_pass_refund_routes(refund_criteria, refund_index, refund_edition.refund_rules)
    refund_verified = tuple(checked_refund_matches(refund_options))
    return PassRefundRouteRecall(refund_verified[:cap(refund_edition.refund_rules)], len(refund_index.pass_refund_route_records), refund_index.bad)
