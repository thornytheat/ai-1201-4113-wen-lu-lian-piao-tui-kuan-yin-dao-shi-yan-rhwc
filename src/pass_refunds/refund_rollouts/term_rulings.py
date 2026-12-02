"""Cross-release rulings for the same search term.

The release ledger keeps an immutable inverted snapshot per revision.  When an
entry that introduced a term is later withdrawn, a query using that term can
otherwise disappear without explanation.  These helpers reconstruct where a
term has ever led across the publication history so a search can explain, with
evidence, whether the term is still in force for the requested area, only
valid in other areas, or has been withdrawn.

The view is read-only and derived from already-published data, so it never
changes a revision and stays consistent with time-travel reads pinned to an
older edition.
"""

from ..contracts import decode
from .index_storage import tip

WITHDRAWN = 'term-withdrawn'
OUT_OF_AREA = 'out-of-area-term'
IN_AREA = 'term-in-force'


def _term_histories(db):
    """Map every indexed term to the set of revisions that ever carried it.

    Permanently revoked identifiers never count.  The revision sets are used
    only to establish where a term first appeared; the in-force areas are read
    from the observed edition's own snapshot so a withdrawal in a later edition
    is not masked by the term lingering in older snapshots.
    """
    revisions = [number for (number,) in db.execute('SELECT number FROM revisions ORDER BY number')]
    if not revisions:
        return {}, 0
    head = tip(db)
    revoked = {item for (item,) in db.execute('SELECT item FROM revoked')}

    first_seen = {}
    for revision, term, item in db.execute(
        'SELECT revision,term,item FROM postings ORDER BY revision,term,item'
    ):
        if item in revoked:
            continue
        prior = first_seen.get(term)
        if prior is None or revision < prior:
            first_seen[term] = revision
    return first_seen, head


def _areas_at(db, revision, term):
    """Areas served by the term's rows inside one specific edition."""
    areas = set()
    rows = db.execute(
        """
        SELECT p.item, i.payload
        FROM postings AS p
        JOIN index_rows AS i ON i.revision = p.revision AND i.item = p.item
        WHERE p.revision = ? AND p.term = ?
          AND p.item NOT IN (SELECT item FROM revoked)
        """,
        (revision, term),
    )
    for _, payload in rows:
        area = decode(payload).get('area')
        if area is not None:
            areas.add(area)
    return areas


def term_rulings(db, queried_terms, requested_area, observed_revision=None):
    """Return an evidence-backed ruling for each queried term with a history.

    ``observed_revision`` pins the point in time the ruling explains; when a
    query reads a historical edition, the in-force areas are evaluated at that
    edition so the explanation matches what was true then.
    """
    first_seen_map, head = _term_histories(db)
    observed = head if observed_revision is None else observed_revision
    rulings = []
    for term in dict.fromkeys(queried_terms):
        if term not in first_seen_map:
            # A term that was never published is a plain no-match, not a ruling.
            continue
        first_seen = first_seen_map[term]
        current_areas = _areas_at(db, observed, term)
        if not current_areas:
            ruling = WITHDRAWN
            basis = (
                f'叫法 “{term}” 曾在第 {first_seen} 版引入入口，'
                f'第 {observed} 版已无任何生效入口承接；该叫法已被撤销，'
                '不再导流，请改用当前生效入口名称或联系客服。'
            )
            valid_areas = []
        elif requested_area in current_areas or '*' in current_areas:
            ruling = IN_AREA
            valid_areas = sorted(current_areas)
            basis = (
                f'叫法 “{term}” 在第 {observed} 版于请求地区“{requested_area}”仍有生效入口'
                f'（最早见于第 {first_seen} 版），按正常召回导流。'
            )
        else:
            ruling = OUT_OF_AREA
            valid_areas = sorted(current_areas)
            basis = (
                f'叫法 “{term}” 在请求地区“{requested_area}”无生效入口；'
                f'第 {observed} 版该叫法仅适用于 {valid_areas}。'
                f'该叫法最早见于第 {first_seen} 版，沿用它会把游客导向不适用地区，'
                '故本地区不导流，仅保留客服入口。'
            )
        rulings.append({
            'term': term,
            'ruling': ruling,
            'requested_area': requested_area,
            'valid_areas': valid_areas,
            'first_release': first_seen,
            'observed_release': observed,
            'basis': basis,
        })
    return rulings
