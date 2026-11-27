import json
import subprocess
import sys
import threading
from pathlib import Path

from copilot.llm import MockLLM
from copilot.pipeline import Copilot
from copilot.schemas import Ticket
from copilot.sink import FileSink


def rec(i, queue="agent_manual", key=None):
    return {"record": "result", "ticket_id": "T%d" % i, "message_key": key or "T%d#m1" % i, "queue": queue, "n": i}


def test_write_appends_one_json_line_per_record(tmp_path):
    s = FileSink(tmp_path)
    assert s.write(rec(1)) and s.write(rec(2, "compliance"))
    assert [r["ticket_id"] for r in s.read_queue("agent_manual")] == ["T1"]
    assert [r["ticket_id"] for r in s.read_queue("compliance")] == ["T2"]


def test_same_message_is_written_once(tmp_path):
    s = FileSink(tmp_path)
    assert s.write(rec(1)) is True
    assert s.write(rec(1)) is False
    assert s.write(rec(1, queue="compliance")) is False     # same key, even if routed elsewhere this time
    assert len(s.read_queue("agent_manual")) == 1 and s.read_queue("compliance") == []
    assert s.write(rec(1, key="T1#m2")) is True               # a new customer message is a new record


def test_concurrent_threads_never_interleave_or_duplicate(tmp_path):
    s = FileSink(tmp_path)
    errors = []

    def work(start):
        try:
            for i in range(start, start + 25):
                s.write(rec(i))
                s.write(rec(i))
        except Exception as e:   # pragma: no cover
            errors.append(e)
    ts = [threading.Thread(target=work, args=(k * 25,)) for k in range(8)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    rows = s.read_queue("agent_manual")
    assert not errors and len(rows) == 200 and len({r["ticket_id"] for r in rows}) == 200


def test_concurrent_processes_share_one_consistent_file(tmp_path):
    code = ("import sys; from copilot.sink import FileSink; s=FileSink(sys.argv[1]);"
            "[s.write({'record':'result','ticket_id':'P%s-%d'%(sys.argv[2],i),'message_key':'P%s-%d#m1'%(sys.argv[2],i),'queue':'agent_manual'}) for i in range(40)]")
    root = Path(__file__).resolve().parent.parent
    procs = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path), str(k)], cwd=root) for k in range(4)]
    assert all(p.wait(timeout=60) == 0 for p in procs)
    lines = (tmp_path / "agent_manual.jsonl").read_text().splitlines()
    assert len(lines) == 160 and all(json.loads(l)["queue"] == "agent_manual" for l in lines)


def test_pipeline_writes_a_redacted_versioned_record(kb, tmp_path):
    bot = Copilot(llm=MockLLM(), kb=kb, sink=FileSink(tmp_path))
    bot.process(Ticket("T-5", "Can I deposit in euros? My reference is 4111 1111 1111 1111"))
    row = FileSink(tmp_path).read_queue("agent_quick_approve")[0]
    raw = (tmp_path / "agent_quick_approve.jsonl").read_text()
    assert "4111" not in raw and "[CARD_1]" in raw
    assert row["message_key"].startswith("T-5#m1:") and row["versions"]["kb"].startswith("sha256:")
    assert row["redaction"] == {"count": 1, "classes": ["CARD"]} and row["usage"][0]["role"] == "classify"


def test_agent_actions_are_appended_as_events(tmp_path):
    s = FileSink(tmp_path)
    s.write_event({"ticket_id": "T1", "action": "accepted", "reason": "tone"})
    ev = json.loads((tmp_path / "events.jsonl").read_text().splitlines()[0])
    assert ev["record"] == "event" and ev["action"] == "accepted" and "created_at" in ev
