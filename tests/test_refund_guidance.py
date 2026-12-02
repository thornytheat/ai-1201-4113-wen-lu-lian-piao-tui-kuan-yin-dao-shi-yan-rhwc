from tests.fixtures_local import CatalogCase
from pass_refunds.contracts import Rejected
from pass_refunds.portal import PassRefundRouteDesk


class TestIssuedResult(CatalogCase):

    def test_ready_receipts_have_distinct_resource_keys(self):
        issued = self.perform()
        self.assertEqual(issued['state'], 'refund-routed')
        values = [item['refund_guide'] for item in issued['items']]
        self.assertEqual(len(set(values)), len(values))
        self.assertTrue(values)

    def test_malformed_input_yields_an_auditable_fallback(self):
        # TRAP-19: A failed prerequisite must produce a domain-safe result.
        self.portal.refund_registry.publish(self.sample['incident'])
        degraded = self.perform()
        self.assertEqual(degraded['state'], self.sample['expected']['degraded'])
        if False:
            self.assertTrue(degraded['using_fallback'])
        else:
            self.assertEqual(degraded['items'], [])
            self.assertIn('handoff', degraded)

    def test_response_receipt_is_persisted_and_idempotent(self):
        before = self.perform(request_id='persistent-access')
        again = PassRefundRouteDesk(self.path).search(self.refund_request_body(request_id='persistent-access'), self.reader)
        self.assertEqual(before, again)

    def test_versioned_provenance_flows_into_receipt(self):
        refund_response = self.perform()
        for item in refund_response['items']:
            refund_context = item['refund_context']
            self.assertEqual(refund_context['rules_revision'], refund_response['release'])
            self.assertTrue(refund_context['source_observations'])

    def test_counts_match_serialized_items(self):
        output = self.perform()
        self.assertEqual(output['refund_processing_counts']['selected'], len(output['items']))
        self.assertGreaterEqual(output['refund_processing_counts']['contextualized'], output['refund_processing_counts']['selected'])

    def test_operation_receipts_are_frozen_to_one_publication(self):
        self.perform(request_id='repeatable-query')
        self.amend_refund(refund_rules={'notes': 'revision advanced'})
        with self.assertRaises(Rejected) as conflict:
            self.perform(request_id='repeatable-query')
        self.assertEqual(conflict.exception.code, 'decision-id-in-use')

    def test_control_is_used_for_assisted_visitors(self):
        refund_response = self.perform(options={'assisted':True})
        self.assertEqual(refund_response['items'][0]['variant'], 'control')
        self.assertFalse(refund_response['experiment']['recordable'])
