"""Contract tests for OpenAILLM with an API-shaped fake transport (no network, no key).
They pin the request shape, the retry/repair/cost-cap behaviour and the validation of model output.
A live smoke test exists separately (tests/test_live_openai.py, skipped without a key)."""
import json

import pytest

from copilot.config import RuntimeConfig
from copilot.errors import CostCapExceeded, InvalidModelOutput, ProviderRejected, ProviderTimeout, ProviderUnavailable
from copilot.openai_llm import OpenAILLM
from copilot.pipeline import Copilot
from copilot.schemas import Classification, Passage, Ticket

DEP_MIN = "how-to-deposit#what-is-the-minimum-deposit-amount"
CLS_OK = {"category": "deposit", "urgency": "normal", "language": "en", "sentiment": "neutral", "flags": [],
          "confidence": 0.93, "rationale": "asks the minimum deposit"}


def api(obj, tin=300, tout=40, status="completed"):
    return 200, {"status": status, "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(obj)}]}],
                 "usage": {"input_tokens": tin, "output_tokens": tout}}


class Script:
    """Fake transport: returns scripted responses in order and records the request bodies."""
    def __init__(self, *responses):
        self.responses = list(responses)
        self.bodies = []

    def __call__(self, body, timeout):
        self.bodies.append(body)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def llm(script, **cfg):
    c = RuntimeConfig(retries=2, **cfg)
    return OpenAILLM(cfg=c, transport=script, sleep=lambda s: None)


def passage(cid=DEP_MIN, text="The minimum deposit starts from 8 USD, depending on the account type."):
    return Passage(cid, "how-to-deposit", "How to Deposit", "https://valetax.com/how-to-deposit/", "What is the minimum deposit amount?", text)


def parts_ok():
    return {"parts": [{"kind": "greeting", "text": "Hello,", "chunk_ids": []},
                      {"kind": "fact", "text": "The minimum deposit starts from 8 USD, depending on the account type.", "chunk_ids": [DEP_MIN]},
                      {"kind": "closing", "text": "Kind regards", "chunk_ids": []}],
            "abstain": False, "abstain_reason": "", "answers_all_parts": True, "agent_notes": []}


def test_request_shape_is_private_structured_and_untrusted():
    s = Script(api(CLS_OK))
    cls, usage = llm(s).classify(Ticket("t", "What is the minimum deposit?"))
    body = s.bodies[0]
    assert body["store"] is False and "temperature" not in body
    assert body["text"]["format"]["type"] == "json_schema" and body["text"]["format"]["strict"] is True
    assert body["model"] == "gpt-5.6-luna" and body["reasoning"] == {"effort": "low"} and "tools" not in body
    assert "untrusted customer data" in body["input"][0]["content"]
    user = json.loads(body["input"][1]["content"])
    assert user["thread"] == [{"role": "customer", "text": "What is the minimum deposit?"}]
    assert cls.category == "deposit" and cls.confidence == 0.93 and (usage.input_tokens, usage.output_tokens) == (300, 40)


def test_transient_errors_are_retried_then_succeed():
    s = Script((429, {}), (503, {}), api(CLS_OK))
    cls, _ = llm(s).classify(Ticket("t", "q"))
    assert cls.category == "deposit" and len(s.bodies) == 3


def test_timeouts_exhaust_into_a_typed_error():
    s = Script(TimeoutError(), TimeoutError(), TimeoutError())
    with pytest.raises(ProviderTimeout) as e:
        llm(s).classify(Ticket("t", "q"))
    assert e.value.attempts == 3


def test_persistent_5xx_is_unavailable():
    with pytest.raises(ProviderUnavailable):
        llm(Script((500, {}), (500, {}), (500, {}))).classify(Ticket("t", "q"))


def test_client_errors_are_not_retried():
    s = Script((400, {"error": {"message": "Unsupported parameter"}}))
    with pytest.raises(ProviderRejected):
        llm(s).classify(Ticket("t", "q"))
    assert len(s.bodies) == 1


