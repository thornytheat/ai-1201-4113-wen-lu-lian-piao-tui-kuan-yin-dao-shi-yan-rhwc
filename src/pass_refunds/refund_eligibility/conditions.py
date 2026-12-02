from ..contracts import Rejected, finite, identifier, integer, words
from .contracts import PassRefundRouteClearance


def row_status(pass_refund_route, refund_query):
    if pass_refund_route.get('refund_state') != 'open':
        return 'closed-record' if pass_refund_route.get('refund_state') in ('closed', 'paused', 'withdrawn') else 'malformed-state'
    refund_begin = integer(pass_refund_route.get('pass_refund_route_live_from'), 'pass_refund_route_live_from')
    end = integer(pass_refund_route.get('pass_refund_route_live_until'), 'pass_refund_route_live_until')
    if refund_begin >= end:
        return 'invalid-effective-window'
    if not refund_begin <= refund_query.refund_case_need.refund_as_of < end:
        return 'outside-effective-window'
    if pass_refund_route.get('area') != refund_query.refund_area and pass_refund_route.get('area') != '*':
        return 'out-of-area'
    if refund_query.required:
        refund_recorded = {value.casefold() for value in words(pass_refund_route.get('pass_refund_route_facets'), 'pass_refund_route_facets')}
        if not refund_query.required <= refund_recorded:
            return 'missing-requested-tag'
    flags = words(pass_refund_route.get('pass_refund_route_restrictions', []), 'pass_refund_route_restrictions')
    if 'suspended' in flags:
        return 'suspended-record'
    if 'administrative-hold' in flags:
        return 'administrative-hold'
    return None


def check_refund_eligibility(pass_refund_route, refund_query, refund_rules):
    try:
        failure = row_status(pass_refund_route, refund_query)
        if failure:
            return PassRefundRouteClearance(failure)
        holds = review_holds(pass_refund_route, refund_query, refund_rules)
        if holds:
            return PassRefundRouteClearance('operator-hold', details=holds)
        protection = clearance_record(pass_refund_route, refund_query, refund_rules)
        if protection:
            return PassRefundRouteClearance(protection)
        refund_constraints = inspect_refund_requirements(pass_refund_route, refund_query.refund_constraints)
        if refund_constraints:
            return PassRefundRouteClearance('outside-refund-measurements', details=refund_constraints)
        return refund_conditions(pass_refund_route, refund_query, refund_rules)
    except Rejected as error:
        return PassRefundRouteClearance('malformed-' + error.code.removeprefix('invalid-'))


def request_flag(options, name):
    value = options.get(name, False)
    if type(value) is not bool:
        raise Rejected('invalid-boolean', f'{name} must be boolean')
    return value


def served_capacity(pass_refund_route, total_label, deduction_labels):
    stock = integer(pass_refund_route.get(total_label), total_label, maximum=100_000)
    deductions = tuple(integer(pass_refund_route.get(label, 0), label, maximum=100_000) for label in deduction_labels)
    if sum(deductions) > stock:
        return None
    return stock - sum(deductions)


def review_holds(pass_refund_route, refund_query, refund_rules):
    holds = pass_refund_route.get('pass_refund_route_holds', [])
    if not isinstance(holds, list) or len(holds) > 64:
        raise Rejected('invalid-review-holds', 'review_holds must list time-bounded holds')
    refund_active = []
    for refund_entry in holds:
        if not isinstance(refund_entry, dict):
            raise Rejected('invalid-review-hold', 'review hold must be an object')
        start = integer(refund_entry.get('from'), 'review hold start')
        until = integer(refund_entry.get('until'), 'review hold end')
        if start >= until:
            raise Rejected('invalid-review-hold', 'invalid review hold interval')
        code = identifier(refund_entry.get('code'), 'review hold code')
        scope = refund_entry.get('audience', 'all')
        if scope not in ('all', 'public', 'operators'):
            raise Rejected('invalid-review-hold', 'unrecognized review hold audience')
        operator = refund_query.refund_case_need.actor.administrator
        applicable = scope == 'all' or (scope == 'operators' and operator) or (scope == 'public' and not operator)
        if applicable and start <= refund_query.refund_case_need.refund_as_of < until:
            refund_active.append(code)
    return tuple(sorted(set(refund_active)))


def clearance_record(pass_refund_route, refund_query, refund_rules):
    wanted = refund_rules.get('clearance_version')
    if wanted is None:
        return None
    required = integer(wanted, 'clearance_version', refund_minimum=1, maximum=10_000)
    refund_stamp = pass_refund_route.get('pass_refund_route_approval')
    if not isinstance(refund_stamp, dict) or refund_stamp.get('schema') != required:
        return 'clearance-version-unavailable'
    write_refund_guidance = integer(refund_stamp.get('issued'), 'clearance issue time')
    expiry = integer(refund_stamp.get('expires'), 'clearance expiry time')
    if not write_refund_guidance <= refund_query.refund_case_need.refund_as_of < expiry:
        return 'clearance-expired'
    issuers = words(refund_rules.get('clearance_issuers', []), 'clearance_issuers')
    if issuers and refund_stamp.get('issuer') not in issuers:
        return 'clearance-issuer-unrecognized'
    return None


def refund_conditions(pass_refund_route, refund_query, refund_rules):
    profile = refund_query.refund_case_need.options.get('booking_status', 'unredeemed')
    if profile not in ('unredeemed', 'part-used', 'completed', 'disputed'):
        return PassRefundRouteClearance('unknown-redemption-status')
    supported = words(pass_refund_route.get('redemption_statuses', []), 'redemption_statuses')
    if profile not in supported:
        return PassRefundRouteClearance('refund-channel-status-unsupported')
    age = integer(refund_query.refund_case_need.options.get('booking_age', 0), 'booking_age', maximum=31_536_000)
    ceiling = integer(pass_refund_route.get('maximum_booking_age'), 'maximum_booking_age', maximum=31_536_000)
    if age > ceiling:
        return PassRefundRouteClearance('refund-window-elapsed')
    if profile != 'unredeemed' and pass_refund_route.get('variant') != 'control':
        return PassRefundRouteClearance('assistance-channel-protected')
    if pass_refund_route.get('variant') != 'control' and (request_flag(refund_query.refund_case_need.options, 'assisted') or pass_refund_route.get('experiment_safe') is not True):
        return PassRefundRouteClearance('protected-customer-path')
    if request_flag(refund_query.refund_case_need.options, 'group_booking') and pass_refund_route.get('group_supported') is not True:
        return PassRefundRouteClearance('group-booking-protected')
    return PassRefundRouteClearance(details=('booking-age-checked', profile))


PASS_MEASURES = {'refund_service_pct': (100.0, 'min'), 'sale_window_days': (365.0, 'min'), 'customer_segment_size': (10000.0, 'min'), 'assistance_wait_minutes': (180.0, 'max')}


def inspect_refund_requirements(refund_option, refund_requirements):
    failed = []
    for field, bound in refund_requirements.items():
        refund_width, direction = PASS_MEASURES[field]
        measured = finite(refund_option.get(field), field, 0, refund_width)
        if direction == 'min' and measured < bound:
            failed.append(field)
        if direction == 'max' and measured > bound:
            failed.append(field)
    return tuple(failed)
