from copilot.router import decide_route
from copilot.schemas import Classification, Draft


def cls(**kw):
    base = dict(category="deposit", urgency="normal", language="en", sentiment="neutral", flags=[], confidence=0.9)
    base.update(kw)
    return Classification(**base)


GROUNDED = Draft("ok", [], abstained=False)
ABSTAIN = Draft("sorry", [], abstained=True, abstain_reason="kb_no_coverage")


def test_routine_grounded_ticket_is_quick_approve():
    r = decide_route(cls(), GROUNDED)
    assert (r.queue, r.review_required) == ("agent_quick_approve", False)


def test_specialist_queues_always_require_review():
    for flag, queue in (("fraud_security", "security"), ("kyc_aml", "compliance"), ("complaint", "complaints")):
        r = decide_route(cls(flags=[flag]), GROUNDED)
        assert (r.queue, r.review_required) == (queue, True)


def test_precedence_security_then_compliance_then_complaints():
    r = decide_route(cls(flags=["complaint", "kyc_aml", "fraud_security"]), GROUNDED)
    assert r.queue == "security" and r.priority == "urgent"
    assert decide_route(cls(flags=["complaint", "kyc_aml"]), GROUNDED).queue == "compliance"


def test_abstain_low_confidence_unknown_language_go_to_manual():
    assert decide_route(cls(), ABSTAIN).queue == "agent_manual"
    assert decide_route(cls(confidence=0.4), GROUNDED).queue == "agent_manual"
    assert decide_route(cls(language="unknown"), GROUNDED).queue == "agent_manual"
    assert decide_route(cls(flags=["prompt_injection"]), GROUNDED).queue == "agent_manual"


def test_declined_trading_advice_is_reviewed_by_a_person_not_quick_approved():
    """ADR-15 / AC-ADV-6: the decline is model-written, so a person reads it. It is also not an abstention."""
    declined = Draft("no advice", [], abstained=True, abstain_reason="declined_trading_advice")
    r = decide_route(cls(category="trading_advice", flags=["trading_advice"]), declined)
    assert (r.queue, r.review_required) == ("agent_review", True)
    assert any("trading-advice" in x for x in r.reasons)


def test_conflict_negative_sentiment_and_urgency_force_agent_review():
    assert decide_route(cls(flags=["kb_conflict"]), GROUNDED).queue == "agent_review"
    assert decide_route(cls(sentiment="negative"), GROUNDED).queue == "agent_review"
    r = decide_route(cls(urgency="high", sentiment="negative"), GROUNDED)
    assert r.queue == "agent_review" and r.priority == "urgent"


def test_guard_failure_goes_to_manual():
    assert decide_route(cls(), GROUNDED, guard_failed=True).queue == "agent_manual"


def test_partial_answer_is_reviewed_not_quick_approved():
    """ADR-16: facts plus 'a person will check the rest' means the facts may not apply to the unanswered part."""
    parts = [{"kind": "fact", "text": "From 8 USD", "chunk_ids": ["x"]}, {"kind": "handover", "text": "We will check FPX", "chunk_ids": []}]
    r = decide_route(cls(), Draft("t", [], abstained=False, parts=parts))
    assert (r.queue, r.review_required) == ("agent_review", True) and any("partial answer" in x for x in r.reasons)
    full = [{"kind": "fact", "text": "From 8 USD", "chunk_ids": ["x"]}, {"kind": "closing", "text": "Bye", "chunk_ids": []}]
    assert decide_route(cls(), Draft("t", [], abstained=False, parts=full)).queue == "agent_quick_approve"
