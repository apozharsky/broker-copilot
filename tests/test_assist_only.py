"""Phase 1 is assist-only: nothing in the runtime can send a reply, so no queue, record field or CLI line may claim it."""
import dataclasses
from copilot import schemas
from copilot.cli import render
from copilot.config import RuntimeConfig
from copilot.llm import MockLLM
from copilot.pipeline import Copilot
from copilot.schemas import Ticket
from copilot.sink import FileSink

QUESTIONS = ["What is the minimum deposit amount?", "Should I buy gold now? What leverage should I use?", "What is the fee for withdrawing by crypto?"]
HUMAN_QUEUES = {"agent_quick_approve", "agent_review", "agent_manual", "compliance", "complaints", "security"}


def test_no_auto_send_switch_exists(monkeypatch):
    monkeypatch.setenv("COPILOT_MODE", "auto_safe")
    cfg = RuntimeConfig.from_env("mock")
    assert not any(f.name in ("mode", "auto_qa_sample", "auto_min_confidence") for f in dataclasses.fields(cfg))
    assert not hasattr(schemas, "QUEUE_AUTO") and not hasattr(Copilot, "_auto_gate")
    assert not hasattr(MockLLM(), "verify")


def test_every_reply_goes_to_a_human_queue_and_is_never_marked_sent(kb, tmp_path):
    bot = Copilot(llm=MockLLM(), kb=kb, config=RuntimeConfig(kb_mode="retrieve"), sink=FileSink(tmp_path))
    for q in QUESTIONS:
        r = bot.process(Ticket("t-" + str(abs(hash(q))), q))
        assert r.route.queue in HUMAN_QUEUES
        assert "a support agent reads and sends every reply" in render(r) and "AUTO-SENT" not in render(r)
    for queue in HUMAN_QUEUES:
        assert all("auto_sent" not in rec for rec in bot.sink.read_queue(queue))
    assert not (tmp_path / "auto_sent").exists() and not list(tmp_path.glob("*auto*"))