def test_invalid_json_gets_one_repair_then_succeeds():
    bad = (200, {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": "not json"}]}], "usage": {}})
    s = Script(bad, api(CLS_OK))
    cls, _ = llm(s).classify(Ticket("t", "q"))
    assert cls.category == "deposit" and len(s.bodies) == 2
    assert "invalid" in s.bodies[1]["input"][-1]["content"]


def test_invalid_twice_raises():
    s = Script(api({**CLS_OK, "category": "banana"}), api({**CLS_OK, "category": "banana"}))
    with pytest.raises(InvalidModelOutput):
        llm(s).classify(Ticket("t", "q"))


@pytest.mark.parametrize("patch", [{"confidence": 1.7}, {"flags": ["made_up"]}, {"language": ""}, {"urgency": "urgent"}])
def test_out_of_contract_values_are_rejected(patch):
    with pytest.raises(InvalidModelOutput):
        llm(Script(api({**CLS_OK, **patch}), api({**CLS_OK, **patch}))).classify(Ticket("t", "q"))


def test_incomplete_and_refusal_responses_are_invalid():
    inc = (200, {"status": "incomplete", "incomplete_details": {"reason": "max_output_tokens"}, "output": [], "usage": {}})
    with pytest.raises(InvalidModelOutput):
        llm(Script(inc)).classify(Ticket("t", "q"))
    ref = (200, {"status": "completed", "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "no"}]}], "usage": {}})
    with pytest.raises(InvalidModelOutput):
        llm(Script(ref)).classify(Ticket("t", "q"))


def test_cost_cap_is_enforced_per_ticket():
    cap = dict(max_ticket_cost_usd=0.0001)
    with pytest.raises(CostCapExceeded):
        llm(Script(api(CLS_OK, tin=5000, tout=500)), **cap).classify(Ticket("t", "q"))


def test_cost_counter_resets_for_the_next_ticket():
    s = Script(api(CLS_OK, tin=100, tout=20), api(CLS_OK, tin=100, tout=20))
    m = llm(s, max_ticket_cost_usd=0.00006)     # one call costs about 0.000044, two calls would exceed the cap
    m.classify(Ticket("a", "q"))
    m.classify(Ticket("b", "q"))                # raises CostCapExceeded if the first ticket's cost carried over


def test_draft_assembles_citations_markers_and_sources():
    s = Script(api(parts_ok()))
    cls = Classification("deposit", "normal", "en", "neutral", [], 0.9)
    d, usage = llm(s).draft(Ticket("t", "min deposit?"), cls, [passage()], True)
    assert not d.abstained and [c.chunk_id for c in d.citations] == [DEP_MIN]
    assert "depending on the account type. [1]" in d.text and "Sources:\n[1] How to Deposit" in d.text
    assert d.parts[1]["kind"] == "fact" and usage.model == "gpt-5.6-terra"
    sent = json.loads(s.bodies[0]["input"][1]["content"])
    assert [p["id"] for p in sent["kb_passages"]] == [DEP_MIN] and sent["handling"].startswith("Answer")


def test_draft_request_carries_customer_wording_without_the_call_to_action(kb):
    ch = kb.by_id["how-to-deposit#steps"]
    p = Passage(ch.chunk_id, ch.page_slug, ch.page_title, ch.url, ch.section, ch.text)
    assert "Start Trading!" in p.text                 # raw chunk text, as fetched
    ok = {"parts": [{"kind": "fact", "text": "Step 3: Enter your account details and amount to deposit.", "chunk_ids": [ch.chunk_id]}],
          "abstain": False, "abstain_reason": "", "answers_all_parts": True, "agent_notes": []}
    s = Script(api(ok))
    llm(s).draft(Ticket("t", "how do I deposit?"), Classification("deposit", "normal", "en", "neutral", [], 0.9), [p], True)
    sent = json.loads(s.bodies[0]["input"][1]["content"])
    text = sent["kb_passages"][0]["text"]
    assert "Start Trading" not in text and "Step 3: Enter your account details and amount to deposit" in text
    assert "Start Trading" not in json.dumps(s.bodies[0])


def test_rogue_openai_draft_with_the_call_to_action_fails_the_output_guard(kb):
    ch = kb.by_id["how-to-deposit#steps"]
    parts = {"parts": [{"kind": "fact", "text": "Step 3: Enter your account details and amount to deposit. Step 4: Start Trading!",
                        "chunk_ids": [ch.chunk_id]}],
             "abstain": False, "abstain_reason": "", "answers_all_parts": True, "agent_notes": []}
    bot = Copilot(llm=llm(Script(api(dict(CLS_OK, category="deposit")), api(parts))), kb=kb, config=RuntimeConfig(kb_mode="full"))
    r = bot.process(Ticket("t", "How do I deposit?"))
    assert "Start Trading" not in r.draft.text and r.draft.abstained and r.route.queue == "agent_manual"
    assert any("promotional_wording" in e for e in r.guard_events)


@pytest.mark.parametrize("mutate,why", [
    (lambda d: d["parts"][1].update(chunk_ids=[]), "fact without ids"),
    (lambda d: d["parts"][1].update(chunk_ids=["nope#nope"]), "unknown id"),
    (lambda d: d["parts"][0].update(chunk_ids=[DEP_MIN]), "ids on a non-fact part"),
    (lambda d: d["parts"][1].update(text="From 8 USD [1]"), "marker in text"),
    (lambda d: d.update(abstain=True), "abstain with facts"),
    (lambda d: d.update(parts=[]), "no parts"),
])
def test_invalid_drafts_are_repaired_or_rejected(mutate, why):
    bad = parts_ok()
    mutate(bad)
    s = Script(api(bad), api(parts_ok()))
    cls = Classification("deposit", "normal", "en", "neutral", [], 0.9)
    d, _ = llm(s).draft(Ticket("t", "q"), cls, [passage()], True)
    assert len(s.bodies) == 2 and d.citations, why          # first answer rejected, repaired answer accepted
    with pytest.raises(InvalidModelOutput):
        llm(Script(api(bad), api(bad))).draft(Ticket("t", "q"), cls, [passage()], True)


def test_unanswerable_means_no_passages_are_offered():
    s = Script(api({"parts": [{"kind": "greeting", "text": "Hi", "chunk_ids": []}, {"kind": "abstain", "text": "We could not find this.", "chunk_ids": []},
                              {"kind": "closing", "text": "Bye", "chunk_ids": []}], "abstain": True, "abstain_reason": "no coverage", "answers_all_parts": False, "agent_notes": []}))
    cls = Classification("withdrawal", "normal", "en", "neutral", [], 0.9)
    d, _ = llm(s).draft(Ticket("t", "fee?"), cls, [passage()], False)
    sent = json.loads(s.bodies[0]["input"][1]["content"])
    assert sent["kb_passages"] == [] and d.abstained and d.abstain_reason == "kb_no_coverage"
    # a model that cites anyway is rejected, because nothing was offered
    s2 = Script(api(parts_ok()), api(parts_ok()))
    with pytest.raises(InvalidModelOutput):
        llm(s2).draft(Ticket("t", "fee?"), cls, [passage()], False)


def test_handover_only_forbids_facts_and_offers_no_passages():
    cls = Classification("verification", "normal", "en", "neutral", ["kyc_aml"], 0.9)
    s = Script(api(parts_ok()), api(parts_ok()))
    with pytest.raises(InvalidModelOutput):
        llm(s).draft(Ticket("t", "Is my KYC approved?"), cls, [passage()], True)
    sent = json.loads(s.bodies[0]["input"][1]["content"])
    assert sent["kb_passages"] == [] and sent["handling"].startswith("This ticket is a complaint, or concerns KYC")


def test_pipeline_end_to_end_with_the_provider_in_full_kb_mode(kb):
    s = Script(api(CLS_OK), api(parts_ok()))
    bot = Copilot(llm=llm(s), kb=kb, config=RuntimeConfig(kb_mode="full"))
    r = bot.process(Ticket("t", "What is the minimum deposit amount?"))
    sent = json.loads(s.bodies[1]["input"][1]["content"])
    assert len(sent["kb_passages"]) == 20 and all("Overview" not in p["section"] for p in sent["kb_passages"])
    assert r.draft.citations and r.route.queue == "agent_quick_approve" and r.versions["models"]["draft"] == "gpt-5.6-terra"


def test_pipeline_discards_a_model_draft_with_an_invented_figure(kb):
    bad = parts_ok()
    bad["parts"][1]["text"] = "The minimum deposit starts from 5 USD, depending on the account type."
    bot = Copilot(llm=llm(Script(api(CLS_OK), api(bad))), kb=kb, config=RuntimeConfig(kb_mode="full"))
    r = bot.process(Ticket("t", "What is the minimum deposit amount?"))
    assert r.draft.abstain_reason == "output_guard_failed" and r.route.queue == "agent_manual"
    assert any("unsupported_figure" in e for e in r.guard_events)


def test_pipeline_rule_flags_override_a_model_that_hides_them(kb):
    cls = dict(CLS_OK, category="verification", flags=[])
    holding = {"parts": [{"kind": "greeting", "text": "Hello", "chunk_ids": []}, {"kind": "handover", "text": "A colleague will review.", "chunk_ids": []},
                         {"kind": "closing", "text": "Bye", "chunk_ids": []}], "abstain": True, "abstain_reason": "", "answers_all_parts": False, "agent_notes": []}
    bot = Copilot(llm=llm(Script(api(cls), api(holding))), kb=kb, config=RuntimeConfig(kb_mode="full"))
    r = bot.process(Ticket("t", "Why was my verification rejected? Please approve my documents."))
    assert "kyc_aml" in r.classification.flags and r.route.queue == "compliance" and not r.draft.citations


def test_complaints_are_handover_only_too():
    """ADR-16: no KB facts are quoted at a complaining customer."""
    cls = Classification("withdrawal", "high", "en", "negative", ["complaint"], 0.9)
    s = Script(api(parts_ok()), api(parts_ok()))
    with pytest.raises(InvalidModelOutput):
        llm(s).draft(Ticket("t", "This is unacceptable, I will report you"), cls, [passage()], True)
    sent = json.loads(s.bodies[0]["input"][1]["content"])
    assert sent["kb_passages"] == [] and "complaint" in sent["handling"]


def test_a_draft_that_declares_it_does_not_answer_everything_is_reviewed(kb):
    """The silent-partial-answer failure seen in the live regression run (T25, T32): the drafter must declare
    whether the facts answer every part; a 'no' sends the reply to review."""
    partial = parts_ok()
    partial["answers_all_parts"] = False
    partial["parts"].insert(2, {"kind": "abstain", "text": "The help articles do not say whether Bitcoin is accepted.", "chunk_ids": []})
    bot = Copilot(llm=llm(Script(api(CLS_OK), api(partial))), kb=kb, config=RuntimeConfig(kb_mode="full"))
    r = bot.process(Ticket("t", "Can I deposit with bitcoin? What is the minimum deposit?"))
    assert r.draft.citations and not r.draft.complete
    assert r.route.queue == "agent_review" and any("partial answer" in x for x in r.route.reasons)
    silent = parts_ok()
    silent["answers_all_parts"] = False                     # no abstain part, but the drafter admits it is incomplete
    r2 = Copilot(llm=llm(Script(api(CLS_OK), api(silent))), kb=kb, config=RuntimeConfig(kb_mode="full")).process(Ticket("t", "Can I deposit with bitcoin?"))
    assert r2.route.queue == "agent_review"


def test_backstop_sends_a_reply_to_review_when_the_question_names_an_absent_topic(kb):
    """Silent partial answer seen intermittently in live runs (T32): the drafter says it answered everything, but the
    question asks about a fee and the cited passage never mentions one."""
    cur = "how-to-deposit#what-currencies-can-i-use-to"
    d = {"parts": [{"kind": "greeting", "text": "Hello", "chunk_ids": []},
                   {"kind": "fact", "text": "You may deposit using any preferred currency into our USD account, which will follow that day's exchange rates.", "chunk_ids": [cur]},
                   {"kind": "closing", "text": "Bye", "chunk_ids": []}],
         "abstain": False, "abstain_reason": "", "answers_all_parts": True, "agent_notes": []}
    bot = Copilot(llm=llm(Script(api(dict(CLS_OK)), api(d))), kb=kb, config=RuntimeConfig(kb_mode="full"))
    r = bot.process(Ticket("t", "Is there a fee for converting EUR to USD when I deposit?"))
    assert r.draft.citations and r.route.queue == "agent_review" and "kb_gap" in r.classification.flags
    assert any("fee" in n for n in r.draft.agent_notes)
    ok = Copilot(llm=llm(Script(api(dict(CLS_OK)), api(d))), kb=kb, config=RuntimeConfig(kb_mode="full")).process(
        Ticket("t2", "Can I deposit in euros or must I use USD?"))
    assert ok.route.queue == "agent_quick_approve" and "kb_gap" not in ok.classification.flags


# ---------------------------------------------------------------------------- assist-only
def test_routine_ticket_makes_two_model_calls_and_waits_for_an_agent(kb):
    s = Script(api(CLS_OK), api(parts_ok()))
    r = Copilot(llm=llm(s), kb=kb, config=RuntimeConfig(kb_mode="full")).process(Ticket("t", "What is the minimum deposit amount?"))
    assert r.route.queue == "agent_quick_approve" and len(s.bodies) == 2
    assert [u.model_role for u in r.usage] == ["classify", "draft"]
