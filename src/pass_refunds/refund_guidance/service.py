from hashlib import sha256

from ..contracts import encode
from .contracts import RefundGuidanceCounts, FALLBACK, READY, SUBJECT_FIELD, verify_refund_items
from .receipt import refund_release_consistency, format_refund_guidance, plan_service_report, document_refund_evidence, handoff_note, reconcile_reasons
from ..refund_rollouts.term_rulings import OUT_OF_AREA, WITHDRAWN


def ruling_reasons(term_rulings):
    reasons = {}
    for ruling in term_rulings:
        if ruling['ruling'] in (WITHDRAWN, OUT_OF_AREA):
            reasons[ruling['ruling']] = reasons.get(ruling['ruling'], 0) + 1
    return reasons


def write_refund_guidance(refund_edition, refund_query, refund_options, screened, refund_context, refund_selection, term_rulings=()):
    refund_docket = format_refund_guidance(refund_selection, refund_query, refund_edition)
    verify_refund_items(refund_docket.items, SUBJECT_FIELD)
    document_refund_evidence(refund_docket.items, refund_selection.found)
    refund_counts = RefundGuidanceCounts(refund_options.indexed, len(refund_options.refund_matches), len(screened.refund_eligible),
                      len(refund_context.refund_matches), len(refund_docket.items))
    refund_response = {'state': READY if refund_docket.items else FALLBACK, 'items': refund_docket.items,
                'release': refund_edition.refund_edition_id, 'live_release': refund_edition.refund_head_version, 'at': refund_query.refund_case_need.refund_as_of,
                'request_id': refund_query.refund_case_need.refund_token, 'matched_terms': list(refund_query.refund_terms), 'rewrites': list(refund_query.refund_changes),
                'refund_processing_counts': refund_counts.as_dict(), 'reasons': reconcile_reasons(refund_options, screened, refund_context, refund_selection),
                'notes': list(refund_selection.notes), 'term_rulings': list(term_rulings)} | refund_docket.extra | plan_service_report(refund_docket, refund_selection, refund_query, refund_edition)
    for reason, count in ruling_reasons(term_rulings).items():
        refund_response['reasons'][reason] = refund_response['reasons'].get(reason, 0) + count
    if refund_query.write_refund_guidance:
        refund_response['notes'].append(refund_query.write_refund_guidance)
    if not refund_docket.items and not refund_response['reasons'] and not refund_query.write_refund_guidance:
        refund_response['reasons']['no-match'] = 1
    action = handoff_note(refund_edition, refund_query, refund_docket.items, refund_response['reasons'])
    if action:
        refund_response['handoff'] = action
    refund_response.update(refund_release_consistency(refund_docket.items, refund_edition.refund_edition_id))
    refund_receipt_body = {field: value for field, value in refund_response.items() if field != 'request_id'}
    refund_response['receipt'] = sha256(encode(refund_receipt_body).encode()).hexdigest()[:24]
    return refund_response
