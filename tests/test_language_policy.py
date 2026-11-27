"""Phase 1 language policy: detection is open-set, drafting is limited to SUPPORTED_LANGUAGES (en, ru, es, ar).
Any other detected language stops before retrieval and drafting and goes to agent_manual or its specialist queue."""
import json
from pathlib import Path
import pytest
from copilot.config import RuntimeConfig
from copilot.llm import MockLLM
from copilot.openai_llm import OpenAILLM
from copilot.pipeline import Copilot
from copilot.schemas import SUPPORTED_LANGUAGES, Ticket
from copilot.sink import FileSink
from tests.test_openai_provider import CLS_OK, Script, api, parts_ok

SPECIALIST = {"security", "compliance", "complaints"}


class LangLLM(MockLLM):
    """Mock drafter, but the classifier reports whatever language the test says (the mock itself only knows four)."""
    def __init__(self, language: str, flags=()):
        self.language, self.extra_flags, self.draft_calls = language, list(flags), 0

    def classify(self, ticket):
        cls, usage = super().classify(ticket)
        cls.language = self.language
        cls.flags = sorted(set(cls.flags) | set(self.extra_flags))
        return cls, usage

    def draft(self, *a, **kw):
        self.draft_calls += 1
        return super().draft(*a, **kw)


def run(kb, language, text="What is the minimum deposit amount?", flags=(), sink=None):
    llm = LangLLM(language, flags)
    r = Copilot(llm=llm, kb=kb, sink=sink).process(Ticket("t", text))
    return r, llm


def test_allowlist_is_the_four_phase_1_languages():
    assert SUPPORTED_LANGUAGES == {"en", "ru", "es", "ar"}


@pytest.mark.parametrize("lang", ["en", "ru", "es", "ar"])
def test_supported_languages_still_reach_drafting_and_citations(kb, lang):
    r, llm = run(kb, lang)
    assert llm.draft_calls == 1 and r.draft.citations and r.route.queue == "agent_quick_approve" and not r.route.review_required
    assert r.classification.language == lang


@pytest.mark.parametrize("lang", ["fr", "zh", "th", "pt", "ku"])
def test_unsupported_routine_language_gets_a_holding_result_for_a_person(kb, lang, tmp_path):
    r, llm = run(kb, lang, sink=FileSink(tmp_path))
    assert llm.draft_calls == 0 and [u.model_role for u in r.usage] == ["classify"]
    assert r.classification.language == lang and r.classification.category == "deposit" and r.classification.confidence > 0
    assert not r.draft.citations and r.draft.abstained and r.draft.abstain_reason == "unsupported_language"
    assert r.route.queue == "agent_manual" and r.route.review_required and r.retrieval["skipped"]
    note = "Language '%s' is not supported for Phase 1 drafting; route to a language-capable support agent." % lang
    assert note in r.draft.agent_notes and note in r.guard_events
    assert r.draft.text == ""                                    # nothing copyable: the note is for the agent only
    rec = json.loads((tmp_path / "agent_manual.jsonl").read_text().splitlines()[0])
    assert rec["classification"]["language"] == lang and rec["queue"] == "agent_manual" and rec["draft"]["citations"] == []
    assert [u["role"] for u in rec["usage"]] == ["classify"]


@pytest.mark.parametrize("lang,flag,queue", [("fr", "complaint", "complaints"), ("zh", "kyc_aml", "compliance"),
                                             ("th", "fraud_security", "security"), ("fr", "prompt_injection", "agent_manual")])
def test_unsupported_language_keeps_specialist_precedence(kb, lang, flag, queue):
    r, llm = run(kb, lang, "ticket text", flags=[flag])
    assert llm.draft_calls == 0 and not r.draft.citations and r.draft.text == ""
    assert r.draft.agent_notes and r.route.queue == queue and r.route.review_required and flag in r.classification.flags
    assert r.classification.language == lang


def test_rule_flags_are_unioned_before_the_language_stop(kb):
    r, llm = run(kb, "th", "Someone made a withdrawal I did not make, my account was hacked")
    assert r.route.queue == "security" and llm.draft_calls == 0


@pytest.mark.parametrize("lang", ["mixed", "unknown", "", "xx-YY-zz-1", "EN1", "english", "e"])
def test_invalid_or_open_set_values_fail_safely(kb, lang):
    r, llm = run(kb, lang)
    assert llm.draft_calls == 0 and not r.draft.citations
    assert r.route.queue == "agent_manual" and r.route.review_required


def test_no_unsupported_language_ever_reaches_quick_approve_or_review(kb):
    for lang in ("fr", "zh", "th", "mixed", "", "pt", "ku", "vi", "id", "ms", "sw"):
        for text in ("What is the minimum deposit amount?", "How do I deposit?", "Should I buy gold now? And how do I deposit?"):
            r, _ = run(kb, lang, text)
            assert r.route.queue not in ("agent_quick_approve", "agent_review"), (lang, text)


