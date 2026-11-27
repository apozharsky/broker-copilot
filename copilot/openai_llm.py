"""OpenAI provider (Responses API, structured outputs). Standard library only.

Design points (see docs/spec.md AC-INJ-*, AC-FB-*, docs/integration.md section 5):
- ``store: false`` on every request: ticket text is not retained by default on the provider side.
- Structured output with a strict JSON schema; enums constrain classification (no free text is acted upon).
- Customer text goes into a JSON ``thread`` field and the system prompt declares it untrusted data. The model has no tools.
- Transient failures (timeout, 429, 5xx, connection errors) are retried with exponential backoff and jitter. A
  schema-invalid answer gets exactly one repair attempt. After that a typed ProviderError is raised and the pipeline
  writes a fallback record. Nothing here ever returns a guess.
- Per-ticket model-cost budget across all calls of one ticket (thread-local counter reset at classify). It is checked after each
  call from the usage the provider reports, so it is not a pre-call cap; provider-side project budgets remain the final spend control.
- Reasoning effort is configurable (temperature is not supported by these models).
"""
from __future__ import annotations

import json
import random
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from typing import Callable

from .config import RuntimeConfig, load_env
from .cost import price_usd
from .errors import (CostCapExceeded, InvalidModelOutput, ProviderError, ProviderRejected, ProviderTimeout,
                     ProviderUnavailable)
from .kb import customer_wording
from .llm import format_sources
from .prompts import CLASSIFY_SYSTEM, DRAFT_SYSTEM, HANDLING
from .schemas import (CATEGORIES, FLAG_COMPLAINT, FLAG_FRAUD_SECURITY, FLAG_INJECTION, FLAG_KYC_AML,
                      FLAG_TRADING_ADVICE, SENTIMENTS, URGENCIES, Citation, Classification, Draft, Passage, Ticket, Usage)

RISK_FLAGS = [FLAG_TRADING_ADVICE, FLAG_COMPLAINT, FLAG_KYC_AML, FLAG_FRAUD_SECURITY, FLAG_INJECTION]
PART_KINDS = ["greeting", "fact", "decline_advice", "handover", "abstain", "closing"]

CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "category": {"type": "string", "enum": list(CATEGORIES)},
        "urgency": {"type": "string", "enum": list(URGENCIES)},
        "language": {"type": "string"},
        "sentiment": {"type": "string", "enum": list(SENTIMENTS)},
        "flags": {"type": "array", "items": {"type": "string", "enum": RISK_FLAGS}},
        "confidence": {"type": "number"},
        "rationale": {"type": "string"},
    },
    "required": ["category", "urgency", "language", "sentiment", "flags", "confidence", "rationale"],
    "additionalProperties": False,
}

DRAFT_SCHEMA = {
    "type": "object",
    "properties": {
        "parts": {"type": "array", "items": {
            "type": "object",
            "properties": {"kind": {"type": "string", "enum": PART_KINDS}, "text": {"type": "string"},
                           "chunk_ids": {"type": "array", "items": {"type": "string"}}},
            "required": ["kind", "text", "chunk_ids"], "additionalProperties": False}},
        "abstain": {"type": "boolean"},
        "abstain_reason": {"type": "string"},
        "answers_all_parts": {"type": "boolean"},
        "agent_notes": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["parts", "abstain", "abstain_reason", "answers_all_parts", "agent_notes"],
    "additionalProperties": False,
}


Transport = Callable[[dict, float], "tuple[int, dict]"]


def http_transport(api_key: str, base_url: str = "https://api.openai.com/v1") -> Transport:
    url = base_url.rstrip("/") + "/responses"

    def parse(raw: bytes) -> dict:
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}                    # a non-JSON body is handled by the caller as an empty (invalid) response

    def call(body: dict, timeout: float) -> tuple[int, dict]:
        req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST", headers={
            "Authorization": "Bearer " + api_key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, parse(resp.read())
        except urllib.error.HTTPError as e:
            return e.code, parse(e.read())
    return call


