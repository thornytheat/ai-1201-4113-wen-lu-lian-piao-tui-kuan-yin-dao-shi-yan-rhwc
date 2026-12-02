from dataclasses import dataclass

from ..contracts import Rejected, decode, encode, identifier, integer, object_value
from .contracts import PassRefundRouteAmendment, refund_fingerprint
from .index_storage import Connections, drop_record, copy_refund_index, open_refund_release, replace_record, refund_policy_at, tip
from .term_rulings import term_rulings


@dataclass(frozen=True)
class PassRefundRouteTraffic:
    db: object

    def refund_counts(self, experiment, since, until):
        refund_result = self.db.execute(
            'SELECT variant,COUNT(*) FROM exposures WHERE experiment=? AND shown_at>=? AND shown_at<=? GROUP BY variant',
            (experiment, since, until),
        )
        return dict(refund_result)

    def frozen(self, experiment, refund_as_of):
        pass_refund_route = self.db.execute('SELECT tripped_at FROM experiment_latches WHERE experiment=?', (experiment,)).fetchone()
        return pass_refund_route is not None and pass_refund_route[0] <= refund_as_of

    def freeze(self, experiment, refund_as_of):
        self.db.execute('INSERT INTO experiment_latches VALUES (?,?) '
                        'ON CONFLICT(experiment) DO UPDATE SET tripped_at=MIN(tripped_at,excluded.tripped_at)',
                        (experiment, refund_as_of))

    def term_rulings(self, queried_terms, requested_area, observed_revision):
        return term_rulings(self.db, queried_terms, requested_area, observed_revision)


def check_refund_base(expected_refund_version, current_refund):
    if expected_refund_version != current_refund:
        raise Rejected('stale-base', f'amendment based on {expected_refund_version}; current revision is {current_refund}', 409)


def previous_operation(db, refund_token, digest):
    pass_refund_route = db.execute('SELECT fingerprint,response FROM operations WHERE token=?', (refund_token,)).fetchone()
    if pass_refund_route is not None and pass_refund_route[0] != digest:
        raise Rejected('operation-id-in-use', 'operation_id was used for a different change', 409)
    return decode(pass_refund_route[1]) if pass_refund_route else None


