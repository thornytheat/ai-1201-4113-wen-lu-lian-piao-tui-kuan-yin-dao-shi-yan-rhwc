from math import hypot

from ..contracts import PassRefundRouteMatch, Rejected, finite, words
from .contracts import refund_terms


def cap(rules):
    value = rules.get('recall_limit', 100)
    if type(value) is not int or not 1 <= value <= 300:
        raise Rejected('invalid-recall-limit', 'recall_limit must be between 1 and 300')
    return value


def ordered(values):
    return sorted(values, key=lambda refund_option: (-refund_option.refund_score, refund_option.key))


def minimum_coverage(size, rules):
    ratio = finite(rules.get('minimum_coverage', 0.45), 'minimum_coverage', 0.01, 1.0)
    return max(1, int(size * ratio + 0.99999999))


def refund_phrase_exclusions(refund_query, candidate_words):
    raw = refund_query.refund_case_need.options.get('exclude_terms', [])
    refund_blocked = {word for phrase in words(raw, 'exclude_terms') for word in refund_terms(phrase)}
    return bool(refund_blocked & set(candidate_words))


def point(value):
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        raise Rejected('invalid-location', 'location needs two local-meter coordinates')
    return tuple(finite(value[i], 'coordinate', -100_000, 100_000) for i in range(2))


def find_pass_refund_routes(refund_query, refund_index, refund_rules):
    origin = point(refund_query.refund_case_need.options['origin']) if 'origin' in refund_query.refund_case_need.options else None
    radius = finite(refund_query.refund_case_need.options.get('radius', 3000), 'radius', 10, 50_000)
    wanted = set(refund_query.refund_terms)
    refund_floor = minimum_coverage(len(wanted), refund_rules)
    refund_scored = []
    for key, pass_refund_route in refund_index.pass_refund_route_records.items():
        if refund_phrase_exclusions(refund_query, refund_terms(pass_refund_route['refund_caption'])):
            continue
        found = {word for word in wanted if key in refund_index.refund_terms.get(word, {})}
        if len(found) < refund_floor:
            continue
        distance = None
        if origin is not None:
            try:
                x, y = point(pass_refund_route.get('location'))
            except Rejected:
                continue
            distance = hypot(x - origin[0], y - origin[1])
            if distance > radius:
                continue
        refund_score = len(found) / max(1, len(wanted))
        if distance is not None:
            refund_score *= 1 + (1 - distance / radius) / 3
        refund_scored.append(PassRefundRouteMatch(pass_refund_route, refund_score, ('coverage',) if origin is None else ('coverage', 'within-radius'),
                          {'distance': distance}))
    return ordered(refund_scored)


def pass_refund_route_sources(pass_refund_route_records, request, rules):
    choices = request.options.get('refund_ticket_class_filter', [])
    if not isinstance(choices, list) or any(not isinstance(value, str) for value in choices):
        raise Rejected('invalid-refund-origin', 'origin selection must be a list of codes')
    stations = rules.get('plan_service_stations', [])
    permitted = rules.get('plan_service_sources', [])
    if not isinstance(stations, list) or not isinstance(permitted, list):
        raise Rejected('invalid-refund-provenance', 'publication must register its sources')
    if choices and not set(choices) <= set(stations):
        raise Rejected('unregistered-refund-origin', 'the selected origin is outside current coverage')
    if not choices and not permitted:
        return pass_refund_route_records
    return tuple(item for item in pass_refund_route_records
                 if (not choices or item.get('refund_ticket_class') in choices)
                 and (not permitted or item.get('manual_path') in permitted))



def refund_field_presence(records, input):
    refund_requested = input.options.get('refund_required_fields', [])
    if not isinstance(refund_requested, list) or len(refund_requested) > 8 or any(not isinstance(key, str) for key in refund_requested):
        raise Rejected('invalid-required-fields', 'required_fields needs up to eight names')
    required = frozenset(refund_requested)
    if not required:
        return records
    supported = frozenset(('refund_service_pct', 'sale_window_days', 'customer_segment_size', 'assistance_wait_minutes'))
    if not required <= supported:
        raise Rejected('invalid-required-fields', 'only known operational fields can be required')
    return tuple(pass_refund_route for pass_refund_route in records if all(pass_refund_route.get(key) is not None for key in required))
