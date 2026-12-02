import copy

from tests.fixtures_local import CatalogCase
from pass_refunds.contracts import Rejected
from pass_refunds.refund_rollouts.term_rulings import IN_AREA, OUT_OF_AREA, WITHDRAWN


class TestRevocationAndTermRulings(CatalogCase):
    """End-to-end rules for revoking a mistaken refund entry and reconciling
    the same term across regions and releases."""

    TERM = 'mistaken-coin'

    def _row(self, key, area, terms=None, state='open'):
        record = copy.deepcopy(self.first)
        record.update({
            'id': key, 'area': area, 'channel': key, 'target': f'/refund/{key}',
            'refund_caption': f'{key} caption', 'refund_state': state,
            'pass_refund_route_terms': list(terms or [self.TERM]),
            'pass_refund_route_facets': list(terms or [self.TERM]),
            'variant': 'control',
        })
        return record

    def _query(self, term, area, request_id, revision=None):
        body = self.refund_request_body(refund_query_value=term,
                                        options={'product': area, 'visitor': 'walkthrough-customer'},
                                        request_id=request_id)
        if revision is not None:
            body['revision'] = revision
        return body

    def _publish(self, base, operation_id, **changes):
        return self.portal.refund_registry.publish({'base': base, 'operation_id': operation_id} | changes)

    def _ruling(self, response, term=TERM):
        rulings = [ruling for ruling in response['term_rulings'] if ruling['term'] == term]
        self.assertEqual(len(rulings), 1)
        return rulings[0]

    def test_revocation_keeps_later_entries_and_retry_adds_no_release(self):
        self._publish(1, 'mispublish', upsert=[self._row('mistaken-entry', 'single')])
        self._publish(2, 'later-entry', upsert=[self._row('later-entry', 'bundle', ['museum pass'])])
        revoke = {'remove': ['mistaken-entry']}
        first = self._publish(3, 'revoke-mistake', **revoke)
        repeated = self._publish(3, 'revoke-mistake', **revoke)
        self.assertEqual(first, repeated)
        self.assertEqual(self.portal.refund_registry.current_refund(), 4)
        head_ids = {row['id'] for row in self.portal.refund_registry.refund_snapshot().pass_refund_route_records}
        self.assertNotIn('mistaken-entry', head_ids)
        self.assertIn('later-entry', head_ids)

    def test_rollback_and_removed_identifier_are_distinct(self):
        self._publish(1, 'mispublish', upsert=[self._row('mistaken-entry', 'single')])
        self._publish(2, 'ban-it', ban=['mistaken-entry'])
        with self.assertRaises(Rejected) as fault:
            self._publish(3, 'reuse-banned', upsert=[self._row('mistaken-entry', 'single')])
        self.assertEqual(fault.exception.code, 'record-revoked')

    def test_withdrawn_term_is_explained_instead_of_silently_dropped(self):
        self._publish(1, 'mispublish', upsert=[self._row('mistaken-entry', 'single')])
        self._publish(2, 'later-entry', upsert=[self._row('later-entry', 'bundle', ['museum pass'])])
        self._publish(3, 'revoke-mistake', remove=['mistaken-entry'])
        response = self.perform(refund_query_value=self.TERM,
                                options={'product': 'single', 'visitor': 'walkthrough-customer'},
                                request_id='after-revoke')
        self.assertEqual(response['state'], 'refund-agent')
        ruling = self._ruling(response)
        self.assertEqual(ruling['ruling'], WITHDRAWN)
        self.assertEqual(ruling['first_release'], 2)
        self.assertEqual(ruling['observed_release'], 4)
        self.assertEqual(ruling['valid_areas'], [])
        self.assertIn('term-withdrawn', response['reasons'])
        self.assertTrue(ruling['basis'])

    def test_area_only_republish_keeps_historical_destination(self):
        self._publish(1, 'mispublish', upsert=[self._row('mistaken-entry', 'single')])
        self._publish(2, 'later-entry', upsert=[self._row('later-entry', 'bundle', ['museum pass'])])
        self._publish(3, 'revoke-mistake', remove=['mistaken-entry'])
        # Republish only changing an entry's area; the historical editions stay intact.
        self._publish(4, 'move-area', upsert=[self._row('later-entry', 'single', ['museum pass'])])
        historical = self.portal.search(
            self._query(self.TERM, 'single', 'historical', revision=3), self.reader)
        self.assertEqual(historical['release'], 3)
        self.assertEqual(historical['live_release'], 5)
        self.assertEqual([item['refund_guide'] for item in historical['items']], ['mistaken-entry'])
        ruling = self._ruling(historical)
        self.assertEqual(ruling['observed_release'], 3)
        self.assertEqual(ruling['ruling'], IN_AREA)

    def test_term_reused_in_another_area_routes_only_where_in_force(self):
        self._publish(1, 'mispublish', upsert=[self._row('mistaken-entry', 'single')])
        self._publish(2, 'later-entry', upsert=[self._row('later-entry', 'bundle', ['museum pass'])])
        self._publish(3, 'revoke-mistake', remove=['mistaken-entry'])
        # A later publication keeps the mistaken term, but the entry only serves 'single'.
        self._publish(4, 'reuse-term', upsert=[self._row('reused-entry', 'single')])

        in_area = self.portal.search(self._query(self.TERM, 'single', 'single-query'), self.reader)
        self.assertEqual(in_area['state'], 'refund-routed')
        self.assertEqual([item['refund_guide'] for item in in_area['items']], ['reused-entry'])
        self.assertEqual(self._ruling(in_area)['ruling'], IN_AREA)

        elsewhere = self.portal.search(self._query(self.TERM, 'bundle', 'bundle-query'), self.reader)
        self.assertEqual(elsewhere['state'], 'refund-agent')
        ruling = self._ruling(elsewhere)
        self.assertEqual(ruling['ruling'], OUT_OF_AREA)
        self.assertEqual(ruling['valid_areas'], ['single'])
        self.assertIn('out-of-area-term', elsewhere['reasons'])
        self.assertIn('single', ruling['basis'])

    def test_never_published_term_has_no_ruling_and_plain_no_match(self):
        response = self.perform(refund_query_value='never-published-xyz',
                                options={'product': 'single', 'visitor': 'walkthrough-customer'},
                                request_id='unknown-term')
        self.assertEqual(response['term_rulings'], [])
        self.assertIn('no-match', response['reasons'])
