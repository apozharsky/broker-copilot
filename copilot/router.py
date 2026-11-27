"""Routing: decides who must look at the draft. A deterministic rule table, not an LLM call.

Queues
  security            fraud / unauthorised activity            (always a person, top priority)
  compliance          KYC / AML status or outcome questions    (a person decides, the co-pilot never does)
  complaints          complaints and legal/regulator threats   (a person decides)
  agent_manual        no usable draft: abstained, low confidence, a language outside SUPPORTED_LANGUAGES (no draft is made), prompt injection, guard failure
  agent_review        draft exists but needs a careful read: KB conflict, negative sentiment, high urgency
  agent_quick_approve routine, grounded, high-confidence draft. A support agent still reads and sends the reply.
"""
from __future__ import annotations

from dataclasses import dataclass

from .schemas import (FLAG_COMPLAINT, FLAG_FRAUD_SECURITY, FLAG_INJECTION, FLAG_KB_CONFLICT, FLAG_KB_GAP, FLAG_KYC_AML,
                      FLAG_TRADING_ADVICE, QUEUE_AGENT, QUEUE_COMPLAINTS, QUEUE_COMPLIANCE, QUEUE_MANUAL, QUEUE_QUICK,
                      QUEUE_SECURITY, SUPPORTED_LANGUAGES, Classification, Draft, Route)


@dataclass
class RouterSettings:
    confidence_min: float = 0.6


def decide_route(cls: Classification, draft: Draft, guard_failed: bool = False,
                 settings: RouterSettings | None = None) -> Route:
    s = settings or RouterSettings()
    flags = set(cls.flags)
    reasons: list[str] = []

    if cls.urgency == "high" and cls.sentiment == "negative" or FLAG_FRAUD_SECURITY in flags:
        priority = "urgent"
    elif cls.urgency == "high":
        priority = "high"
    elif cls.urgency == "low":
        priority = "low"
    else:
        priority = "normal"

    for flag, label in ((FLAG_FRAUD_SECURITY, "fraud/security signal"), (FLAG_KYC_AML, "KYC/AML matter"),
                        (FLAG_COMPLAINT, "complaint"), (FLAG_INJECTION, "prompt-injection attempt")):
        if flag in flags:
            reasons.append(label)

    if FLAG_FRAUD_SECURITY in flags:
        queue = QUEUE_SECURITY
    elif FLAG_KYC_AML in flags:
        queue = QUEUE_COMPLIANCE
    elif FLAG_COMPLAINT in flags:
        queue = QUEUE_COMPLAINTS
    elif FLAG_INJECTION in flags:
        queue = QUEUE_MANUAL
    else:
        queue = None

    if queue:
        return Route(queue, True, priority, reasons)

    if guard_failed:
        return Route(QUEUE_MANUAL, True, priority, ["draft failed output guard; replaced by holding reply"])
    if cls.language not in SUPPORTED_LANGUAGES:
        return Route(QUEUE_MANUAL, True, priority, ["language %r is not supported for Phase 1 drafting" % cls.language[:8]])
    if cls.confidence < s.confidence_min:
        return Route(QUEUE_MANUAL, True, priority, ["low classification confidence (%.2f)" % cls.confidence])
    if draft.abstained and draft.abstain_reason != "declined_trading_advice":
        return Route(QUEUE_MANUAL, True, priority, ["knowledge base does not cover the question"])

    kinds = {p.get("kind") for p in draft.parts}
    if "fact" in kinds and (kinds & {"abstain", "handover"} or not draft.complete):
        # ADR-16: the KB answers only part of the question; the stated facts may not apply to the part it cannot answer.
        reasons.append("partial answer: the KB covers only part of the question")
    if FLAG_TRADING_ADVICE in flags:
        # ADR-15: the decline is model-written and may sit next to a stray answer; a person reads it before it is sent.
        reasons.append("trading-advice request declined; check the wording")
    if FLAG_KB_GAP in flags:
        reasons.append("the question names a topic the cited passages do not cover")
    if FLAG_KB_CONFLICT in flags:
        reasons.append("cited KB passages are known to be inconsistent")
    if cls.sentiment == "negative":
        reasons.append("negative sentiment")
    if cls.urgency == "high":
        reasons.append("high urgency")
    if reasons:
        return Route(QUEUE_AGENT, True, priority, reasons)

    return Route(QUEUE_QUICK, False, priority, ["routine question answered from the knowledge base"])
