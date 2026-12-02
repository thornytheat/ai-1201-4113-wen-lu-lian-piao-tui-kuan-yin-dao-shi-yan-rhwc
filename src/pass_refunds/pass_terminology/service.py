from ..contracts import Rejected
from .contracts import RefundCaseNeedQuery, allow_required_terms, read_refund_case_need, review_areas, start
from .formulation import apply, dictionary


def review_continue_dictionary(refund_rules):
    dictionary(refund_rules)
    review_areas(refund_rules)
    allow_required_terms(frozenset(), refund_rules)


def parse_refund_query(refund_case_need, refund_rules):
    refund_draft, required = start(refund_case_need, refund_rules)
    apply(refund_draft, refund_case_need, refund_rules)
    allowed = review_areas(refund_rules)
    allow_required_terms(required, refund_rules)
    if refund_draft.refund_area and allowed and refund_draft.refund_area not in allowed:
        raise Rejected('unknown-area', f'{refund_draft.refund_area} is outside published coverage')
    if not refund_draft.refund_terms and not refund_draft.write_refund_guidance:
        raise Rejected('empty-terms', 'query contains no searchable terms')
    unique_terms = tuple(dict.fromkeys(refund_draft.refund_terms))
    if len(unique_terms) > 48:
        raise Rejected('too-many-terms', 'at most 48 distinct search terms are allowed')
    return RefundCaseNeedQuery(refund_case_need, unique_terms, refund_draft.refund_area, refund_draft.refund_minimum, required,
                       tuple(refund_draft.refund_changes), refund_draft.endpoints, refund_draft.followup, refund_draft.write_refund_guidance, read_refund_case_need(refund_case_need.options))
