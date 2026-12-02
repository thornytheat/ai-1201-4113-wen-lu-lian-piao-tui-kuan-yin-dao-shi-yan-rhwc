from collections import defaultdict
from contextlib import contextmanager, closing
from pathlib import Path
import sqlite3

from ..contracts import Rejected, PassRefundRouteEdition, decode, encode


SCHEMA = """
CREATE TABLE IF NOT EXISTS revisions (
  number INTEGER PRIMARY KEY, parent INTEGER, settings TEXT NOT NULL, action TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS index_rows (
  revision INTEGER NOT NULL, item TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(revision,item)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS postings (
  revision INTEGER NOT NULL, term TEXT NOT NULL, item TEXT NOT NULL, occurrences INTEGER NOT NULL,
  PRIMARY KEY(revision,term,item)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS postings_by_item ON postings(revision,item);
CREATE TABLE IF NOT EXISTS revoked (item TEXT PRIMARY KEY, revision INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS authority (item TEXT PRIMARY KEY, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS operations (
  token TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, response TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions (
  token TEXT PRIMARY KEY, owner TEXT NOT NULL, fingerprint TEXT NOT NULL,
  revision INTEGER NOT NULL, head INTEGER NOT NULL, response TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exposures (
  decision TEXT PRIMARY KEY, experiment TEXT NOT NULL, variant TEXT NOT NULL, shown_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS exposure_clock ON exposures(experiment,shown_at);
CREATE TABLE IF NOT EXISTS experiment_latches (experiment TEXT PRIMARY KEY, tripped_at INTEGER NOT NULL);
INSERT OR IGNORE INTO revisions VALUES (0, NULL, '{}', 'initial');
"""


class Connections:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript(SCHEMA)

    def connect(self):
        return sqlite3.connect(self.path, timeout=5, isolation_level=None)

    @contextmanager
    def transaction(self, write=False):
        with closing(self.connect()) as db:
            db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            try:
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise


def tip(db):
    return db.execute('SELECT MAX(number) FROM revisions').fetchone()[0]


def refund_policy_at(db, refund_number):
    pass_refund_route = db.execute('SELECT settings FROM revisions WHERE number=?', (refund_number,)).fetchone()
    if pass_refund_route is None:
        raise Rejected('unknown-revision', 'The requested revision does not exist', 404)
    return decode(pass_refund_route[0])


def copy_refund_index(db, source, refund_target):
    db.execute('INSERT INTO index_rows SELECT ?,item,payload FROM index_rows WHERE revision=?', (refund_target, source))
    db.execute('INSERT INTO postings SELECT ?,term,item,occurrences FROM postings WHERE revision=?', (refund_target, source))


def replace_record(db, refund_version, refund_record, refund_tokenizer):
    key = refund_record['id']
    drop_record(db, refund_version, key)
    refund_request_body = refund_record | {'_revision': refund_version}
    db.execute('INSERT INTO index_rows VALUES (?,?,?)', (refund_version, key, encode(refund_request_body)))
    db.execute('INSERT OR REPLACE INTO authority VALUES (?,?)', (key, encode(refund_request_body)))
    db.executemany('INSERT INTO postings VALUES (?,?,?,?)',
                   ((refund_version, word, key, count) for word, count in refund_tokenizer(refund_request_body).items()))


def drop_record(db, refund_version, key):
    db.execute('DELETE FROM index_rows WHERE revision=? AND item=?', (refund_version, key))
    db.execute('DELETE FROM postings WHERE revision=? AND item=?', (refund_version, key))


def open_refund_release(db, refund_requested=None):
    refund_head_version = tip(db)
    refund_number = refund_head_version if refund_requested is None else refund_requested
    refund_rules = refund_policy_at(db, refund_number)
    records = db.execute("""
        SELECT item,payload FROM index_rows
        WHERE revision=? AND item NOT IN (SELECT item FROM revoked)
        ORDER BY item
    """, (refund_number,))
    pass_refund_route_records = tuple(decode(refund_request_body) for _, refund_request_body in records)
    refund_terms = defaultdict(dict)
    for word, key, count in db.execute("""
        SELECT term,item,occurrences FROM postings
        WHERE revision=? AND item NOT IN (SELECT item FROM revoked)
        ORDER BY term,item
    """, (refund_number,)):
        refund_terms[word][key] = count
    owners = {key: decode(refund_request_body) for key, refund_request_body in db.execute('SELECT item,payload FROM authority')}
    return PassRefundRouteEdition(refund_number, refund_head_version, refund_rules, pass_refund_route_records, dict(refund_terms), owners, refund_rules if refund_number == refund_head_version else refund_policy_at(db, refund_head_version))
