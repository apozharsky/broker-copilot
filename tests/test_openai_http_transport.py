"""The real urllib transport against a local fake of the OpenAI endpoint (no key, no internet).
Closes the gap that the callable-based contract tests leave: headers, path, timeouts, refused connections, non-JSON bodies."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from copilot.config import RuntimeConfig
from copilot.errors import InvalidModelOutput, ProviderRejected, ProviderTimeout, ProviderUnavailable
from copilot.openai_llm import OpenAILLM
from copilot.pipeline import Copilot
from copilot.schemas import Ticket

CLS = {"category": "deposit", "urgency": "normal", "language": "en", "sentiment": "neutral", "flags": [],
       "confidence": 0.9, "rationale": "ok"}
DRAFT = {"parts": [{"kind": "greeting", "text": "Hello", "chunk_ids": []},
                   {"kind": "fact", "text": "The minimum deposit starts from 8 USD, depending on the account type.",
                    "chunk_ids": ["how-to-deposit#what-is-the-minimum-deposit-amount"]},
                   {"kind": "closing", "text": "Bye", "chunk_ids": []}], "abstain": False, "abstain_reason": "", "answers_all_parts": True, "agent_notes": []}


def ok(obj):
    return ("json", 200, {"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(obj)}]}],
                          "usage": {"input_tokens": 100, "output_tokens": 20}})


class FakeOpenAI:
    def __init__(self):
        self.script, self.requests = [], []
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
                kind, a, b = outer.script.pop(0) if outer.script else ("json", 500, {})
                if kind == "sleep":
                    time.sleep(a)
                    kind, a, b = "json", 200, b
                raw = b if kind == "raw" else json.dumps(b).encode()
                try:
                    self.send_response(a)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError):
                    pass            # the client gave up (timeout test)

            def log_message(self, *a):
                return
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d/v1" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture()
def fake():
    f = FakeOpenAI()
    yield f
    try:
        f.close()
    except Exception:
        pass


def client(fake, **kw):
    cfg = RuntimeConfig(base_url=fake.url, timeout_s=kw.pop("timeout_s", 2.0), retries=kw.pop("retries", 2))
    return OpenAILLM(cfg=cfg, api_key="test-key", sleep=lambda s: None)


def test_request_goes_to_the_responses_path_with_a_bearer_key_and_store_false(fake):
    fake.script = [ok(CLS)]
    client(fake).classify(Ticket("t", "q"))
    r = fake.requests[0]
    assert r["path"] == "/v1/responses" and r["auth"] == "Bearer test-key"
    assert r["body"]["store"] is False and r["body"]["model"] == "gpt-5.6-luna"


def test_429_and_5xx_are_retried_over_the_wire(fake):
    fake.script = [("json", 429, {"error": {"message": "slow down"}}), ("json", 503, {}), ok(CLS)]
    cls, _ = client(fake).classify(Ticket("t", "q"))
    assert cls.category == "deposit" and len(fake.requests) == 3


def test_persistent_server_errors_end_as_unavailable(fake):
    fake.script = [("json", 500, {})] * 3
    with pytest.raises(ProviderUnavailable) as e:
        client(fake).classify(Ticket("t", "q"))
    assert e.value.attempts == 3 and len(fake.requests) == 3


def test_a_slow_server_times_out(fake):
    fake.script = [("sleep", 1.5, CLS)] * 3
    started = time.time()
    with pytest.raises(ProviderTimeout):
        client(fake, timeout_s=0.3).classify(Ticket("t", "q"))
    assert time.time() - started < 6


def test_a_refused_connection_is_unavailable_not_a_crash(fake):
    fake.close()
    with pytest.raises(ProviderUnavailable):
        client(fake).classify(Ticket("t", "q"))


def test_auth_errors_are_not_retried(fake):
    fake.script = [("json", 401, {"error": {"message": "bad key"}})]
    with pytest.raises(ProviderRejected):
        client(fake).classify(Ticket("t", "q"))
    assert len(fake.requests) == 1


def test_a_non_json_200_body_is_repaired_once_then_rejected(fake):
    fake.script = [("raw", 200, b"<html>gateway</html>"), ok(CLS)]
    assert client(fake).classify(Ticket("t", "q"))[0].category == "deposit"
    fake.script = [("raw", 200, b"<html>gateway</html>")] * 2
    with pytest.raises(InvalidModelOutput):
        client(fake).classify(Ticket("t", "q"))


def test_pipeline_over_the_wire_answers_and_degrades_to_manual(fake, kb):
    fake.script = [ok(CLS), ok(DRAFT)]
    bot = Copilot(llm=client(fake), kb=kb, config=RuntimeConfig(kb_mode="full", base_url=fake.url))
    r = bot.process(Ticket("t", "What is the minimum deposit amount?"))
    assert r.draft.citations and r.route.queue == "agent_quick_approve"
    fake.script = [("json", 500, {})] * 3
    r2 = bot.process(Ticket("t2", "What is the minimum deposit amount?"))
    assert r2.fallback["reason"] == "provider_unavailable" and r2.route.queue == "agent_manual"