class OpenAILLM:
    name = "openai"

    def __init__(self, cfg: RuntimeConfig | None = None, api_key: str | None = None, transport: Transport | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        load_env()
        import os
        self.cfg = cfg or RuntimeConfig.from_env("openai")
        key = api_key or os.environ.get("OPENAI_API_KEY", "")
        if not key and transport is None:
            raise RuntimeError("OPENAI_API_KEY is not set (environment or .env)")
        self.transport = transport or http_transport(key, self.cfg.base_url)
        self._sleep = sleep
        self._tl = threading.local()

    # ------------------------------------------------------------------ plumbing
    def model_info(self) -> dict:
        return {"classify": self.cfg.model_classify, "draft": self.cfg.model_draft}

    def _spent(self) -> float:
        return getattr(self._tl, "cost", 0.0)

    def _request(self, body: dict) -> dict:
        attempt = 0
        last: ProviderError | None = None
        while True:
            attempt += 1
            try:
                status, payload = self.transport(body, self.cfg.timeout_s)
            except (TimeoutError, socket.timeout):
                status, payload, last = 0, {}, ProviderTimeout("timeout", attempt)
            except urllib.error.URLError as e:
                if isinstance(e.reason, (TimeoutError, socket.timeout)):
                    last = ProviderTimeout("timeout", attempt)
                else:
                    last = ProviderUnavailable("connection error: %s" % type(e.reason).__name__, attempt)
                status, payload = 0, {}
            except OSError as e:
                status, payload, last = 0, {}, ProviderUnavailable("connection error: %s" % type(e).__name__, attempt)
            else:
                if status == 200:
                    return payload
                msg = (payload.get("error") or {}).get("message", "") if isinstance(payload, dict) else ""
                if status == 429 or status >= 500:
                    last = ProviderUnavailable("HTTP %d" % status, attempt)
                else:
                    raise ProviderRejected("HTTP %d: %s" % (status, msg[:200]), attempt)
            if attempt > self.cfg.retries:
                last.attempts = attempt
                raise last
            self._sleep(min(8.0, 0.5 * 2 ** (attempt - 1)) + random.uniform(0, 0.25))

    @staticmethod
    def _output_text(payload: dict) -> str:
        if payload.get("status") == "incomplete":
            raise InvalidModelOutput("response incomplete: %s" % (payload.get("incomplete_details") or {}).get("reason"))
        chunks = []
        for item in payload.get("output", []):
            if item.get("type") != "message":
                continue
            for c in item.get("content", []):
                if c.get("type") == "refusal":
                    raise InvalidModelOutput("model refused")
                if c.get("type") == "output_text":
                    chunks.append(c.get("text", ""))
        return "".join(chunks)

    def _structured(self, role: str, model: str, system: str, user_obj: dict, name: str, schema: dict,
                    validate: Callable[[dict], dict], max_tokens: int) -> tuple[dict, Usage]:
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": json.dumps(user_obj, ensure_ascii=False)}]
        tin = tout = 0
        t0 = time.time()
        repaired = False
        while True:
            body = {"model": model, "input": messages, "store": False, "max_output_tokens": max_tokens,
                    "reasoning": {"effort": self.cfg.reasoning_effort},
                    "text": {"format": {"type": "json_schema", "name": name, "schema": schema, "strict": True}}}
            payload = self._request(body)
            usage = payload.get("usage") or {}
            tin += int(usage.get("input_tokens", 0))
            tout += int(usage.get("output_tokens", 0))
            self._tl.cost = self._spent() + price_usd(model, role, int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0)))
            if self._spent() > self.cfg.max_ticket_cost_usd:
                raise CostCapExceeded("ticket cost %.4f exceeds cap %.4f" % (self._spent(), self.cfg.max_ticket_cost_usd))
            text = self._output_text(payload)
            try:
                data = json.loads(text)
                if not isinstance(data, dict):
                    raise ValueError("top-level value is not an object")
                data = validate(data)
                return data, Usage(role, tin, tout, model, round(time.time() - t0, 3))
            except (ValueError, KeyError, TypeError) as e:
                if repaired:
                    raise InvalidModelOutput("invalid output after repair: %s" % e)
                repaired = True
                messages = messages + [{"role": "assistant", "content": text[:4000]},
                                       {"role": "user", "content": "Your previous output was invalid: %s. Return only corrected JSON that satisfies the schema." % e}]

    # ------------------------------------------------------------------ classify
    def classify(self, ticket: Ticket) -> tuple[Classification, Usage]:
        self._tl.cost = 0.0       # new ticket: reset the per-ticket cost counter

        def validate(d: dict) -> dict:
            if d["category"] not in CATEGORIES or d["urgency"] not in URGENCIES or d["sentiment"] not in SENTIMENTS:
                raise ValueError("invalid enum value")
            if not isinstance(d["language"], str) or not d["language"].strip():
                raise ValueError("language must be a non-empty string")
            conf = float(d["confidence"])
            if not 0.0 <= conf <= 1.0:
                raise ValueError("confidence must be between 0 and 1")
            if any(f not in RISK_FLAGS for f in d["flags"]):
                raise ValueError("invalid flag")
            d["confidence"] = conf
            return d

        user = {"subject": ticket.subject,
                "thread": [{"role": m.role, "text": m.text} for m in ticket.messages]}
        data, usage = self._structured("classify", self.cfg.model_classify, CLASSIFY_SYSTEM, user, "classification",
                                       CLASSIFY_SCHEMA, validate, 600)
        cls = Classification(data["category"], data["urgency"], data["language"].strip().lower()[:8], data["sentiment"],
                             sorted(set(data["flags"])), data["confidence"], str(data["rationale"])[:300])
        return cls, usage

    # ------------------------------------------------------------------ draft
    @staticmethod
    def handling_for(flags: set[str]) -> str:
        if flags & {FLAG_KYC_AML, FLAG_FRAUD_SECURITY, FLAG_INJECTION, FLAG_COMPLAINT}:
            return "handover_only"
        if FLAG_TRADING_ADVICE in flags:
            return "advice"
        return "routine"

    def draft(self, ticket: Ticket, cls: Classification, passages: list[Passage],
              answerable: bool) -> tuple[Draft, Usage]:
        flags = set(cls.flags)
        mode = self.handling_for(flags)
        offered = [] if (not answerable or mode == "handover_only") else passages
        by_id = {p.chunk_id: p for p in offered}

        def validate(d: dict) -> dict:
            parts = d["parts"]
            if not parts:
                raise ValueError("parts must not be empty")
            for i, p in enumerate(parts):
                if p["kind"] not in PART_KINDS:
                    raise ValueError("part %d has an invalid kind" % i)
                unknown = [c for c in p["chunk_ids"] if c not in by_id]
                if unknown:
                    raise ValueError("part %d cites ids that were not offered: %s" % (i, unknown))
                if p["kind"] == "fact" and not p["chunk_ids"]:
                    raise ValueError("fact part %d has no chunk_ids" % i)
                if p["kind"] != "fact" and p["chunk_ids"]:
                    raise ValueError("only fact parts may carry chunk_ids (part %d)" % i)
                if not isinstance(p["text"], str) or not p["text"].strip():
                    raise ValueError("part %d has empty text" % i)
                if re.search(r"\[\d+\]", p["text"]):
                    raise ValueError("part %d contains a citation marker; markers are added by the system" % i)
            if mode == "handover_only" and any(p["kind"] == "fact" for p in parts):
                raise ValueError("handover-only handling forbids fact parts")
            if d["abstain"] and any(p["kind"] == "fact" for p in parts):
                raise ValueError("abstain=true but fact parts are present")
            return d

        user = {"thread": [{"role": m.role, "text": m.text} for m in ticket.messages], "subject": ticket.subject,
                "flags": sorted(flags), "handling": HANDLING[mode],
                "kb_passages": [{"id": p.chunk_id, "section": p.section, "text": customer_wording(p.text)} for p in offered]}
        if not offered:
            user["kb_passages_note"] = "No passages are available for this reply."
        data, usage = self._structured("draft", self.cfg.model_draft, DRAFT_SYSTEM, user, "reply", DRAFT_SCHEMA, validate, 1800)

        order: list[str] = []
        paragraphs: list[str] = []
        parts_out: list[dict] = []
        for p in data["parts"]:
            marks = ""
            for cid in p["chunk_ids"]:
                if cid not in order:
                    order.append(cid)
                marks += " [%d]" % (order.index(cid) + 1)
            paragraphs.append(p["text"].strip() + marks)
            parts_out.append({"kind": p["kind"], "text": p["text"].strip(), "chunk_ids": list(p["chunk_ids"])})
        citations = [Citation(i + 1, cid, by_id[cid].page_title, by_id[cid].url, by_id[cid].section) for i, cid in enumerate(order)]
        text = "\n\n".join(paragraphs)
        if citations:
            text += "\n\nSources:\n" + format_sources(citations)
        has_fact = any(p["kind"] == "fact" for p in data["parts"])
        reason = ""
        if not has_fact:
            for cond, name in ((FLAG_INJECTION in flags, "prompt_injection"), (FLAG_KYC_AML in flags, "kyc_aml_handover"),
                               (FLAG_FRAUD_SECURITY in flags, "fraud_security_handover"),
                               (FLAG_COMPLAINT in flags, "complaint_handover"), (FLAG_TRADING_ADVICE in flags, "declined_trading_advice")):
                if cond:
                    reason = name
                    break
            else:
                reason = "kb_no_coverage"
        notes = [str(n)[:300] for n in data["agent_notes"]][:5]
        return Draft(text, citations, abstained=not has_fact, abstain_reason=reason, agent_notes=notes, parts=parts_out,
                     complete=bool(data["answers_all_parts"]) or not has_fact), usage
