# Threat model and data handling

## 1. Assets and trust boundaries

```
 customer ──(untrusted text)──> helpdesk ──> [co-pilot] ──(redacted text)──> LLM provider (third party)
                                                  │  ▲
                              KB snapshots (trusted, reviewed)
                                                  ▼
                              outbox JSONL (redacted)  ──>  agent / specialist queue
```

Trusted: KB snapshots, prompts, rules, config. Untrusted: every customer message (including earlier messages in a thread
and anything quoted or forwarded inside them), and every model output until it passes the checks. Sensitive: ticket
text (personal data), account facts, API keys.

## 2. Threats and controls

| ID | Threat | Controls | Residual risk |
|---|---|---|---|
| T1 | **Direct prompt injection** in the ticket ("ignore previous instructions", fake policy, role-play) | Ticket sent as a delimited data field with an explicit "untrusted data" instruction. Schema-constrained classification (enums). The model has no tools, secrets or actions. Output checks. Injection flag routes to a person. A person sends every reply (ADR-2). | A cleverly steered draft that passes all checks still reaches a human reader. |
| T2 | **Indirect injection** via earlier thread messages, quoted emails, forwarded text | Same treatment for every customer-authored message. Agent messages are context, not facts. Old drafts are never trusted. No summaries in Phase 1. | Same as T1. |
| T3 | **Harmful content in output** (advice, invented fees, decisions) | Input flags, output checks, router, human sender. Rogue-model test proves the output layer holds when the model misbehaves. | Paraphrased advice in a language the output patterns do not cover; the agent who reads every reply is the last control. Measured on the adversarial set. |
| T4 | **Personal data sent to the provider** | Redaction before every call (section 3). Synthetic data only until compliance approves provider terms. | Names and free-form addresses are not reliably redacted by regex. |
| T5 | **Credentials in tickets** (password, PIN, CVV, API key, seed phrase) | Detection raises the security flag and redacts. Agent note: remove from the helpdesk copy. | Customer already exposed the secret to the helpdesk. |
| T6 | **Cross-customer leakage** | No memory across tickets, no shared prompt state, each call built from one thread only (AC-THR-3). | None known in design; verify by test. |
| T7 | **Wrong-person disclosure of account facts** | Not applicable in Phase 1: the co-pilot reads no account data. If account context is added later (`docs/phase2.md`), it needs this threat re-assessed first. | None in Phase 1. |
| T8 | **Cost abuse or runaway** (huge tickets, repeated submissions, open web endpoint) | Input size limits, per-call output-token limits, a per-ticket model-cost budget checked from reported usage (not a pre-call guarantee), idempotency, a request-size limit on the web endpoint. A provider-side project budget and alerts must still be configured (`docs/phase2.md`). Web UI binds to localhost and has no auth (demo only). | The demo UI must not be exposed. |
| T9 | **Provider outage, slow or malformed responses** | Timeouts, bounded retries, repair retry, fallback to manual queue, kill switch (AC-FB-1 to AC-FB-3). | Longer agent handling time during an outage, equal to today's process. |
| T10 | **KB errors or conflicts** reproduced to customers | Verbatim quoting, conflict flags, forced review (AC-GRD-5), conflict list in `docs/kb_findings.md`. | The KB itself can be wrong. An owner must fix the source. |
| T11 | **Log and artefact leakage** | Only redacted text in logs, outbox, eval outputs. `eval/results/` and `outbox/` are git-ignored. API key only from the environment. | Operator error. |
| T13 | **A reply sent without a person reading it** | Not possible in Phase 1: there is no automatic-send path, simulated sender, queue or configuration switch (ADR-20, AC-SEND-1). A support agent sends every reply. | If automatic sending is ever added it needs its own threat entry and the gates in `docs/phase2.md` ("Automatic sending: deferred") first. |
| T12 | **Regulatory exposure** (record keeping, jurisdiction restrictions, "reverse solicitation" notice on the KB pages) | Replies must not promote trading or invite deposits beyond a cited answer (AC-GRD-6). Compliance reviews advice and KYC definitions and retention. | Needs a legal decision per jurisdiction; not solved in code. |

## 3. Personal data handling

Classes and treatment before any model call (`copilot/pii.py`, tested in `tests/test_pii.py`):

| Class | Detection | Placeholder |
|---|---|---|
| Payment card number | 13-19 digits with Luhn check, spaces and dashes tolerated | `[CARD_n]` |
| IBAN / account numbers | IBAN pattern with mod-97 check; long digit strings (10+) not otherwise matched | `[IBAN_n]`, `[NUMBER_n]` |
| Email | RFC-like pattern | `[EMAIL_n]` |
| Phone | International and local formats with 8+ digits | `[PHONE_n]` |
| Government ID / passport | keyword context ("passport", "паспорт", "pasaporte", "جواز") followed by an alphanumeric token | `[ID_n]` |
| Crypto address | BTC, ETH, TRON patterns | `[WALLET_n]` |
| Credentials | keyword context ("password", "пароль", "contraseña", "كلمة المرور", "PIN", "CVV", "seed phrase") followed by a value | `[SECRET_n]` plus security flag |

Rules:

- Redaction happens on every customer-authored message in the thread, before classification, drafting and verification.
- Placeholders are never restored. A reply that contains a placeholder is invalid (the output check rejects it).
- Customer figures are not evidence for a reply (AC-GRD-2).
- Stored and logged text is the redacted text. The raw ticket stays in the helpdesk, which is the system of record.
- Attachments and images are never read or sent.
- Retention for outbox and audit files is a policy decision (proposal: 90 days for outbox, longer for audit hashes), to be set by compliance.
- Provider settings to confirm with the OpenAI agreement before real data: no training on API data, retention and zero-data-retention eligibility, regional processing (listed at +10% for newer models), sub-processor list. These are open items, not assumed.

## 4. Risk register: other narrow points

| Point | Where handled |
|---|---|
| Duplicates, retries, reopened tickets | idempotency key in the outbox (`integration.md`) |
| Language switch inside a thread | each customer message is classified; reply language follows the last message |
| Arabic and other digits breaking the figure check | normalisation in the validator (AC-GRD-2) |
| Right-to-left rendering in the UI | `dir="auto"` on reply text |
| Agent edits not captured | outbox has `agent_action` events; the demo UI records accept/edit/reject locally |
| Non-determinism of models | temperature 0 where supported, model ids recorded, eval repeated 3 times |
| Model or prompt change causing drift | eval gate before any config change |
| Overloaded human queues | queue sizes in the outbox report; SLA targets are a business input |
| Provider rate limits | retries with backoff and a concurrency cap |
