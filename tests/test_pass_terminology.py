from tests.fixtures_local import CatalogCase
from pass_refunds.contracts import RefundCaseNeed, Rejected
from pass_refunds.pass_terminology.service import parse_refund_query, review_continue_dictionary
from pass_refunds.pass_terminology.formulation import lex


class TestQueryIntake(CatalogCase):

    def test_query_normalizes_to_search_terms(self):
        packet = self.parse_refund_query()
        self.assertIn('heritage', packet.refund_terms)
        self.assertEqual(packet.refund_area, 'bundle')

    def test_request_limits_reject_boolean_values(self):
        with self.assertRaises(Rejected) as fault:
            self.parse_refund_query(limit=True)
        self.assertEqual(fault.exception.code, 'invalid-integer')

    def test_area_scope_is_validated(self):
        with self.assertRaises(Rejected) as fault:
            self.parse_refund_query(options={'product': 'outside-registry'})
        self.assertIn(fault.exception.code, ('unknown-area', 'conflicting-area'))

    def test_measurement_request_contract(self):
        packet = self.parse_refund_query(options={'refund_case_need': {'refund_service_pct': 10}})
        self.assertEqual(packet.refund_constraints, {'refund_service_pct': 10.0})
        with self.assertRaises(Rejected):
            self.parse_refund_query(options={'refund_case_need': {'unpublished_dimension': 10}})

    def test_offsets_point_back_to_original_input(self):
        # TRAP-45: Unicode normalization may change glyphs without moving the original span.
        raw = '🔥 Ｂirch cáfe ﬁttings'
        parsed = lex(raw)
        self.assertEqual(parsed[0].text, 'birch')
        self.assertEqual(raw[parsed[0].start:parsed[0].end], 'Ｂirch')
        self.assertEqual(parsed[-1].text, 'fittings')

    def test_numeric_identifier_cannot_be_normalized_away(self):
        with self.assertRaises(Rejected) as fault:
            review_continue_dictionary(self.refund_edition.refund_rules | {'refund_case_need_aliases': {'case 110': 'case'}})
        self.assertEqual(fault.exception.code, 'protected-model-code')

    def test_longest_rule_wins_without_recursive_expansion(self):
        policy = self.refund_edition.refund_rules | {'refund_case_need_aliases': {'rotary': 'fitting', 'rotary lock': 'retainer', 'retainer': 'catch'}}
        raw = RefundCaseNeed.from_body(self.refund_request_body(refund_query_value='rotary lock'), self.reader)
        plan = parse_refund_query(raw, policy)
        self.assertEqual(plan.refund_terms, ('retainer',))
        self.assertEqual(plan.refund_changes[0]['before'], 'rotary lock')
