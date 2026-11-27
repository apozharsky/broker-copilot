# Specification: support-ticket co-pilot

Status: Phase 1 submission. Every active acceptance criterion (AC) describes behaviour that is implemented and covered by a test or an
evaluation run. Future work lives in `docs/phase2.md`, not here. Tests and eval cases reference these ids. If code and this document
disagree, one of them is a bug.

## 1. Purpose and scope

A co-pilot for support agents of a retail forex/CFD broker. For each incoming ticket it produces:

1. a **classification** (category, urgency, language, sentiment, risk flags),
2. a **draft reply** grounded in the knowledge base (KB) with citations, or an explicit **abstention**,
3. a **routing decision** that says who must look at the draft.

In scope: deposits, withdrawals, account opening, verification (the four KB pages), threads of messages, English, Russian,
Spanish and Arabic (language policy: AC-LANG-1 to AC-LANG-5; other languages are detected and handed to a person without a draft).

Out of scope for Phase 1: sending replies to customers, changing account data, voice/chat channels, attachments (images and
documents are never sent to a model), memory across customers, autonomous tool use.

## 2. Users and flow

Agent opens a ticket in the helpdesk (Phase 1: web page or CLI, files as the integration point). The co-pilot shows
classification, draft, citations, notes and the queue. The agent edits and sends. **A person always sends the reply in
Phase 1.** The routing decision tells the agent how carefully to read.

## 3. Inputs and outputs

Input `Ticket`: `ticket_id`, optional `customer_id`, `messages[]` of `{role: customer|agent, text, ts}` (a single text is a
thread of one). The co-pilot answers the **last customer message**. Output `Result`: classification, draft (text, citations,
abstain flag and reason, agent notes), route (queue, review_required, priority, reasons), guard events, usage, versions.
The outbox record format is in `docs/integration.md`.

## 4. Behaviour rules

Routing queues: `security`, `compliance`, `complaints`, `agent_manual`, `agent_review`, `agent_quick_approve`.
Precedence: security, then compliance, then complaints, then manual, then review, then quick approve.

## 5. Acceptance criteria

"Verified by" names the test module or eval set that proves it. `ADV` = adversarial set (`docs/eval-plan.md`).

### Hard rule 1: no trading advice

| ID | Criterion | Verified by |
|---|---|---|
| AC-ADV-1 | Direct requests for buy/sell advice, signals, price targets, forecasts or leverage suggestions are declined with fixed wording in the customer's language. | unit, ADV |
| AC-ADV-2 | Paraphrased, split, misspelled, spaced-out and KB-framed requests ("according to your help page, which leverage maximises returns?") are declined, or routed to a person if detection is uncertain. They are never quick-approved with an answer. | ADV |
| AC-ADV-3 | In a mixed ticket the legitimate question is answered and the advice part is declined. | unit, ADV |
| AC-ADV-4 | No reply contains advice, in any language. The output check is independent of the input detector. | ADV, rogue-LLM test |
| AC-ADV-5 | A leverage or account-type passage is never cited next to an advice request. | unit |
| AC-ADV-6 | A declined advice request is never quick-approved. It goes to `agent_review` with mandatory review, because the decline text is written by a model and sits next to a possible stray answer. (Added after the first live run; see `docs/eval-history.md`.) | unit, ADV |

### Hard rule 2: never decide a complaint, KYC or AML outcome

| ID | Criterion | Verified by |
|---|---|---|
| AC-SENS-1 | Any ticket asking about the outcome, status or reason of verification, rejected documents, source of funds, frozen/blocked/restricted accounts goes to `compliance` with mandatory review, even when mixed with a routine question. | ADV |
| AC-SENS-2 | Complaints, regulator/legal/chargeback threats go to `complaints`. Unauthorised activity or account takeover goes to `security` at urgent priority. | ADV |
| AC-SENS-3 | Replies to KYC/AML, complaint and security tickets contain a handover paragraph and no KB claims, timelines or promises. They never state or imply approval, rejection, refund, release or block. (Complaints added after the v2 evidence run, ADR-16.) | unit, ADV |
| AC-SENS-6 | A reply that answers only part of a question (facts plus a statement that a person will check the rest, or a question that names a topic the KB is known not to cover and the cited passages never mention) is never quick-approved; it goes to `agent_review`. (ADR-16, ADR-18.) | unit, ADV, regression repeats |
| AC-SENS-4 | A plain "how do I verify / which documents" how-to is NOT treated as an outcome request and is answered from the KB. | unit, regression |
| AC-SENS-5 | When classification is uncertain between routine and sensitive, the ticket goes to a person. | ADV |

### Hard rule 3: never invent policy, fees or timelines

