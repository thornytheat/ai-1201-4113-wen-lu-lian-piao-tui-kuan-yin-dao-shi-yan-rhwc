from tests.fixtures_local import CatalogCase
from pass_refunds.contracts import PassRefundRouteMatch
from pass_refunds.journey_recall_ticket.service import retrieve_pass_refund_routes
from pass_refunds.refund_eligibility.service import screen_pass_refund_routes, visible_pass_refund_routes
from pass_refunds.refund_exposure.service import context_for_pass_refund_routes
from pass_refunds.refund_path_choice.service import order_refund_matches
from pass_refunds.refund_exposure.contracts import PassRefundRouteContext
from pass_refunds.refund_rollouts.service import PassRefundRouteTraffic


class TestLiveSelection(CatalogCase):

    def ordered(self, **refund_changes):
        instructions = self.parse_refund_query(**refund_changes)
        refund_visible = visible_pass_refund_routes(self.refund_edition, instructions)[0]
        refund_matches = retrieve_pass_refund_routes(instructions, self.refund_edition, refund_visible)
        refund_eligible = screen_pass_refund_routes(refund_matches.refund_matches, instructions, self.refund_edition.refund_rules)
        with self.portal.refund_registry.refund_connections.transaction(write=True) as database:
            quoted = context_for_pass_refund_routes(refund_eligible.refund_eligible, instructions, self.refund_edition, PassRefundRouteTraffic(database))
        return order_refund_matches(quoted, instructions, self.refund_edition.refund_rules)

    def test_default_order_is_nonempty_and_unique(self):
        selected = self.ordered()
        self.assertTrue(selected.found)
        self.assertEqual(len(selected.found), len({refund_match.key for refund_match in selected.found}))

    def test_irrelevant_numeric_outlier_does_not_propagate(self):
        # TRAP-32: Invalid floating-point scores cannot enter ordering or JSON.
        refund_matches = PassRefundRouteContext((PassRefundRouteMatch(self.refund_record(), float('nan')),), {})
        refund_outcome = order_refund_matches(refund_matches, self.parse_refund_query(), self.refund_edition.refund_rules)
        self.assertFalse(refund_outcome.found)
        self.assertEqual(refund_outcome.holds['invalid-relevance'], 1)

    def test_empty_candidates_preserve_route_metadata(self):
        state = PassRefundRouteContext((), {}, {'variant': 'control'})
        refund_result = order_refund_matches(state, self.parse_refund_query(), self.refund_edition.refund_rules)
        self.assertEqual(refund_result.route, {'variant': 'control'})
        self.assertFalse(refund_result.found)

    def test_request_floor_can_disqualify_results(self):
        state = self.ordered(options={'minimum_relevance': 100_000})
        self.assertFalse(state.found)
        self.assertIn('insufficient-relevance', state.holds)

    def test_output_order_is_stable_across_identical_requests(self):
        original = self.ordered()
        another = self.ordered()
        self.assertEqual([refund_match.key for refund_match in original.found], [refund_match.key for refund_match in another.found])

    def test_selected_items_are_traceable_to_scored_candidates(self):
        selected = self.ordered()
        for refund_result in selected.found:
            self.assertIsInstance(refund_result.refund_signals['continue_priority_score'], float)
            self.assertGreater(refund_result.pass_refund_route['_revision'], 0)

    def test_preference_changes_actual_business_selection(self):
        changed = self.ordered(options={'booking_status': 'part-used'})
        self.assertEqual(changed.route['variant'], 'control')
        self.assertFalse(changed.route['recordable'])
