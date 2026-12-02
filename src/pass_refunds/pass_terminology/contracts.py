from dataclasses import dataclass, field

from ..contracts import RefundCaseNeed, Rejected, finite, words

AREA = 'product'


@dataclass(frozen=True)
class Token:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class RefundCaseNeedQuery:
    refund_case_need: RefundCaseNeed
    refund_terms: tuple[str, ...]
    refund_area: str
    refund_minimum: float
    required: frozenset[str]
    refund_changes: tuple[dict, ...] = ()
    endpoints: tuple[str, ...] = ()
    followup: bool = False
    write_refund_guidance: str | None = None
    refund_constraints: dict[str, float] = field(default_factory=dict)


@dataclass
class RefundCaseNeedDraft:
    text: str
    refund_area: str
    refund_minimum: float
    refund_terms: tuple[str, ...] = ()
    refund_changes: list[dict] = field(default_factory=list)
    endpoints: tuple[str, ...] = ()
    followup: bool = False
    write_refund_guidance: str | None = None


def start(refund_case_need, rules):
    refund_chosen = refund_case_need.options.get(AREA, rules.get('product_default', ''))
    if not isinstance(refund_chosen, str) or len(refund_chosen.strip()) > 64:
        raise Rejected('invalid-area', f'{AREA} must be a short string')
    refund_minimum = finite(refund_case_need.options.get('minimum', 0), 'minimum', maximum=100_000)
    required = words(refund_case_need.options.get('refund_case_need_requires', []), 'refund_case_need_requires')
    return RefundCaseNeedDraft(refund_case_need.text, refund_chosen.strip().casefold(), refund_minimum), frozenset(tag.casefold() for tag in required)


def review_areas(refund_rules):
    areas = refund_rules.get('product_coverage', [])
    if not isinstance(areas, list) or len(areas) > 100:
        raise Rejected('invalid-areas', 'areas must be a bounded list')
    normal = [value.strip().casefold() for value in words(areas, 'product_coverage')]
    if len(set(normal)) != len(normal) or any(len(value) > 64 for value in normal):
        raise Rejected('invalid-areas', 'area names must be distinct after normalization')
    if areas != normal:
        raise Rejected('invalid-areas', 'published areas must use their canonical lowercase names')
    default = refund_rules.get('product_default', '')
    if normal and default not in normal:
        raise Rejected('invalid-default-area', 'default_area must belong to published coverage')
    return normal


def allow_required_terms(required, refund_rules):
    if 'refund_case_need_allowed_facets' not in refund_rules:
        return
    allowed = {tag.casefold() for tag in words(refund_rules['refund_case_need_allowed_facets'], 'refund_case_need_allowed_facets')}
    if not required <= allowed:
        raise Rejected('invalid-required-tag', 'one or more constraints are outside this catalog')


REFUND_CASE_NEED = {'refund_service_pct': (100.0, 'min'), 'sale_window_days': (365.0, 'min'), 'customer_segment_size': (10000.0, 'min'), 'assistance_wait_minutes': (180.0, 'max')}


def read_refund_case_need(options):
    refund_payload = options.get('refund_case_need', {})
    if not isinstance(refund_payload, dict):
        raise Rejected('invalid-refund-requirements', 'supply requirements as named measurements')
    unknown = refund_payload.keys() - REFUND_CASE_NEED.keys()
    if unknown:
        raise Rejected('unsupported-refund-measurement', 'unrecognized measures: ' + ', '.join(sorted(unknown)))
    return {name: finite(value, name, maximum=REFUND_CASE_NEED[name][0])
            for name, value in refund_payload.items()}
