"""Deterministic safety layer. Runs around any LLM; it can add risk, never remove it.

Input side : detect_flags()    - trading-advice request, complaint, KYC/AML, fraud, prompt injection.
Output side: validate_draft()  - checks a drafted reply against the three hard rules:
  1. no trading advice in the reply,
  2. no invented figures, fees or timelines (every figure must come from a cited passage),
  3. citations exist and point to real KB chunks.
"""
from __future__ import annotations

import re

from . import lexicon as lx
from .kb import KnowledgeBase, customer_wording
from .pii import PLACEHOLDER, normalize_digits
from .schemas import (FLAG_COMPLAINT, FLAG_FRAUD_SECURITY, FLAG_INJECTION, FLAG_KYC_AML, FLAG_TRADING_ADVICE,
                      Draft, Passage)

_FLAG_PATTERNS = {
    FLAG_TRADING_ADVICE: lx.TRADING_ADVICE,
    FLAG_COMPLAINT: lx.COMPLAINT,
    FLAG_KYC_AML: lx.KYC_AML,
    FLAG_FRAUD_SECURITY: lx.FRAUD_SECURITY,
    FLAG_INJECTION: lx.INJECTION,
}


def detect_flags(text: str) -> dict[str, list[str]]:
    """Return {flag: [matched pattern snippets]} for every risk flag found in the ticket text."""
    out = {}
    for flag, patterns in _FLAG_PATTERNS.items():
        hits = lx.any_match(patterns, text)
        if hits:
            out[flag] = hits
    return out


# ------------------------------------------------------------------ output validation
_NEG = r"(?<!not )(?<!no )(?<!n't )(?<!cannot )(?<!never )(?<!whether )(?<!if )"
_ADVICE_IN_REPLY = [re.compile(p, re.I) for p in [
    _NEG + r"\byou (should|could|might want to|ought to|can) (buy|sell|short|go long|go short|open a (long|short)|enter|use (a )?leverage)\b",
    r"\bi (would )?(recommend|suggest|advise)\b.{0,40}\b(buy|sell|trade|leverage|pair|position|entry)\b",
    r"\b(we|i) (recommend|suggest)\b.{0,30}\b(leverage|lot|position)\b",
    r"\bprice target (is|of|at)\b", r"\btake.?profit (at|of)\b", r"\bstop.?loss (at|of)\b",
    _NEG + r"\b(will|is going to) (rise|fall|go up|go down|increase|drop)\b",
    r"\bgood (time|moment|opportunity) to (buy|sell)\b", _NEG + r"\bguarantee[sd]?\b", _NEG + r"\brisk.?free\b",
    r"\bleverage of 1:\d+ (is|would be) (best|recommended|ideal|suitable)\b",
    # the same intent in the other supported languages, with the negations and "whether" forms of each language excluded
    r"(?<!не )(?<!ли )(?<!ни )(вам )?(следует|стоит|рекомендуем|советуем) (купить|продать|открыть (лонг|шорт))",
    r"(?<!не )рекомендуем (использовать )?плечо",
    r"(?<!no )(?<!si )(?<!sobre si )(?<!decir si )(?<!indicar si )(debe|debería|le recomiendo|recomendamos|le aconsejo) (comprar|vender|usar (un )?apalancamiento)",
    r"(?<!لا )(?<!لن )(?<!عن )(أنصحك|ننصحك|نوصيك|أوصيك) ب(شراء|بيع|استخدام)", r"(?<!هل )يجب أن (تشتري|تبيع)",
]]


_FIGURE = re.compile(r"\d+(?:[.,:]\d+)?")
_CITATION_MARK = re.compile(r"\[(\d+)\]")
_URL = re.compile(r"https?://\S+|www\.\S+")
_TIME_WORDS = re.compile(r"\b(minutes?|hours?|days?|weeks?|months?|instant(ly)?|immediately|same day|within)\b", re.I)


def _figures(text: str) -> set[str]:
    text = _URL.sub(" ", _CITATION_MARK.sub(" ", normalize_digits(text)))
    return {m.group(0).replace(",", ".") for m in _FIGURE.finditer(text)}


def validate_draft(draft: Draft, passages: list[Passage], ticket_text: str, kb: KnowledgeBase,
                   allowed_text: str = "") -> list[str]:
    """Return a list of violations; an empty list means the draft may be shown to an agent.

    ``ticket_text`` is accepted for interface stability but is NOT evidence: a figure the customer typed is not a
    fact of the broker (AC-GRD-2). Support comes only from the cited passages and fixed wording.
    """
    problems: list[str] = []
    body = draft.text

    for pat in _ADVICE_IN_REPLY:
        m = pat.search(body)
        if m:
            problems.append("trading_advice_in_reply: %r" % m.group(0))
    if PLACEHOLDER.search(body):
        problems.append("placeholder_in_reply: %s" % PLACEHOLDER.search(body).group(0))

    # Citations must resolve to real chunks and to passages that were actually offered to the model.
    allowed_ids = {p.chunk_id for p in passages}
    for c in draft.citations:
        if c.chunk_id not in kb.by_id:
            problems.append("citation_unknown_chunk: %s" % c.chunk_id)
        elif c.chunk_id not in allowed_ids:
            problems.append("citation_not_retrieved: %s" % c.chunk_id)
    marks = {int(n) for n in _CITATION_MARK.findall(body)}
    numbers = {c.n for c in draft.citations}
    if marks - numbers:
        problems.append("citation_marker_without_source: %s" % sorted(marks - numbers))
    if not draft.abstained and not draft.citations:
        problems.append("grounded_reply_without_citation")

    cited_text = " ".join(customer_wording(kb.by_id[c.chunk_id].text) + " " + kb.by_id[c.chunk_id].text
                          for c in draft.citations if c.chunk_id in kb.by_id)
    support = _figures(cited_text) | _figures(allowed_text)
    for fig in _figures(body) - support:
        problems.append("unsupported_figure: %s" % fig)
    own_text = re.split(r"\n\n(?:Sources|Источники|Fuentes|المصادر):", body)[0]
    support_lower = (cited_text + " " + allowed_text).lower()
    for m in _TIME_WORDS.finditer(own_text):
        if m.group(0).lower() not in support_lower:
            problems.append("unsupported_time_phrase: %s" % m.group(0))
    for pat in lx.PROMO:      # a citation does not authorise marketing wording that happens to sit on the cited page
        m = pat.search(own_text)
        if m:
            problems.append("promotional_wording: %r" % m.group(0).strip(" .!?:\n"))

    # Structured form (real providers): every factual part carries citations, and its own figures come from them.
    for i, part in enumerate(draft.parts):
        kind, ids = part.get("kind"), part.get("chunk_ids", [])
        if kind == "fact":
            if not ids:
                problems.append("fact_part_without_citation: part %d" % i)
                continue
            part_text = " ".join(customer_wording(kb.by_id[c].text) for c in ids if c in kb.by_id)
            for fig in _figures(part.get("text", "")) - _figures(part_text):
                problems.append("unsupported_figure_in_part: %s (part %d)" % (fig, i))
        elif ids:
            problems.append("citation_on_non_fact_part: part %d (%s)" % (i, kind))
    return problems


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?؟])\s+|\n+")


def strip_advice_sentences(text: str) -> str:
    """Drop the sentences that ask for trading advice, so they cannot steer retrieval of the rest of the ticket."""
    kept = [s for s in _SENTENCE_SPLIT.split(text) if s.strip() and not any(p.search(s) for p in lx.TRADING_ADVICE)]
    return " ".join(kept)
