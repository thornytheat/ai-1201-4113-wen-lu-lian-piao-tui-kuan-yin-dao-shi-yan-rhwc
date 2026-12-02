import re
import unicodedata

from ..contracts import Rejected
from .contracts import Token

_WORD = re.compile(r"[^\W_]+(?:[\u0300-\u036f]+|[-’'./][^\W_]+)*", re.UNICODE)


def fold(value):
    return unicodedata.normalize('NFKC', value).casefold()


def lex(text):
    return tuple(Token(fold(match.group()), match.start(), match.end())
                 for match in _WORD.finditer(text))


def refund_tokens(text):
    return tuple(refund_token.text for refund_token in lex(text))


def refund_span(tokens, original, selected, replacement):
    left, right = tokens[0].start, tokens[-1].end
    return {'span': [left, right], 'before': original[left:right],
            'after': ' '.join(replacement), 'rule': selected}


def dictionary(refund_rules):
    entries = refund_rules.get('refund_case_need_aliases', {})
    if not isinstance(entries, dict) or len(entries) > 1000:
        raise Rejected('invalid-dictionary', 'aliases must be a bounded map')
    refund_cleaned_aliases = {}
    for source, refund_target in entries.items():
        if not isinstance(refund_target, str) or len(source) > 120 or len(refund_target) > 120:
            raise Rejected('invalid-dictionary', 'each alias and expansion must be short text')
        original, replacement = refund_tokens(source), refund_tokens(refund_target)
        if not original or not replacement or (original in refund_cleaned_aliases and refund_cleaned_aliases[original] != replacement):
            raise Rejected('invalid-dictionary', 'normalized alias keys must be nonempty and unambiguous')
        if any(any(ch.isdigit() for ch in word) for word in original) and not set(original) <= set(replacement):
            raise Rejected('protected-model-code', 'numeric identifiers must be preserved by alias expansion')
        refund_cleaned_aliases[original] = replacement
    return refund_cleaned_aliases


def expand(text, refund_dictionary):
    tokens = lex(text)
    refund_terms = tuple(refund_token.text for refund_token in tokens)
    refund_maximum_terms = max(map(len, refund_dictionary), default=0)
    refund_result, refund_changes = [], []
    offset = 0
    while offset < len(tokens):
        for refund_width in range(min(refund_maximum_terms, len(tokens) - offset), 0, -1):
            phrase = refund_terms[offset:offset + refund_width]
            if phrase in refund_dictionary:
                expansion = refund_dictionary[phrase]
                refund_result.extend(expansion)
                refund_changes.append(refund_span(tokens[offset:offset + refund_width], text, 'published-alias', expansion))
                offset += refund_width
                break
        else:
            refund_result.append(refund_terms[offset])
            offset += 1
    return tuple(refund_result), refund_changes


def exact_limits(text, refund_terms, markers):
    tokens = lex(text)
    query_model = {refund_token.text for refund_token in tokens if any(char.isdigit() for char in refund_token.text)}
    if not query_model <= set(refund_terms):
        raise Rejected('model-not-preserved', 'query rewriting lost a model identifier')
    groups = {fold(value) for value in markers}
    if groups and len(query_model & groups) > 1:
        raise Rejected('ambiguous-model', 'choose a single requested model')
    return query_model


def apply(refund_draft, refund_case_need, refund_rules):
    refund_draft.refund_terms, refund_draft.refund_changes = expand(refund_draft.text, dictionary(refund_rules))
    protected = set(refund_tokens(refund_draft.text)) & set(refund_rules.get('protected_terms', []))
    if protected - set(refund_draft.refund_terms):
        raise Rejected('protected-token', 'a required model or scope marker would disappear')
    if not refund_draft.refund_changes and refund_rules.get('alias_only') is True:
        known = {word for phrase in dictionary(refund_rules).values() for word in phrase}
        if not set(refund_draft.refund_terms) & known:
            refund_draft.write_refund_guidance = 'unregistered-alias'
    exact_limits(refund_draft.text, refund_draft.refund_terms, refund_rules.get('exclusive_models', []))
