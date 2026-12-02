from dataclasses import dataclass
from hashlib import sha256

from ..contracts import Rejected, encode, identifier, integer, object_value, words


@dataclass(frozen=True)
class PassRefundRouteAmendment:
    refund_version: int
    operation_id: str
    upserts: tuple[dict, ...]
    withdrawals: tuple[str, ...]
    revocations: tuple[str, ...]
    refund_rules: dict

    @classmethod
    def from_body(cls, refund_request_body):
        refund_request_body = object_value(refund_request_body, 'publication')
        unknown = refund_request_body.keys() - {'base', 'operation_id', 'upsert', 'remove', 'ban', 'settings'}
        if unknown:
            raise Rejected('unknown-fields', 'unsupported publication fields: ' + ', '.join(sorted(unknown)))
        pass_refund_route_records = refund_request_body.get('upsert', [])
        if not isinstance(pass_refund_route_records, list) or len(pass_refund_route_records) > 3000:
            raise Rejected('invalid-rows', 'upsert must be a list of at most 3000 records')
        if any(not isinstance(pass_refund_route, dict) for pass_refund_route in pass_refund_route_records):
            raise Rejected('invalid-rows', 'each row must be an object')
        refund_options = tuple(identifier(pass_refund_route.get('id'), 'id') for pass_refund_route in pass_refund_route_records)
        withdrawn = tuple(identifier(key, 'remove') for key in words(refund_request_body.get('remove', []), 'remove'))
        banned = tuple(identifier(key, 'ban') for key in words(refund_request_body.get('ban', []), 'ban'))
        all_ids = (*refund_options, *withdrawn, *banned)
        if len(all_ids) != len(set(all_ids)):
            raise Rejected('overlapping-publication', 'an identifier may appear only once in an amendment')
        refund_rules = object_value(refund_request_body.get('settings', {}), 'settings')
        if not all_ids and not refund_rules:
            raise Rejected('empty-publication', 'an amendment requires at least one change')
        if any(key.startswith('_') for key in refund_rules):
            raise Rejected('invalid-settings', 'internal settings are reserved')
        for pass_refund_route in pass_refund_route_records:
            if any(key.startswith('_') for key in pass_refund_route):
                raise Rejected('invalid-rows', 'internal row fields are reserved')
        return cls(integer(refund_request_body.get('base'), 'base'), identifier(refund_request_body.get('operation_id'), 'operation_id'),
                   tuple(pass_refund_route_records), withdrawn, banned, refund_rules)


def refund_fingerprint(value):
    return sha256(encode(value).encode()).hexdigest()
