from tests.fixtures_local import CatalogCase
from dataclasses import replace
from pass_refunds.contracts import Rejected
from pass_refunds.journey_recall_ticket.service import index_pass_refund_route, retrieve_pass_refund_routes
from pass_refunds.refund_eligibility.service import visible_pass_refund_routes


class TestRetrieval(CatalogCase):

    def gathered(self, **refund_changes):
        plan = self.parse_refund_query(**refund_changes)
        return retrieve_pass_refund_routes(plan, self.refund_edition, visible_pass_refund_routes(self.refund_edition, plan)[0]).refund_matches

    def test_query_returns_candidates_with_recall_channels(self):
        refund_matches = self.gathered()
        self.assertTrue(refund_matches)
        self.assertTrue(all(refund_option.refund_channels for refund_option in refund_matches))

    def test_permuting_visible_records_keeps_same_order(self):
        # TRAP-53: Result order must be invariant to source batch order.
        plan = self.parse_refund_query()
        refund_visible = visible_pass_refund_routes(self.refund_edition, plan)[0]
        normal = retrieve_pass_refund_routes(plan, self.refund_edition, refund_visible)
        permuted = retrieve_pass_refund_routes(plan, self.refund_edition, refund_visible[::-1])
        self.assertEqual([(refund_match.key, refund_match.refund_score) for refund_match in normal.refund_matches], [(refund_match.key, refund_match.refund_score) for refund_match in permuted.refund_matches])

    def test_index_drops_invalid_index_fields_but_keeps_other_terms(self):
        source = self.first | {'pass_refund_route_terms': ['Abert', None, 13], 'text': 'Abert'}
        self.assertEqual(index_pass_refund_route(source)['abert'], 2)

    def test_out_of_catalog_supply_source_is_rejected(self):
        with self.assertRaises(Rejected) as fault:
            self.gathered(options={'refund_ticket_class_filter': ['not-on-register']})
        self.assertEqual(fault.exception.code, 'unregistered-refund-origin')

    def test_invalid_recall_capacity_cannot_silently_hide_candidates(self):
        instructions = self.parse_refund_query()
        invalid = replace(self.refund_edition, refund_rules=self.refund_edition.refund_rules | {'recall_limit': 0})
        with self.assertRaises(Rejected):
            retrieve_pass_refund_routes(instructions, invalid, visible_pass_refund_routes(self.refund_edition, instructions)[0])

    def test_query_with_no_hits_has_no_arbitrary_fallback_candidate(self):
        self.assertFalse(self.gathered(refund_query_value='cobaltbramble'))

    def test_geography_radius_is_a_hard_boundary(self):
        self.assertFalse(self.gathered(options={'origin': [50_000, 50_000], 'radius': 40}))