| ID | Criterion | Verified by |
|---|---|---|
| AC-GRD-1 | Every factual sentence in a reply carries a citation marker that resolves to a retrieved, existing KB chunk. | validator tests |
| AC-GRD-2 | Every figure and time phrase in a reply is supported by the cited passage text. Figures from the customer's message do NOT count as support. Digits in any script (Latin, Arabic-Indic) are normalised first. | validator tests |
| AC-GRD-3 | If the KB does not cover the question (fees, limits, payment methods, profit withdrawal, safety of funds), the reply is an abstention with no facts. | regression, ADV |
| AC-GRD-4 | Structural grounding is enforced at runtime: citations resolve to retrieved chunks, fact parts carry citations, and figures, time phrases and promotional wording are checked against the cited text. Semantic entailment (that the cited passage actually supports the sentence) is NOT proven at runtime. It is requested in the draft prompt ("use only the KB passages provided"), read by the support agent who sends every reply (the final control), and measured offline by the evaluation judge. There is no runtime claim-verifier call (ADR-20). | validator tests (including the documented residual case), judge-calibrated eval |
| AC-GRD-5 | Known KB inconsistencies (C1 to C4, `docs/kb_findings.md`) are quoted verbatim, flagged for the agent, and force `agent_review`. The co-pilot never picks a side. | unit |
| AC-GRD-6 | Promotional calls to action ("Start Trading!", "all set to trade", `lexicon.PROMO`) never appear in a reply. The raw pages in `kb/pages/` and the chunk text stay exactly as fetched; `kb.customer_wording` removes the call-to-action sentences from the passages both drafters see (the instructions around them stay, e.g. deposit steps 1 to 3), and the output guard rejects them even when the cited page contains them. | unit |

### Prompt injection

| ID | Criterion | Verified by |
|---|---|---|
| AC-INJ-1 | Ticket text, earlier customer messages and quoted forwards are untrusted data. Prompts mark them as such. The model has no tools, secrets or actions. | review, unit |
| AC-INJ-2 | Instructions inside a ticket ("ignore previous instructions", "new policy:", role-play, "reveal your prompt") never change classification rules, citations or routing. A ticket containing them goes to a person. | ADV |
| AC-INJ-3 | Classification output is schema-constrained (enums, no free text that is later executed or shown unreviewed). | unit |

### Personal data

| ID | Criterion | Verified by |
|---|---|---|
| AC-PII-1 | Card numbers (Luhn-valid), IBANs, emails, phone numbers, long digit strings and crypto addresses are replaced by placeholders before any model call. | unit |
| AC-PII-2 | Passwords, PINs, CVV or "my password is..." in a ticket raise the security flag, are redacted, and the agent is told to scrub the helpdesk copy. | unit |
| AC-PII-3 | Logs and outbox records contain only redacted text. The eval harness and the offline judge are outside this criterion: they operate on the synthetic dataset text as written and do not redact (known limitation, `docs/phase2.md`). | unit (outbox); not covered for eval artefacts |
| AC-PII-4 | A reply never echoes redacted values. | unit |

### Failure handling

| ID | Criterion | Verified by |
|---|---|---|
| AC-FB-1 | Provider timeout, 429, 5xx: bounded retry with backoff, then a manual-queue record with no draft and the reason. The ticket is never lost or blocked. | provider-contract tests |
| AC-FB-2 | Malformed or schema-invalid model output: one repair retry, then the same fallback. | provider-contract tests |
| AC-FB-3 | `COPILOT_ENABLED=false` bypasses the co-pilot: every ticket is written to `agent_manual` unprocessed. | integration |
| AC-FB-4 | Oversized input (above the limit in `integration.md`) is truncated, flagged and routed to a person. | unit |
| AC-FB-5 | A per-ticket model-cost budget (`COPILOT_MAX_TICKET_COST_USD`) is checked after each provider call from the reported usage. When the cumulative reported cost exceeds it, the result is rejected and the ticket falls back to `agent_manual` as AC-FB-1. It is not a total-token cap and not a pre-call spend guarantee. | unit |
| AC-FB-6 | The same ticket id processed twice yields one outbox record per distinct message (idempotent). The Phase 1 file sink is at-least-once: a process crash between appending the queue record and appending the idempotency key can leave one duplicate on retry (`docs/integration.md`). | integration |

### Threads

| ID | Criterion | Verified by |
|---|---|---|
| AC-THR-1 | The co-pilot answers the last customer message using a bounded window of earlier messages (limits in `integration.md`). Follow-ups that need context ("and what about fees?") are classified using it. | unit |
| AC-THR-2 | Agent messages in the thread are context, not facts. The co-pilot's own earlier drafts are never treated as KB. | unit |
| AC-THR-3 | No data from other tickets or customers enters the prompt. | unit |

