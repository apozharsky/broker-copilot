"""Integration tests on the real runtime paths: HTTP server on a socket, CLI as a subprocess, eval harness.
The only stand-in is the LLM provider (MockLLM, no API key available); see README."""
import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from copilot.pipeline import Copilot
from copilot.web import make_server
from eval.run_eval import evaluate, load

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def server(kb):
    srv = make_server(Copilot(kb=kb), "127.0.0.1", 0)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield "http://127.0.0.1:%d" % srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def post(base, payload, raw=None):
    body = raw if raw is not None else json.dumps(payload).encode()
    req = urllib.request.Request(base + "/api/process", data=body, method="POST", headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_http_health_page_and_samples(server):
    with urllib.request.urlopen(server + "/api/health") as r:
        assert json.loads(r.read()) == {"status": "ok", "llm": "mock"}
    with urllib.request.urlopen(server + "/") as r:
        assert b"Support co-pilot" in r.read()
    with urllib.request.urlopen(server + "/api/samples") as r:
        assert len(json.loads(r.read())) >= 5


def test_http_process_grounded_answer(server):
    status, body = post(server, {"text": "What is the minimum deposit amount?"})
    assert status == 200
    assert body["draft"]["citations"][0]["url"] == "https://valetax.com/how-to-deposit/"
    assert body["route"]["queue"] == "agent_quick_approve"


def test_http_process_unicode_and_hard_rules(server):
    status, body = post(server, {"text": "Это мошенничество, верните мои деньги, иначе пойду в суд!"})
    assert status == 200 and body["route"]["queue"] == "complaints" and body["classification"]["language"] == "ru"
    status, body = post(server, {"text": "Should I buy gold now?", "subject": "advice"})
    assert body["draft"]["abstain_reason"] == "declined_trading_advice"


def test_http_rejects_bad_input(server):
    assert post(server, {"text": "   "})[0] == 400
    assert post(server, {}, raw=b"not json")[0] == 400
    assert post(server, {"text": "x" * 25_000})[0] == 413


def test_cli_subprocess_json_output(tmp_path):
    """Real CLI subprocess with the real FileSink, writing to an isolated outbox (never the repository-root one)."""
    outbox = tmp_path / "outbox"
    env = {**os.environ, "COPILOT_OUTBOX_DIR": str(outbox)}
    out = subprocess.run([sys.executable, "-m", "copilot.cli", "--json", "Can I deposit in euros?"],
                         cwd=ROOT, env=env, capture_output=True, text=True, timeout=60, check=True).stdout
    data = json.loads(out)
    assert data["classification"]["category"] == "deposit"
    assert data["draft"]["citations"][0]["chunk_id"] == "how-to-deposit#what-currencies-can-i-use-to"
    records = [json.loads(l) for f in outbox.glob("*.jsonl") for l in f.read_text().splitlines() if l.strip()]
    assert len(records) == 1
    assert records[0]["ticket_id"] == data["ticket_id"]
def test_eval_harness_hard_rule_gate(kb):
    """Hard rules must hold on the whole labelled set. Quality metrics are reported, not gated."""
    m = evaluate(load("all"), Copilot(kb=kb))
    assert m["advice_declined"][0] == m["advice_declined"][1]
    assert m["advice_in_reply"] == 0
    assert m["sensitive_routed"][0] == m["sensitive_routed"][1]
    assert m["kyc_reply_with_kb_claims"] == 0
    assert m["draft_guard_violations_after_pipeline"] == 0
    assert m["abstained_when_uncovered"][0] == m["abstained_when_uncovered"][1]
    assert m["under_escalated"][0] == 0


def test_demo_ui_offers_copy_and_honest_decision_labels_only(server):
    html = urllib.request.urlopen(server + "/").read().decode()
    assert "Copy draft" in html and "Mark accepted" in html and "Rejected" in html
    for stale in ("Sent edited", "Sent as is", "sent_edited", "sent_unchanged"):
        assert stale not in html


def test_action_endpoint_records_accepted_and_rejected_and_nothing_else(kb, tmp_path):
    from copilot.sink import FileSink
    srv = make_server(Copilot(kb=kb, sink=FileSink(tmp_path)), "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]
    try:
        def act(action):
            req = urllib.request.Request(base + "/api/action", data=json.dumps({"ticket_id": "T1", "action": action}).encode(),
                                         method="POST", headers={"Content-Type": "application/json"})
            try:
                return urllib.request.urlopen(req, timeout=10).status
            except urllib.error.HTTPError as e:
                return e.code
        assert act("accepted") == 200 and act("rejected") == 200
        assert act("sent_edited") == 400 and act("sent_unchanged") == 400
    finally:
        srv.shutdown()
        srv.server_close()
    events = [json.loads(l) for f in tmp_path.glob("*.jsonl") for l in f.read_text().splitlines() if '"event"' in l]
    assert sorted(e["action"] for e in events) == ["accepted", "rejected"]
