from tests.fixtures_local import CatalogCase
from pass_refunds.refund_eligibility.conditions import check_refund_eligibility


class TestEligibility(CatalogCase):

    def evaluate_refund(self, refund_record=None, **refund_changes):
        return check_refund_eligibility(self.refund_record() if refund_record is None else refund_record, self.parse_refund_query(**refund_changes), self.refund_edition.refund_rules)

    def test_effective_window_uses_exclusive_end(self):
        end = self.refund_record()['pass_refund_route_live_until']
        self.assertEqual(self.evaluate_refund(refund_as_of=end).code, 'outside-effective-window')

    def test_missing_operational_state_never_defaults_open(self):
        broken = dict(self.refund_record())
        del broken['refund_state']
        self.assertEqual(self.evaluate_refund(broken).code, 'malformed-state')

    def test_malformed_dates_are_masked_independently(self):
        # TRAP-44: The broken record cannot poison or pass the eligible set.
        refund_match = self.refund_record() | {'pass_refund_route_live_from': 'late'}
        self.assertEqual(self.evaluate_refund(refund_match).code, 'malformed-integer')
        self.assertTrue(self.evaluate_refund().usable)

    def test_unexpected_area_does_not_pass(self):
        notice = self.refund_record() | {'area': 'unserved'}
        self.assertEqual(self.evaluate_refund(notice).code, 'out-of-area')

    def test_operator_hold_expires_at_upper_boundary(self):
        refund_active = {'code': 'close-for-review', 'from': self.refund_as_of-1, 'until': self.refund_as_of+50}
        item = self.refund_record() | {'pass_refund_route_holds': [refund_active]}
        self.assertEqual(self.evaluate_refund(item).code, 'operator-hold')
        self.assertTrue(self.evaluate_refund(item, refund_as_of=self.refund_as_of+50).usable)

    def test_missing_required_clearance_is_visible_as_a_hold(self):
        refund_query_value = self.parse_refund_query()
        rule = self.refund_edition.refund_rules | {'clearance_version': 8}
        self.assertEqual(check_refund_eligibility(self.refund_record(), refund_query_value, rule).code, 'clearance-version-unavailable')

    def test_domain_operational_rule(self):
        self.assertEqual(self.evaluate_refund(self.refund_record(), options={'booking_age': 9_000_000}).code, 'refund-window-elapsed')