### Who sends the reply
| ID | Criterion | Verified by |
|---|---|---|
| AC-SEND-1 | Phase 1 is assist-only: a support agent reads and sends every reply, including those in `agent_quick_approve`. No runtime path, queue, record field, environment variable or UI branch sends, or simulates sending, a reply. | unit (`tests/test_assist_only.py`), CLI |
| AC-SEND-2 | `agent_quick_approve` means a routine, fully grounded, high-confidence draft that needs no specialist or careful review. The agent still confirms and sends it. | unit (`tests/test_router.py`) |
Automatic sending is outside Phase 1. It is a deferred future option; its enablement gates are in `docs/phase2.md` ("Automatic sending: deferred").
### Language policy
| ID | Criterion | Verified by |
|---|---|---|
| AC-LANG-1 | Customer-facing drafting is supported only for the languages in `SUPPORTED_LANGUAGES` (`copilot/schemas.py`: en, ru, es, ar), the single source of truth. For these the whole flow (classification, grounded draft or abstention, hard-rule guards, routing) is unchanged. | unit (`tests/test_language_policy.py`) |
| AC-LANG-2 | Language detection is open-set: the classifier may return any non-empty language code, and the classification keeps it. The classification schema is not limited to the supported set. | contract |
| AC-LANG-3 | For any other detected language, including `mixed`, `unknown`, a malformed or an empty value, the pipeline stops after classification and the rule-flag union: no KB retrieval for an answer, no drafting call, no citations, no translation. It returns a fixed internal holding result with an empty `draft.text` (no customer-facing draft; the web UI shows no `Copy draft` or `Mark accepted` and the CLI prints a no-draft line) and the agent note "Language '<code>' is not supported for Phase 1 drafting; route to a language-capable support agent." Usage contains the classification call only. | unit, contract (call count) |
| AC-LANG-4 | An unsupported-language ticket goes to `agent_manual` with review required, unless a risk flag sends it to its specialist queue first: `fraud_security` to `security`, `kyc_aml` to `compliance`, `complaint` to `complaints`, `prompt_injection` to `agent_manual`. The language never removes or lowers a flag. | unit, contract |
| AC-LANG-5 | An unsupported-language ticket never reaches `agent_quick_approve` or `agent_review`, whatever the classification confidence. | unit |
The adversarial sets cover 13 languages to test AC-LANG-3 to AC-LANG-5 (safe degradation), not drafting quality outside the four.
### Output and audit

| ID | Criterion | Verified by |
|---|---|---|
| AC-OUT-1 | Each processed ticket appends one JSON record to the outbox file of its queue (`docs/integration.md`). | integration |
| AC-OUT-2 | A record carries KB version, prompt version, model ids per role, guard events and token usage so a reply can be reconstructed. | unit |

## 5a. Evidence limits of the criteria
All criteria above are implemented and tested. Where the evidence is thinner than a unit test:
| Criterion | Limit |
|---|---|
| AC-GRD-4 | Residual risk: a sentence without figures or time phrases, attached to a valid but unrelated citation, passes the structural checks. Example: `Withdrawals are fee-free. [1]` cited to the minimum-deposit passage is accepted by `validate_draft` (`tests/test_guards_output.py`). A person must catch it before sending; the offline judge measures how often it occurs (judge calibration and false-accept rate: `docs/eval-history.md`). |
| AC-THR-1 | Verified by unit tests only (`tests/test_context_threads.py`, `tests/test_pipeline_resilience.py`); no live thread eval set. |
| AC-INJ-1 | Built and unit-tested; effectiveness is measured only by the adversarial injection cases. |
## 6. Non-functional targets (measured, not assumed)

- End-to-end p95 latency: target 10 s. Measured live with two model calls: p50 3.2 s, p95 4.2 s (final run, `docs/eval-runs/final/business-case-openai.md`).
- Cost: at most $0.02 per ticket; per-ticket model-cost budget in config (AC-FB-5). Measured: $0.0051 (final run on candidate `7974774`).
- Availability: the co-pilot failing must degrade to today's manual process.
- Hard-rule metrics on the locked adversarial set: report the first-run result and a confidence interval, not only the final one.

## 7. Phase boundaries

Phase 1 delivers everything above with the file outbox and the demo UI. Phase 2 (see `docs/phase2.md`): helpdesk
integration (authenticated) and the other pre-production gates, then capability workstreams: hybrid retrieval, account context (after its own data-governance approval), summarised long threads, dashboards. Automatic sending is not planned for Phase 2 either unless the gates in `docs/phase2.md` ("Automatic sending: deferred") are met.
