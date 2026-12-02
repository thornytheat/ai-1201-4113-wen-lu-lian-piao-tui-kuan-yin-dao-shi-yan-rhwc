from tests.fixtures_local import CatalogCase
from dataclasses import replace
from pass_refunds.contracts import PassRefundRouteMatch, Rejected
from pass_refunds.refund_exposure.observations import continue_feature, verify_refund_provenance, bind_continue_observation, assignments


class TestOperationalSignals(CatalogCase):

    def run_feature(self, pass_refund_route=None, refund_signals=None, **options):
        original = self.refund_record() if pass_refund_route is None else pass_refund_route
        return continue_feature(PassRefundRouteMatch(original, 1.0, ('text',), refund_signals or {}), self.parse_refund_query(**options), self.refund_edition,
                       {'variant': original.get('variant', 'control'), 'reason': 'assigned'})

    def test_invalid_source_clock_is_excluded(self):
        # TRAP-42: An arrival or observation after the request cannot affect serving.
        refund_stamp = {'publisher': 'local-steward', 'recorded_at': self.refund_as_of+1, 'batch': 2}
        item = PassRefundRouteMatch(self.refund_record() | {'continue_published_signal': refund_stamp}, 1.0)
        refund_record, refund_blocked = verify_refund_provenance(item, self.refund_edition, self.parse_refund_query())
        self.assertIsNone(refund_record)
        self.assertEqual(refund_blocked, 'signal-provenance-from-future')

    def test_future_business_reading_cannot_inflate_current_measurement(self):
        raw = self.refund_record() | {'plan_service_updated_at': self.refund_as_of + 50}
        refund_selection = bind_continue_observation(PassRefundRouteMatch(raw, 1.0), self.parse_refund_query(), self.refund_edition)
        self.assertIsNone(refund_selection.refund_signals['projected_assistance_wait_minutes'])

    def test_operational_observation_binds_row_and_rule_versions(self):
        measured = bind_continue_observation(PassRefundRouteMatch(self.refund_record(), 1.0), self.parse_refund_query(), self.refund_edition)
        self.assertEqual(measured.refund_signals['pass_refund_route_evidence'][0]['release'], 1)
        self.assertEqual(measured.refund_signals['pass_refund_route_evidence'][0]['batch'], 'readings-1')
        self.assertIsNotNone(measured.refund_signals['projected_assistance_wait_minutes'])

    def test_optional_publisher_policy_fails_closed(self):
        policy = replace(self.refund_edition, refund_rules=self.refund_edition.refund_rules | {'require_provenance': True})
        _, refund_reason = verify_refund_provenance(PassRefundRouteMatch(self.refund_record(), 1.0), policy, self.parse_refund_query())
        self.assertEqual(refund_reason, 'signal-provenance-missing')

    def test_invalid_numeric_observation_is_rejected(self):
        malformed = self.refund_record() | {'refund_service_pct': 'broken units'}
        with self.assertRaises(Rejected):
            bind_continue_observation(PassRefundRouteMatch(malformed, 1.0), self.parse_refund_query(), self.refund_edition)

    def test_ranges_with_one_shared_bucket_fail_configuration(self):
        plan = dict(self.refund_edition.refund_rules['experiments'])
        left, right = plan['ranges']
        plan['ranges'] = [left, right | {'start': left['end']-1}]
        with self.assertRaises(Rejected) as failure:
            assignments(self.refund_edition.refund_rules | {'experiments': plan})
        self.assertEqual(failure.exception.code, 'experiment-overlap')
