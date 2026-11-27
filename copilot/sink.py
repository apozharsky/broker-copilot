"""Where a processed ticket goes: the integration point for the human queues (docs/integration.md section 3).

FileSink appends one JSON object per line to ``<dir>/<queue>.jsonl``. Writes take an exclusive file lock, append a whole
line, flush and fsync, so concurrent writers (threads or processes) never interleave and a crash leaves complete lines.
An index file records the idempotency key (``message_key``) of every written record: writing the same message again is a no-op.
Only redacted text ever reaches this layer.
"""
from __future__ import annotations

import fcntl
import json
import os
import time
from pathlib import Path
from typing import Protocol

from .schemas import Result


class TicketSink(Protocol):
    def write(self, record: dict) -> bool: ...


def build_record(result: Result, redacted_text: str = "") -> dict:
    d = result.draft
    return {
        "record": "result",
        "ticket_id": result.ticket_id,
        "message_key": result.message_key,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "queue": result.route.queue,
        "review_required": result.route.review_required,
        "priority": result.route.priority,
        "reasons": result.route.reasons,
        "classification": {"category": result.classification.category, "urgency": result.classification.urgency,
                           "language": result.classification.language, "sentiment": result.classification.sentiment,
                           "flags": result.classification.flags, "confidence": result.classification.confidence},
        "customer_message_redacted": redacted_text,
        "draft": {"text": d.text, "citations": [{"n": c.n, "chunk_id": c.chunk_id, "url": c.url} for c in d.citations],
                  "abstained": d.abstained, "abstain_reason": d.abstain_reason, "agent_notes": d.agent_notes},
        "redaction": result.redaction,
        "guard_events": result.guard_events,
        "fallback": result.fallback,
        "versions": result.versions,
        "usage": [{"role": u.model_role, "model": u.model, "input_tokens": u.input_tokens,
                   "output_tokens": u.output_tokens, "latency_s": u.latency_s} for u in result.usage],
    }


class FileSink:
    def __init__(self, directory: str | Path = "outbox"):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._lock_path = self.dir / ".lock"
        self._index = self.dir / ".keys"

    def _locked(self):
        fh = open(self._lock_path, "a+")
        fcntl.flock(fh, fcntl.LOCK_EX)
        return fh

    def seen(self, key: str) -> bool:
        if not key or not self._index.exists():
            return False
        return any(line.split("\t", 1)[0] == key for line in self._index.read_text(encoding="utf-8").splitlines())

    def _append(self, path: Path, obj: dict) -> None:
        line = json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())

    def write(self, record: dict) -> bool:
        """Append the record. Returns False (and writes nothing) if the same message was already written."""
        lock = self._locked()
        try:
            key = record.get("message_key", "")
            if self.seen(key):
                return False
            self._append(self.dir / ("%s.jsonl" % record["queue"]), record)
            if key:
                with open(self._index, "a", encoding="utf-8") as fh:
                    fh.write("%s\t%s\n" % (key, record["queue"]))
                    fh.flush()
                    os.fsync(fh.fileno())
            return True
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()

    def write_event(self, event: dict) -> None:
        """Agent actions (accepted / rejected in the demo UI) are separate append-only lines."""
        event = dict(event, record="event", created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
        lock = self._locked()
        try:
            self._append(self.dir / "events.jsonl", event)
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()

    def read_queue(self, queue: str) -> list[dict]:
        path = self.dir / ("%s.jsonl" % queue)
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
