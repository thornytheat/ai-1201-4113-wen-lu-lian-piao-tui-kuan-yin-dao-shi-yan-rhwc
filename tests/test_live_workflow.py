from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import json

from tests.fixtures_local import CatalogCase
from pass_refunds.server import Credentials, make_server


class TestLiveWorkflow(CatalogCase):
    def setUp(self):
        super().setUp()
        authority = Credentials('runtime-proof-key', ())
        self.http = make_server(self.portal, credentials=authority)
        thread = Thread(target=self.http.serve_forever, kwargs={'poll_interval':.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 1)
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        self.origin = f'http://127.0.0.1:{self.http.server_port}'

    def call(self, path, data=None, credential=None):
        headers = {'Content-Type': 'application/json'} if data is not None else {}
        if credential:
            headers['Authorization'] = 'Bearer ' + credential
        refund_payload = None if data is None else json.dumps(data).encode()
        request = Request(self.origin + path, data=refund_payload, headers=headers)
        try:
            refund_result = urlopen(request, timeout=3)
        except HTTPError as error:
            refund_result = error
        with refund_result:
            return refund_result.status, json.load(refund_result)

    def test_route_catalog_matches_dispatcher(self):
        status, inventory = self.call('/routes')
        self.assertEqual(status, 200)
        self.assertIn('/api/refunds/entry', inventory['routes']['POST'])
        self.assertEqual(self.call('/healthz')[1]['release'], 1)

    def test_publications_require_authorization(self):
        update = self.sample['incident']
        status, denied = self.call('/api/releases', update)
        self.assertEqual((status, denied['error']), (403, 'operator-required'))
        status, refund_published_at = self.call('/api/releases', update, 'runtime-proof-key')
        self.assertEqual((status, refund_published_at['revision']), (200, 2))

    def test_live_workflow_uses_new_versions_and_recovers(self):
        normal = self.call('/api/refunds/entry', self.refund_request_body())[1]
        self.portal.refund_registry.publish(self.sample['incident'])
        stale = self.call('/api/refunds/entry', self.refund_request_body())[1]
        rollback = {'base': 2, 'to': 1, 'operation_id': 'restore-feed'}
        self.assertEqual(200, self.call('/api/rollbacks', rollback, 'runtime-proof-key')[0])
        restored = self.call('/api/refunds/entry', self.refund_request_body())[1]
        self.assertEqual([normal['state'], stale['state'], restored['state']],
                         [self.sample['expected'][key] for key in ('normal','degraded','recovered')])
        self.assertEqual([1,2,3], [receipt['release'] for receipt in (normal, stale, restored)])

    def test_malformed_json_and_unknown_auth_have_structured_errors(self):
        status, rejected = self.call('/api/refunds/entry', self.refund_request_body(), 'incorrect')
        self.assertEqual((status, rejected['error']), (401, 'invalid-token'))
        connection = HTTPConnection('127.0.0.1', self.http.server_port, timeout=3)
        self.addCleanup(connection.close)
        connection.request('POST', '/api/refunds/entry', body=b'{"at": 1, "at": 2}', headers={'Content-Type': 'application/json'})
        report = connection.getresponse()
        self.assertEqual(report.status, 400)
        self.assertEqual(json.load(report)['error'], 'duplicate-field')
        connection.request('POST', '/api/refunds/entry', body=b'{"at": 1e309}', headers={'Content-Type': 'application/json'})
        overflow = connection.getresponse()
        self.assertEqual(overflow.status, 400)
        self.assertEqual(json.load(overflow)['error'], 'invalid-number')

    def test_concurrent_search_retries_share_one_persisted_receipt(self):
        refund_payload = self.refund_request_body(request_id='concurrent-request')
        with ThreadPoolExecutor(max_workers=3) as workers:
            replies = list(workers.map(lambda _: self.call('/api/refunds/entry', refund_payload), range(3)))
        self.assertEqual([status for status, _ in replies], [200,200,200])
        self.assertEqual(replies[0][1], replies[1][1])
        self.assertEqual(replies[0][1], replies[2][1])

    def test_actual_exposure_counts_trip_and_latch_breaker(self):
        from pass_refunds.refund_exposure.observations import assignments, bucket

        desk = self.portal.refund_registry
        refund_rules = self.refund_edition.refund_rules
        layer, refund_ranges = assignments(refund_rules)
        first = refund_ranges[0]
        _, _, trial, challenger, _ = first
        visitors = (f'customer-{value}' for value in range(600))
        refund_chosen = [(n, visitor) for n, visitor in enumerate(visitors)
                  if first[0] <= bucket(layer, visitor) < first[1]]
        logged = 0
        for refund_number, visitor in refund_chosen:
            refund_decision = self.perform(request_id=f'experiment-{refund_number}', options={'visitor': visitor})
            route = refund_decision['experiment']
            if route['variant'] != challenger or not route['recordable']:
                continue
            details = {'decision_id': refund_decision['request_id'], 'shown_at': self.refund_as_of}
            self.assertTrue(desk.exposure(details)['counted'])
            self.assertFalse(desk.exposure(details)['counted'])
            logged += 1
            if logged == refund_rules['breaker_min_events']:
                break
        self.assertEqual(logged, refund_rules['breaker_min_events'])
        probe = refund_chosen[0][1]
        trip = self.perform(options={'visitor': probe})['experiment']
        self.assertEqual(trip['trial'], trial)
        self.assertEqual(trip['reason'], 'ratio-breaker')
        self.assertFalse(trip['recordable'])
        after_window = self.perform(refund_as_of=self.refund_as_of + refund_rules['exposure_window'] + 1, options={'visitor': probe})['experiment']
        self.assertEqual(after_window['reason'], 'ratio-breaker')
        current_refund = self.amend_refund(refund_rules={'experiment_epoch': refund_rules['experiment_epoch'] + 1})
        self.assertEqual(current_refund['revision'], 2)
        reopened = self.perform(options={'visitor': probe})['experiment']
        self.assertEqual(reopened['reason'], 'assigned')
        self.assertNotEqual(reopened['key'], trip['key'])
