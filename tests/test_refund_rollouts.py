from tests.fixtures_local import CatalogCase
from pass_refunds.contracts import Rejected
from pass_refunds.portal import PassRefundRouteDesk


class TestReleaseLedger(CatalogCase):

    def test_publications_advance_and_retry_is_idempotent(self):
        options = {'settings': {'review_note': 'verified by steward'}}
        once = self.amend_refund(**options)
        repeated = self.amend_refund(**options)
        self.assertEqual(once, repeated)
        self.assertEqual(self.portal.refund_registry.current_refund(), 2)

    def test_operation_key_cannot_describe_two_amendments(self):
        self.amend_refund(refund_rules={'review_note': 'first'})
        with self.assertRaisesRegex(Rejected, r'[Oo]peration|identifier|token'):
            self.amend_refund(refund_rules={'review_note': 'changed'})

    def test_release_restores_previous_postings(self):
        # TRAP-54: A historical edition must pair records with its own index.
        key = self.first['id']
        cue = 'backdated-phrase'
        self.amend_refund(upsert=[self.first | {'pass_refund_route_terms': [cue]}])
        self.assertIn(key, self.portal.refund_registry.refund_snapshot().postings[cue])
        self.assertNotIn(cue, self.portal.refund_registry.refund_snapshot(1).postings)
        restore = self.portal.refund_registry.rollback({'base': 2, 'to': 1, 'operation_id': 'restore-postings'})
        self.assertEqual(restore['revision'], 3)
        self.assertNotIn(cue, self.portal.refund_registry.refund_snapshot().postings)

    def test_permanent_withdrawal_survives_rollback(self):
        key = self.first['id']
        self.amend_refund(ban=[key])
        self.portal.refund_registry.rollback({'base': 2, 'to': 1, 'operation_id': 'restore-others'})
        self.assertNotIn(key, {pass_refund_route['id'] for pass_refund_route in self.portal.refund_registry.refund_snapshot().pass_refund_route_records})
        self.assertNotIn(key, {pass_refund_route['id'] for pass_refund_route in self.portal.refund_registry.refund_snapshot(1).pass_refund_route_records})

    def test_two_writers_cannot_both_advance_same_base(self):
        from concurrent.futures import ThreadPoolExecutor

        def write(name):
            try:
                return self.amend_refund(operation_id=name, refund_rules={'revision_writer': name})['revision']
            except Rejected as error:
                return error.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            refund_observed = set(pool.map(write, ('publisher-a', 'publisher-b')))
        self.assertEqual(refund_observed, {2, 'stale-base'})

    def test_new_process_recovers_same_release_data(self):
        self.amend_refund(refund_rules={'verified': True})
        refund_window = PassRefundRouteDesk(self.path).refund_registry.refund_snapshot()
        self.assertEqual(refund_window.refund_edition_id, 2)
        self.assertIs(refund_window.refund_rules['verified'], True)

    def test_bad_amendment_rolls_back_atomically(self):
        item = self.first | {'pass_refund_route_terms': ['removed marker']}
        with self.assertRaises(Rejected):
            self.amend_refund(upsert=[item], refund_rules={'refund_case_need_aliases': {'part 420': 'no-model'}})
        self.assertEqual(self.portal.refund_registry.current_refund(), 1)
        self.assertNotIn('removed', self.portal.refund_registry.refund_snapshot().postings)
