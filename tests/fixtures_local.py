from tempfile import TemporaryDirectory
import json
from pathlib import Path
from unittest import TestCase

from pass_refunds.contracts import PassRefundRouteReader, RefundCaseNeed
from pass_refunds.portal import PassRefundRouteDesk
from pass_refunds.pass_terminology.service import parse_refund_query

SAMPLE = Path(__file__).resolve().parents[1] / 'sample_data' / 'field_catalog.json'


class CatalogCase(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / 'catalog.state'
        self.portal = PassRefundRouteDesk(self.path)
        self.sample = json.loads(SAMPLE.read_text(encoding='utf-8'))
        self.request = self.sample['request']
        self.refund_as_of = self.request['at']
        self.reader = PassRefundRouteReader('default-reader', ('public',))
        self.portal.seed(SAMPLE)
        self.refund_edition = self.portal.refund_registry.refund_snapshot()
        self.first = self.sample['initial']['upsert'][0]

    def refund_request_body(self, **refund_changes):
        original = dict(self.request)
        for external, internal in (('query', 'refund_query_value'), ('at', 'refund_as_of'), ('revision', 'refund_edition_id')):
            if internal in refund_changes:
                refund_changes[external] = refund_changes.pop(internal)
        if 'options' in refund_changes:
            refund_changes['options'] = original['options'] | refund_changes['options']
        return original | refund_changes

    def parse_refund_query(self, **refund_changes):
        return parse_refund_query(RefundCaseNeed.from_body(self.refund_request_body(**refund_changes), self.reader), self.refund_edition.refund_rules)

    def perform(self, **refund_changes):
        return self.portal.search(self.refund_request_body(**refund_changes), self.reader)

    def amend_refund(self, refund_edition_id=1, **refund_changes):
        if 'refund_rules' in refund_changes:
            refund_changes['settings'] = refund_changes.pop('refund_rules')
        return self.portal.refund_registry.publish({'base': refund_edition_id, 'operation_id': f'change-{refund_edition_id}'} | refund_changes)

    def refund_record(self, refund_position=0):
        key = self.sample['initial']['upsert'][refund_position]['id']
        return next(pass_refund_route for pass_refund_route in self.refund_edition.pass_refund_route_records if pass_refund_route['id'] == key)
