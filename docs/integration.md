# Integration contract

## 1. Components and interfaces

```
TicketSource (CLI / web / JSONL file)
      │  Ticket(ticket_id, customer_id?, messages[])
      ▼
  pii.redact ─> classify (LLM role "classify") ─> guards (union flags) ─> kb context ─> draft (role "draft")
      ─> output checks ─> route ─> TicketSink.write(record)   (a support agent reads and sends every reply)
```

| Interface | Phase 1 implementation | Phase 2 |
|---|---|---|
| `TicketSource` | CLI argument, web form, JSONL file of tickets | helpdesk webhook |
| `TicketSink` | `FileSink`: append-only JSONL per queue under `outbox/` | helpdesk API (tags, queue, internal note, draft in the reply box) |
| `LLM` | `MockLLM`, `OpenAILLM` | + fallback provider via a gateway if needed (ADR-10) |

## 2. Ticket input

```json
{"ticket_id": "T-1001", "customer_id": "C-17",
 "messages": [{"role": "customer", "text": "...", "ts": "2026-11-26T10:00:00Z"},
              {"role": "agent",    "text": "...", "ts": "2026-11-26T10:05:00Z"},
              {"role": "customer", "text": "...", "ts": "2026-11-26T11:00:00Z"}]}
```

A plain `text` is accepted as a thread of one customer message. Limits (config, defaults):

| Limit | Default | On exceed |
|---|---|---|
| Last customer message | 4,000 chars | truncate, flag `context_truncated`, route to `agent_manual` |
| History window | last 6 messages, 4,000 chars total | drop oldest, flag `context_truncated` |
| Whole request | 8,000 chars | reject to `agent_manual` without a model call |
| Classification output | at most 600 model output tokens per call | `max_output_tokens` on the provider call |
| Draft output | at most 1,800 model output tokens per call | `max_output_tokens` on the provider call |
| Per-ticket model-cost budget | $0.05 by default (`COPILOT_MAX_TICKET_COST_USD`) | fallback to `agent_manual` (see section 4) |

There is no total-token budget and no tokenizer. The cost budget is checked after each provider call, from the usage the provider reports, so the call that crosses it has already happened and been billed. When the cumulative reported cost of a ticket exceeds the budget the result is rejected and the ticket falls back to manual handling. It is a per-ticket guard, not a spend guarantee: provider-side project budgets and alerts remain the final spend control (`docs/phase2.md`).
## 3. Outbox record (one JSON object per line)

File per queue: `outbox/<queue>.jsonl`. Events (draft, agent action) are separate lines with the same `ticket_id`.

```json
{
  "record": "result", "ticket_id": "T-1001", "message_key": "T-1001#m3:9f2c41ab",
  "created_at": "2026-11-26T11:00:03Z",
  "queue": "compliance", "review_required": true, "priority": "high", "reasons": ["KYC/AML matter"],
  "classification": {"category": "verification", "urgency": "normal", "language": "en", "sentiment": "negative",
                      "flags": ["kyc_aml"], "confidence": 0.9},
  "draft": {"text": "...", "citations": [{"n": 1, "chunk_id": "...", "url": "..."}], "abstained": true,
            "abstain_reason": "kyc_aml_handover", "agent_notes": ["..."]},
  "redaction": {"count": 2, "classes": ["EMAIL", "CARD"]},
  "guard_events": [], "fallback": null,
  "versions": {"kb": "sha256:...", "prompts": "sha256:...", "models": {"classify": "gpt-5.6-luna", "draft": "gpt-5.6-terra"}},
  "usage": [{"role": "classify", "input_tokens": 420, "output_tokens": 70}]
}
```

Rules: redacted text only. `message_key` = `ticket_id`, the position of the last customer message, and a short hash of its redacted text; a second write with the same key is skipped
(idempotency), while different text under the same ticket id is a new record. Writes take an exclusive file lock, append a full line, flush and `fsync`.
Delivery is at-least-once: the queue record and the idempotency key are two separate appends, so a process crash between them can leave one duplicate record on retry. A production adapter should use a transactional store or make the record itself the idempotency index.
`fallback` is `null` or `{"reason": "provider_timeout", "attempts": 3}`.

## 3a. Who sends the reply
In Phase 1 the co-pilot never sends anything. Every record in every queue, including `agent_quick_approve`, is a draft for a support agent, who
reads it and sends it from the helpdesk (or edits it there, or rejects it). The demo web UI sends nothing and has no editing surface: it offers `Copy draft` and records an agent's `accepted` or `rejected` decision as an event line, as demo feedback only. There is no
automatic-send queue, record field, simulated sender or configuration switch. Automatic sending is a deferred future option with its own
enablement gates in `docs/phase2.md` ("Automatic sending: deferred"); a future sink adapter for it would also need the helpdesk idempotency, failure handling and rollback listed there.

## 4. Failure handling

| Failure | Behaviour |
|---|---|
| Timeout / 429 / 5xx | retry up to 2 times with exponential backoff and jitter; then fallback record |
| Invalid JSON or schema | one repair retry with the validation error; then fallback record |
| Unknown enum value | treated as invalid output |
| Reported model cost exceeds the per-ticket budget | result rejected, fallback record (`fallback.reason = "cost_cap_exceeded"`) |
| Kill switch `COPILOT_ENABLED=false` | no model call; record in `agent_manual` with `fallback.reason = "disabled"` |
| Sink write failure | the CLI/web returns an error; nothing is silently dropped |

A fallback record has an empty or holding draft, queue `agent_manual`, `review_required: true`, and the failure reason.

## 5. Configuration (environment)

| Variable | Default | Meaning |
|---|---|---|
| `COPILOT_LLM` | `mock` | `mock` or `openai` |
| `OPENAI_API_KEY` | none | never stored in the repo |
| `COPILOT_MODEL_CLASSIFY` / `_DRAFT` | luna / terra | model per role |
| `COPILOT_KB_MODE` | `full` for openai, `retrieve` for mock | whole four-page KB in the prompt (real provider), or the mock's deterministic BM25 retrieval (repeatable offline tests) |
| `COPILOT_ENABLED` | `true` | kill switch |
| `COPILOT_OUTBOX_DIR` | `outbox` | sink location |
| `COPILOT_MAX_TICKET_COST_USD` | `0.05` | per-ticket model-cost budget (checked after each call, from reported usage) |
| `COPILOT_TIMEOUT_S` / `COPILOT_RETRIES` | `30` / `2` | provider call timeout in seconds / retries |

## 6. Helpdesk mapping (Phase 2 sketch)

queue → helpdesk group or tag; priority → priority field; draft → saved reply in the composer; classification and notes →
internal note; the agent's action (sent unchanged, edited, rejected) is captured by the helpdesk integration with an edit-distance metric and a reason code. The Phase 1 demo UI records only `accepted` / `rejected`.
