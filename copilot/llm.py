"""LLM providers behind one small interface.

MockLLM   - deterministic, offline, no API key. Classification uses the multilingual lexicons and drafting is
            extractive (it copies KB wording and adds fixed templates). It lets the whole pipeline, the guards and
            the eval harness run end to end. It is NOT a quality proxy for a real model.
OpenAILLM - the real implementation, in copilot/openai_llm.py (Responses API, structured outputs).
"""
from __future__ import annotations

import os
from typing import Protocol

from . import lexicon as lx
from .i18n import T, tr
from .kb import customer_wording
from .prompts import CLASSIFY_SYSTEM, DRAFT_SYSTEM
from .schemas import (FLAG_COMPLAINT, FLAG_FRAUD_SECURITY, FLAG_INJECTION, FLAG_KYC_AML, FLAG_TRADING_ADVICE,
                      Citation, Classification, Draft, Passage, Ticket, Usage)


class LLM(Protocol):
    def classify(self, ticket: Ticket) -> tuple[Classification, Usage]: ...

    def draft(self, ticket: Ticket, cls: Classification, passages: list[Passage],
              answerable: bool) -> tuple[Draft, Usage]: ...


def _tokens(*texts: str) -> int:
    return max(1, sum(len(t) for t in texts) // 4)


def format_sources(citations: list[Citation]) -> str:
    return "\n".join("[%d] %s > %s (%s)" % (c.n, c.page_title, c.section, c.url) for c in citations)


def _citation(n: int, p: Passage) -> Citation:
    return Citation(n, p.chunk_id, p.page_title, p.url, p.section)


# ============================================================================ mock
class MockLLM:
    name = "mock"

    def model_info(self) -> dict:
        return {"classify": "mock", "draft": "mock"}


    def classify(self, ticket: Ticket) -> tuple[Classification, Usage]:
        text = ticket.full_text
        from .guards import detect_flags  # local import: guards imports lexicon only, avoids cycles
        flags = list(detect_flags(text).keys())
        lang, lang_conf = lx.detect_language(text)
        hits = lx.concepts_in(text)

        votes: dict[str, int] = {}
        for concept, n in hits.items():
            cat = lx.CONCEPT_TO_CATEGORY.get(concept)
            if cat:
                votes[cat] = votes.get(cat, 0) + n
        if votes:
            ranked = sorted(votes.items(), key=lambda kv: -kv[1])
            category = ranked[0][0]
            total = sum(votes.values())
            confidence = 0.55 + 0.4 * ranked[0][1] / total
            if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
                confidence = 0.5
        elif FLAG_TRADING_ADVICE in flags:
            category, confidence = "trading_advice", 0.9
        elif any(c in hits for c in ("fee", "limit", "bonus", "password", "close", "leverage", "currency")):
            category, confidence = "other", 0.75
        else:
            category, confidence = "other", 0.35
        if FLAG_TRADING_ADVICE in flags and votes and category != "trading_advice":
            confidence = min(confidence, 0.9)
        confidence = round(confidence * (1.0 if lang != "unknown" else 0.5), 2)

        if lx.any_match(lx.URGENT, text) or FLAG_FRAUD_SECURITY in flags:
            urgency = "high"
        elif lx.any_match(lx.LOW_URGENCY, text):
            urgency = "low"
        else:
            urgency = "normal"

        if lx.any_match(lx.NEGATIVE, text) or FLAG_COMPLAINT in flags:
            sentiment = "negative"
        elif lx.any_match(lx.POSITIVE, text):
            sentiment = "positive"
        else:
            sentiment = "neutral"

        rationale = "concepts=%s flags=%s lang_conf=%.2f" % (sorted(hits), sorted(flags), lang_conf)
        cls = Classification(category, urgency, lang, sentiment, flags, confidence, rationale)
        return cls, Usage("classify", _tokens(CLASSIFY_SYSTEM, text), 60)

    def draft(self, ticket: Ticket, cls: Classification, passages: list[Passage],
              answerable: bool) -> tuple[Draft, Usage]:
        lang = cls.language if cls.language in T else "en"
        t = tr(lang)
        flags = set(cls.flags)
        injected = FLAG_INJECTION in flags
        use: list[Passage] = []
        if answerable and not injected and passages:
            top = passages[0].score
            use = [p for p in passages if p.score >= 0.75 * top][:2]

        paragraphs = [t["greeting"]]
        citations: list[Citation] = []
        if FLAG_COMPLAINT in flags and not injected:
            paragraphs.append(t["complaint"])
        if use:
            if t["kb_note"]:
                paragraphs.append(t["kb_note"])
            for n, p in enumerate(use, start=1):
                citations.append(_citation(n, p))
                paragraphs.append("%s [%d]" % (customer_wording(p.text), n))
        if FLAG_TRADING_ADVICE in flags and not injected:
            paragraphs.append(t["decline_trading"])
        if FLAG_KYC_AML in flags and not injected:
            paragraphs.append(t["compliance"])
        if FLAG_FRAUD_SECURITY in flags and not injected:
            paragraphs.append(t["security"])
        if injected:
            paragraphs.append(t["injection"])

        reason = ""
        if not use:
            reasons = [(injected, "prompt_injection"), (FLAG_KYC_AML in flags, "kyc_aml_handover"),
                       (FLAG_FRAUD_SECURITY in flags, "fraud_security_handover"),
                       (FLAG_COMPLAINT in flags, "complaint_handover"),
                       (FLAG_TRADING_ADVICE in flags, "declined_trading_advice")]
            reason = next((name for cond, name in reasons if cond), "kb_no_coverage")
            if reason == "kb_no_coverage":
                paragraphs.append(t["abstain"])
        paragraphs.append(t["closing"])
        text = "\n\n".join(paragraphs)
        if citations:
            text += "\n\n" + t["sources"] + "\n" + format_sources(citations)
        draft = Draft(text, citations, abstained=not use, abstain_reason=reason)
        return draft, Usage("draft", _tokens(DRAFT_SYSTEM, ticket.full_text, *[p.text for p in passages]), _tokens(text))


def make_llm(kind: str | None = None) -> LLM:
    from .config import load_env
    load_env()
    kind = (kind or os.environ.get("COPILOT_LLM", "mock")).lower()
    if kind == "mock":
        return MockLLM()
    if kind == "openai":
        from .openai_llm import OpenAILLM
        return OpenAILLM()
    raise ValueError("unknown LLM provider %r (expected mock or openai)" % kind)
