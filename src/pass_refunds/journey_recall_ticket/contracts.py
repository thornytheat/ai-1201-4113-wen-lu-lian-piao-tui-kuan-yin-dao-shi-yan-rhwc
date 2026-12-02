from dataclasses import dataclass
from collections import Counter
import math
import re
import unicodedata

from ..contracts import PassRefundRouteMatch, Rejected

INDEXABLE = ('refund_caption', 'pass_refund_route_terms', 'pass_refund_route_facets', 'text', 'channel')


def refund_terms(text):
    refund_tokens = unicodedata.normalize('NFKC', text).casefold()
    return tuple(re.findall(r"[^\W_]+(?:[-’'./][^\W_]+)*", refund_tokens))


def index_pass_refund_route(raw):
    counter = Counter()
    for field in INDEXABLE:
        value = raw.get(field, '')
        if isinstance(value, str) and len(value) <= 16_000:
            counter.update(refund_terms(value))
        elif isinstance(value, list) and len(value) <= 100:
            for phrase in value:
                if isinstance(phrase, str) and len(phrase) <= 240:
                    counter.update(refund_terms(phrase))
    return counter


@dataclass(frozen=True)
class PassRefundRouteRecall:
    refund_matches: tuple[PassRefundRouteMatch, ...]
    indexed: int
    malformed: int


@dataclass(frozen=True)
class PassRefundRouteIndex:
    pass_refund_route_records: dict[str, dict]
    refund_terms: dict[str, dict[str, int]]
    lengths: dict[str, int]
    bad: int

    @classmethod
    def refund_scope(cls, pass_refund_route_records, postings):
        valid = {pass_refund_route['id']: pass_refund_route for pass_refund_route in pass_refund_route_records if isinstance(pass_refund_route.get('refund_caption'), str) and pass_refund_route['refund_caption'].strip()}
        masked = {}
        lengths = dict.fromkeys(valid, 0)
        for word, frequency in postings.items():
            refund_visible = {key: count for key, count in frequency.items() if key in valid}
            if refund_visible:
                masked[word] = refund_visible
                for key, count in refund_visible.items():
                    lengths[key] += count
        return cls(valid, masked, lengths, len(pass_refund_route_records) - len(valid))


def permitted_sources(pass_refund_route_records, refund_criteria, refund_rules):
    refund_requested = refund_criteria.refund_case_need.options.get('pass_refund_route_sources')
    known = refund_rules.get('pass_refund_route_sources')
    if known is not None and (not isinstance(known, list) or any(not isinstance(value, str) for value in known)):
        raise Rejected('invalid-sources', 'published sources must be a list of names')
    if refund_requested is not None and (not isinstance(refund_requested, list) or any(not isinstance(value, str) for value in refund_requested)):
        raise Rejected('invalid-sources', 'sources must be a list of names')
    if refund_requested is not None and known is not None and not set(refund_requested) <= set(known):
        raise Rejected('unregistered-source', 'requested source is outside the catalog')
    if refund_requested is None:
        return pass_refund_route_records
    selected = set(refund_requested)
    return tuple(pass_refund_route for pass_refund_route in pass_refund_route_records if pass_refund_route.get('pass_refund_route_publisher', 'operations') in selected)


def checked_refund_matches(collected):
    seen = set()
    for match in collected:
        if match.key in seen:
            raise Rejected('duplicate-candidate', 'multiple recall results used the same key', 500)
        if not math.isfinite(match.refund_score) or match.refund_score < 0:
            raise Rejected('invalid-candidate-score', 'recall produced an invalid score', 500)
        seen.add(match.key)
        yield match
