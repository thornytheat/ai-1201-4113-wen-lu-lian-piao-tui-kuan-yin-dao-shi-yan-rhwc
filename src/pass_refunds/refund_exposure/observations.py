from hashlib import blake2s, sha256

from ..contracts import Rejected, encode, finite, identifier, integer, ratio
from .contracts import PassRefundRouteHold


def setting_int(refund_rules, key, default, maximum=4_102_444_800):
    return integer(refund_rules.get(key, default), key, maximum=maximum)


def with_refund_facts(refund_match, value, marker, **values):
    return refund_match.enrich(continue_observed_value=value, continue_observation_mode=marker, **values)


def time_value(pass_refund_route, key):
    return integer(pass_refund_route.get(key), key)


def verify_refund_provenance(refund_match, refund_edition, refund_query):
    origin = refund_match.pass_refund_route.get('continue_published_signal')
    if origin is None and refund_edition.refund_rules.get('require_provenance') is not True:
        return None, None
    if not isinstance(origin, dict):
        return None, 'signal-provenance-missing'
    source = identifier(origin.get('publisher'), 'signal publisher')
    channels = refund_edition.refund_rules.get('continue_signal_publishers', [])
    if not isinstance(channels, list) or any(not isinstance(value, str) for value in channels):
        raise Rejected('invalid-signal-sources', 'allowed signal publishers must be a list')
    if channels and source not in channels:
        return None, 'signal-publisher-untrusted'
    time = integer(origin.get('recorded_at'), 'signal recorded time')
    if time > refund_query.refund_case_need.refund_as_of:
        return None, 'signal-provenance-from-future'
    refund_version = integer(origin.get('batch'), 'signal batch', refund_minimum=1)
    return {'publisher': source, 'observed_at': time, 'batch': refund_version, 'release': refund_edition.refund_edition_id}, None


BUCKETS = 10_000


def bucket(layer, visitor):
    return int.from_bytes(blake2s(encode([layer, visitor]).encode(), digest_size=8).digest(), 'big') % BUCKETS


def assignments(refund_rules):
    plan = refund_rules.get('experiments', {})
    if not isinstance(plan, dict):
        raise Rejected('invalid-experiment-plan', 'experiments must configure one traffic layer')
    layer = identifier(plan.get('layer'), 'layer')
    entries = plan.get('ranges')
    if not isinstance(entries, list) or not entries or len(entries) > 50:
        raise Rejected('invalid-experiment-plan', 'ranges must list non-overlapping allocations')
    occupied, names, compiled = set(), set(), []
    for pass_refund_route in entries:
        if not isinstance(pass_refund_route, dict):
            raise Rejected('invalid-experiment-plan', 'range must be an object')
        start = integer(pass_refund_route.get('start'), 'range start', 0, BUCKETS - 1)
        end = integer(pass_refund_route.get('end'), 'range end', start + 1, BUCKETS)
        refund_experiment = identifier(pass_refund_route.get('key'), 'experiment key')
        variant = identifier(pass_refund_route.get('challenger'), 'challenger')
        if variant == 'control':
            raise Rejected('invalid-challenger', 'challenger must differ from control')
        lanes = set(range(start, end))
        if occupied & lanes or refund_experiment in names:
            raise Rejected('experiment-overlap', 'experiments must occupy disjoint ranges within one layer')
        occupied.update(lanes)
        names.add(refund_experiment)
        share = ratio(pass_refund_route.get('share'), 'challenger share')
        if share <= 0 or share >= 1:
            raise Rejected('invalid-allocation', 'each experiment must allocate both variants')
        compiled.append((start, end, refund_experiment, variant, float(share)))
    return layer, compiled


def mismatch(refund_counts, control, treatment, expected_refund_version, refund_minimum, boundary):
    a, b = refund_counts.get(control, 0), refund_counts.get(treatment, 0)
    total = a + b
    if total < refund_minimum:
        return False, total
    refund_target = total * expected_refund_version
    deviation = b - refund_target
    chi_squared = deviation ** 2 * (1 / refund_target + 1 / (total - refund_target))
    return chi_squared >= boundary, total


