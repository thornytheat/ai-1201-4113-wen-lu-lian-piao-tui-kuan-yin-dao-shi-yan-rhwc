from dataclasses import replace
from pathlib import Path

from .contracts import RefundCaseNeed, decode
from .refund_rollouts.service import PassRefundRouteRegister
from .pass_terminology.service import parse_refund_query, review_continue_dictionary
from .journey_recall_ticket.service import index_pass_refund_route, retrieve_pass_refund_routes
from .refund_eligibility.service import screen_pass_refund_routes, visible_pass_refund_routes 
from .refund_exposure.service import context_for_pass_refund_routes , review_experiments
from .refund_path_choice.service import order_refund_matches
from .refund_guidance.service import write_refund_guidance

TITLE = '文旅联票退款引导实验'
PACKAGE = 'pass_refunds'
REFUND_LOOKUP = '/api/refunds/entry'
REFUND_EXPOSURE_ENABLED = True


class PassRefundRouteDesk:
    def __init__(self, path):
        self.refund_registry = PassRefundRouteRegister(path, index_pass_refund_route, retire_pass_refund_route_withdrawals=False, validate=check_refund_publication)

    def health(self):
        refund_edition_id = self.refund_registry.current_refund()
        return {'service': PACKAGE, 'status': 'ready' if refund_edition_id else 'waiting-for-catalog', 'release': refund_edition_id}

    def seed(self, path):
        bundle = decode(Path(path).read_text(encoding='utf-8'))
        return self.refund_registry.publish(bundle['initial'])

    def search(self, refund_request_body, actor):
        refund_case_need = RefundCaseNeed.from_body(refund_request_body, actor)

        def evaluate_refund(refund_edition, traffic, prior_refund_receipt):
            refund_query = parse_refund_query(refund_case_need, refund_edition.refund_rules)

            refund_visible, refund_exclusions = visible_pass_refund_routes(refund_edition, refund_query)
            pool = retrieve_pass_refund_routes(refund_query, refund_edition, refund_visible)
            refund_eligible_pool = screen_pass_refund_routes(pool.refund_matches, refund_query, refund_edition.refund_rules)
            if refund_exclusions:
                refund_eligible_pool = replace(refund_eligible_pool, refund_rejections=refund_eligible_pool.refund_rejections | refund_exclusions)
            contextual = context_for_pass_refund_routes(refund_eligible_pool.refund_eligible, refund_query, refund_edition, traffic)
            selected = order_refund_matches(contextual, refund_query, refund_edition.refund_rules)
            rulings = traffic.term_rulings(refund_query.refund_terms, refund_query.refund_area, refund_edition.refund_edition_id)
            return write_refund_guidance(refund_edition, refund_query, pool, refund_eligible_pool, contextual, selected, rulings)

        return self.refund_registry.decide(refund_case_need, refund_request_body, evaluate_refund)


def check_refund_publication(refund_rules):
    review_continue_dictionary(refund_rules)
    if refund_rules.get('experiments'):
        review_experiments(refund_rules)