class PassRefundRouteRegister:
    def __init__(self, path, refund_tokenizer, *, retire_pass_refund_route_withdrawals=False, validate=None):
        self.refund_connections = Connections(path)
        self.refund_tokenizer = refund_tokenizer
        self.retire_pass_refund_route_withdrawals = retire_pass_refund_route_withdrawals
        self.validate = validate

    def current_refund(self):
        with self.refund_connections.transaction() as db:
            return tip(db)

    def refund_snapshot(self, refund_edition_id=None):
        with self.refund_connections.transaction() as db:
            return open_refund_release(db, refund_edition_id)

    def publish(self, refund_request_body):
        change = PassRefundRouteAmendment.from_body(refund_request_body)
        digest = refund_fingerprint(['publish', refund_request_body])
        with self.refund_connections.transaction(write=True) as db:
            repeated = previous_operation(db, change.operation_id, digest)
            if repeated is not None:
                return repeated
            current_refund = tip(db)
            check_refund_base(change.refund_version, current_refund)
            refund_number = current_refund + 1
            for pass_refund_route in change.upserts:
                if db.execute('SELECT 1 FROM revoked WHERE item=?', (pass_refund_route['id'],)).fetchone():
                    raise Rejected('record-revoked', 'a permanently withdrawn identifier cannot be reused', 409)
            refund_rules = refund_policy_at(db, current_refund) | change.refund_rules
            if self.validate is not None:
                self.validate(refund_rules)
            copy_refund_index(db, current_refund, refund_number)
            for pass_refund_route in change.upserts:
                replace_record(db, refund_number, pass_refund_route, self.refund_tokenizer)
            for key in (*change.withdrawals, *change.revocations):
                drop_record(db, refund_number, key)
            retire = (*change.revocations, *change.withdrawals) if self.retire_pass_refund_route_withdrawals else change.revocations
            db.executemany('INSERT OR IGNORE INTO revoked VALUES (?,?)', ((key, refund_number) for key in retire))
            refund_counts = {'upserted': len(change.upserts), 'withdrawn': len(change.withdrawals), 'retired': len(retire)}
            db.execute('INSERT INTO revisions VALUES (?,?,?,?)', (refund_number, current_refund, encode(refund_rules), 'publish'))
            return self._operation(db, change.operation_id, digest, refund_number, current_refund, refund_counts)

    def rollback(self, refund_request_body):
        refund_request_body = object_value(refund_request_body, 'rollback')
        if set(refund_request_body) != {'base', 'operation_id', 'to'}:
            raise Rejected('invalid-rollback', 'rollback requires base, operation_id and to')
        refund_operation = identifier(refund_request_body['operation_id'], 'operation_id')
        base = integer(refund_request_body['base'], 'base')
        refund_target = integer(refund_request_body['to'], 'to', 1)
        digest = refund_fingerprint(['rollback', refund_request_body])
        with self.refund_connections.transaction(write=True) as db:
            repeated = previous_operation(db, refund_operation, digest)
            if repeated is not None:
                return repeated
            open_refund_transaction = tip(db)
            check_refund_base(base, open_refund_transaction)
            refund_rules = refund_policy_at(db, refund_target)
            if refund_target >= open_refund_transaction:
                raise Rejected('invalid-rollback', 'rollback requires an earlier revision')
            next_refund_version = open_refund_transaction + 1
            copy_refund_index(db, refund_target, next_refund_version)
            db.execute('INSERT INTO revisions VALUES (?,?,?,?)', (next_refund_version, refund_target, encode(refund_rules), 'rollback'))
            return self._operation(db, refund_operation, digest, next_refund_version, refund_target, {'rollback_from': open_refund_transaction})

    @staticmethod
    def _operation(db, refund_token, digest, refund_number, parent, details):
        refund_response = {'revision': refund_number, 'parent': parent} | details
        db.execute('INSERT INTO operations VALUES (?,?,?)', (refund_token, digest, encode(refund_response)))
        return refund_response

    def decide(self, refund_case_need, refund_request_body, evaluate_refund):
        owner = refund_case_need.actor.owner_key
        refund_payload = refund_fingerprint(refund_request_body)
        with self.refund_connections.transaction(write=True) as db:
            refund_edition = open_refund_release(db, refund_case_need.refund_edition_id)
            if not refund_edition.refund_edition_id:
                raise Rejected('catalog-empty', 'load a publication first', 503)
            prior_refund_entry = db.execute('SELECT owner,fingerprint,head,response FROM decisions WHERE token=?',
                                  (refund_case_need.refund_token,)).fetchone()
            if prior_refund_entry:
                if prior_refund_entry[:3] != (owner, refund_payload, refund_edition.refund_head_version):
                    raise Rejected('decision-id-in-use', 'choose a new request_id', 409)
                return decode(prior_refund_entry[3])
            prior_refund_receipt = None
            if refund_case_need.previous:
                pass_refund_route = db.execute('SELECT response FROM decisions WHERE token=? AND owner=?',
                                 (refund_case_need.previous, owner)).fetchone()
                prior_refund_receipt = decode(pass_refund_route[0]) if pass_refund_route else None
            refund_reply = evaluate_refund(refund_edition, PassRefundRouteTraffic(db), prior_refund_receipt)
            db.execute('INSERT INTO decisions VALUES (?,?,?,?,?,?)',
                       (refund_case_need.refund_token, owner, refund_payload, refund_edition.refund_edition_id, refund_edition.refund_head_version, encode(refund_reply)))
        return refund_reply

    def exposure(self, refund_request_body):
        refund_entry = object_value(refund_request_body, 'exposure')
        if set(refund_entry) != {'decision_id', 'shown_at'}:
            raise Rejected('invalid-exposure', 'exposure requires decision_id and shown_at')
        refund_token = identifier(refund_entry['decision_id'], 'decision_id')
        time = integer(refund_entry['shown_at'], 'shown_at')
        with self.refund_connections.transaction(write=True) as db:
            pass_refund_route = db.execute('SELECT response,head FROM decisions WHERE token=?', (refund_token,)).fetchone()
            if not pass_refund_route:
                raise Rejected('unknown-decision', 'no matching assignment exists', 404)
            saved = db.execute('SELECT shown_at FROM exposures WHERE decision=?', (refund_token,)).fetchone()
            if saved is not None:
                if saved[0] != time:
                    raise Rejected('exposure-time-conflict', 'timestamp differs from acknowledged exposure', 409)
                return {'decision_id': refund_token, 'counted': False}
            refund_response = decode(pass_refund_route[0])
            assignment = refund_response.get('experiment', {})
            if pass_refund_route[1] != tip(db) or not assignment.get('recordable'):
                raise Rejected('assignment-inactive', 'the assignment cannot accept exposures', 409)
            if not refund_response['at'] <= time <= refund_response['at'] + 1800:
                raise Rejected('exposure-time-conflict', 'exposure is outside the assignment window')
            db.execute('INSERT INTO exposures VALUES (?,?,?,?)', (refund_token, assignment['key'], assignment['variant'], time))
        return {'decision_id': refund_token, 'counted': True}