def continue_traffic_lane(refund_query, refund_edition, traffic):
    rules, refund_case_need = refund_edition.refund_rules, refund_query.refund_case_need
    layer, trials = assignments(rules)
    if refund_case_need.options.get('assisted') is True:
        return {'variant': 'control', 'reason': 'protected-path', 'recordable': False}
    visitor = identifier(refund_case_need.options.get('visitor', refund_case_need.actor.subject), 'visitor')
    lane = bucket(layer, visitor)
    for lower, upper, trial, challenger, share in trials:
        if not lower <= lane < upper:
            continue
        epoch = setting_int(rules, 'experiment_epoch', 1, 100_000)
        refund_fingerprint = sha256(encode([layer, lower, upper, trial, epoch, challenger, share]).encode()).hexdigest()[:20]
        key = trial + ':' + refund_fingerprint
        refund_window = setting_int(rules, 'exposure_window', 86_400, 604_800)
        refund_target = 'control' if bucket(key, visitor) >= round(share * BUCKETS) else challenger
        data = traffic.refund_counts(key, max(0, refund_case_need.refund_as_of - refund_window), refund_case_need.refund_as_of)
        refund_minimum = integer(rules.get('breaker_min_events', 30), 'breaker_min_events', 2, 100_000)
        boundary = finite(rules.get('breaker_chi_square', 6.635), 'breaker_chi_square', 0.01, 1000)
        tripped, refund_observed = mismatch(data, 'control', challenger, share, refund_minimum, boundary)
        if tripped and refund_edition.refund_head_version == refund_edition.refund_edition_id:
            traffic.freeze(key, refund_case_need.refund_as_of)
        stopped = tripped or traffic.frozen(key, refund_case_need.refund_as_of)
        return {'key': key, 'trial': trial, 'layer': layer, 'bucket': lane, 'epoch': epoch,
                'variant': 'control' if stopped else refund_target, 'recordable': not stopped and refund_edition.refund_head_version == refund_edition.refund_edition_id,
                'reason': 'ratio-breaker' if stopped else 'assigned', 'window_observations': refund_observed}
    return {'layer': layer, 'bucket': lane, 'variant': 'control', 'reason': 'outside-allocations', 'recordable': False}


def continue_feature(refund_match, refund_query, refund_edition, refund_routing):
    if refund_match.pass_refund_route.get('variant') not in ('control', refund_routing['variant']):
        return PassRefundRouteHold('different-experiment-variant')
    selected = refund_match.pass_refund_route.get('variant') == refund_routing['variant']
    return with_refund_facts(refund_match, float(selected), refund_routing['reason'])


def calculate_response(pass_refund_route, refund_requested):
    first = finite(pass_refund_route.get('refund_service_pct'), 'refund_service_pct', 0, 100.0)
    second = finite(pass_refund_route.get('sale_window_days'), 'sale_window_days', 0, 365.0)
    third = finite(pass_refund_route.get('customer_segment_size'), 'customer_segment_size', 0, 10000.0)
    fourth = finite(pass_refund_route.get('assistance_wait_minutes'), 'assistance_wait_minutes', 0, 180.0)
    if min(first, second, third, fourth) < 0:
        raise Rejected('negative-operational-reading', 'operational readings must be nonnegative')
    refund_observed = fourth + (100 - first) * third / 100
    return round(refund_observed, 4)


def bind_continue_observation(refund_match, refund_criteria, refund_edition):
    capture_field = 'plan_service_updated_at'
    batch_field = 'plan_service_batch'
    now = refund_criteria.refund_case_need.refund_as_of
    pass_refund_route_records = refund_match.pass_refund_route.get('segments') or [refund_match.pass_refund_route]
    values = []
    provenance = set()
    for refund_record in pass_refund_route_records:
        if capture_field not in refund_record:
            continue
        refund_recorded = integer(refund_record[capture_field], capture_field)
        if refund_recorded > now:
            continue
        batch = identifier(refund_record.get(batch_field), batch_field)
        values.append(calculate_response(refund_record, refund_criteria.refund_constraints))
        provenance.add((refund_record['_revision'], batch, refund_recorded))
    if not values:
        return refund_match.enrich(projected_assistance_wait_minutes=None, pass_refund_route_evidence=[])
    metric = values[0]
    certified = [{'release': refund_number, 'batch': lot, 'as_of': refund_clock} for refund_number, lot, refund_clock in sorted(provenance)]
    return refund_match.enrich(projected_assistance_wait_minutes=round(metric, 3), pass_refund_route_evidence=certified,
                      continue_measure_unit='minutes', continue_rules_release=refund_edition.refund_edition_id)



def refund_observation_window(refund_match, refund_edition, refund_case_need):
    age_label = 'plan_service_max_age_seconds'
    maximum = refund_edition.refund_rules.get(age_label)
    if maximum is None:
        return True
    allowed_age = integer(maximum, age_label, 0, 604800)
    stamp_field = 'plan_service_updated_at'
    batches = refund_match.pass_refund_route.get('segments') or [refund_match.pass_refund_route]
    for refund_entry in batches:
        value = refund_entry.get(stamp_field)
        if type(value) is not int or not 0 <= refund_case_need.refund_as_of - value <= allowed_age:
            return False
    return True