@pytest.mark.parametrize("lang,text,flags", [("fr", "Quel est le montant minimum du depot ?", ()),
                                             ("fr", "Je veux deposer un recours, c'est une plainte", ("complaint",)),
                                             ("zh", "Please verify my identity documents", ("kyc_aml",)),
                                             ("th", "Someone hacked my account", ("fraud_security",))])
def test_unsupported_language_http_result_has_no_customer_draft(kb, tmp_path, lang, text, flags):
    import threading, urllib.request
    from copilot.web import make_server
    llm = LangLLM(lang, flags)
    srv = make_server(Copilot(llm=llm, kb=kb, sink=FileSink(tmp_path)), "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        req = urllib.request.Request("http://127.0.0.1:%d/api/process" % srv.server_address[1], method="POST",
                                     data=json.dumps({"text": text}).encode(), headers={"Content-Type": "application/json"})
        body = json.loads(urllib.request.urlopen(req, timeout=10).read())
    finally:
        srv.shutdown(); srv.server_close()
    assert llm.draft_calls == 0 and [u["model_role"] for u in body["usage"]] == ["classify"]
    assert body["draft"]["text"] == "" and body["draft"]["citations"] == [] and body["draft"]["abstain_reason"] == "unsupported_language"
    assert body["draft"]["agent_notes"] and body["guard_events"] and body["classification"]["language"] == lang
    assert body["route"]["queue"] in ("agent_manual", "security", "compliance", "complaints") and body["route"]["review_required"]
def test_demo_ui_hides_copy_and_accept_for_unsupported_language():
    html = (Path(__file__).resolve().parent.parent / "web" / "index.html").read_text(encoding="utf-8")
    gate = html.index("d.abstain_reason === 'unsupported_language'")
    assert "No customer-facing draft" in html[gate:]
    assert html.index("Copy draft") > html.index("} else {", gate) and html.index("Mark accepted") > html.index("} else {", gate)
def test_cli_marks_unsupported_language_as_having_no_draft(kb):
    from copilot.cli import render
    r, _ = run(kb, "fr")
    out = render(r)
    assert out.split("--- draft reply ---")[1].strip().startswith("(no customer-facing draft")
def test_agent_note_does_not_echo_a_malformed_code(kb):
    r, _ = run(kb, "<b>x</b>")
    assert "unrecognised" in r.draft.agent_notes[0] and "<b>" not in r.draft.text and r.draft.text == ""


# ---- real provider contract: open-set classification and the call count
def provider_bot(kb, *responses):
    s = Script(*responses)
    return Copilot(llm=OpenAILLM(cfg=RuntimeConfig(retries=0), transport=s, sleep=lambda x: None), kb=kb,
                   config=RuntimeConfig(kb_mode="full")), s


def test_supported_real_provider_ticket_makes_classify_and_draft_calls(kb):
    bot, s = provider_bot(kb, api(CLS_OK), api(parts_ok()))
    r = bot.process(Ticket("t", "What is the minimum deposit amount?"))
    assert len(s.bodies) == 2 and [u.model_role for u in r.usage] == ["classify", "draft"] and r.route.queue == "agent_quick_approve"


@pytest.mark.parametrize("lang", ["fr", "zh", "th", "mixed", "pt-BR"])
def test_unsupported_real_provider_ticket_makes_the_classify_call_only(kb, lang):
    bot, s = provider_bot(kb, api(dict(CLS_OK, language=lang)))
    r = bot.process(Ticket("t", "What is the minimum deposit amount?"))
    assert len(s.bodies) == 1 and s.responses == [] and [u.model_role for u in r.usage] == ["classify"]
    assert r.classification.language == lang.lower() and r.route.queue == "agent_manual" and not r.draft.citations


def test_classification_schema_stays_open_set(kb):
    from copilot.openai_llm import CLASSIFY_SCHEMA
    assert CLASSIFY_SCHEMA["properties"]["language"] == {"type": "string"}


@pytest.mark.parametrize("lang,flag,queue", [("fr", "complaint", "complaints"), ("zh", "kyc_aml", "compliance"), ("th", "fraud_security", "security")])
def test_unsupported_sensitive_real_provider_tickets_go_to_the_specialist_queue(kb, lang, flag, queue):
    bot, s = provider_bot(kb, api(dict(CLS_OK, language=lang, flags=[flag])))
    r = bot.process(Ticket("t", "ticket text"))
    assert len(s.bodies) == 1 and r.route.queue == queue and r.route.review_required


def test_empty_language_from_the_provider_is_rejected_at_the_boundary_and_falls_back(kb):
    bot, s = provider_bot(kb, api(dict(CLS_OK, language="  ")), api(dict(CLS_OK, language="")))
    r = bot.process(Ticket("t", "What is the minimum deposit amount?"))
    assert r.fallback and r.route.queue == "agent_manual" and len(s.bodies) == 2        # classify + one repair, never a draft call
