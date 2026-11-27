# Phase 2: keeping it working as volume and the KB grow

## What actually grows

10,000 tickets a month is about 330 a day, or 14 an hour. Average volume is modest. Peak concurrency and provider latency must be measured before deciding whether a queue or additional workers
are required. The things most likely to break as the product grows are different:

1. **The KB and SOPs grow and contradict each other.** Four pages already conflict (C1 to C4). Forty pages will conflict more.
2. **Silent quality drift.** A KB edit, a prompt tweak or a provider model update can change behaviour with no error.
3. **More languages, more jurisdictions, more entities.** A policy that is true for one entity is false for another.
4. **Trust and audit.** Someone will ask why the co-pilot said what it said on a given date.

So Phase 2 invests in the evaluation loop, KB governance and auditability first, and in infrastructure second.

## First step: grow the KB, with a conflict check

The biggest lever in `docs/business_case.md` is KB coverage, not the model. The company site already has the missing content:
`/payment-methods/` (methods, minimums, commissions, processing times, per country), account types, promotions, copy trading.
Bringing it in needs three things at once, or it creates new wrong answers:

1. A **conflict linter** at ingest. Example already found: minimum deposit "USD1" on the payment-methods page against "from 8 USD" on the deposit and home pages (`kb/known_issues.json`, X1).
2. **Metadata** on every chunk: legal entity and jurisdiction (the site is a group domain with a Mauritius broker and a Cyprus payment agent), country for payment methods, effective date, owner.
3. **Source of truth**: the pages are built from CMS custom post types (the sitemap lists `questions_deposit`, `steps_withdraw` and similar, with modification dates). Ingest from the CMS or REST API on modification date, not from scraped HTML, and run the eval on every change. Image-only content (payment logos, step screenshots) needs alt text from the content owner, or a vision-model extraction reviewed by a person.

## Workstreams (capability areas, not a deployment order)
The numbering is a priority for engineering effort. It is not the order in which anything reaches real tickets: the approvals and rollout steps in the two sections below gate every real customer ticket, whatever the workstream number (for example, workstreams 4 and 6 must be done before shadow mode).

| # | Workstream | What changes from Phase 1 | Done when |
|---|---|---|---|
| 1 | **Regression eval in CI** | Grow `eval/tickets.jsonl` from real tickets (200+, only after the harness redaction gate in "Before any real customer ticket is processed" item 0 is met; stratified by language and intent, with a held-out split nobody tunes on). Every change to KB, prompts, model or thresholds must pass it. Red-team set for the three hard rules. | Hard-rule violations are 0 on every PR; per-language and per-intent metrics are tracked. |
| 2 | **KB as a managed product** | Versioned chunks with owner, effective date, product, legal entity and jurisdiction. A conflict check at ingest (same entity, overlapping claims, different numbers) fails the build, like a lint rule. Replace the hand-written `kb/known_issues.json` with that check. | A KB change cannot merge while it contradicts another page. |
| 3 | **Retrieval** | Hybrid BM25 plus multilingual embeddings, with a reranker. Metadata filters (entity, product). Answerability judged by the LLM against the passages, not by the lexicon coverage heuristic used by the mock. | Recall@3 of the right chunk measured on the eval set. |
| 4 | **Authenticated helpdesk integration** | Replace the demo UI (no authentication, copy and accept/reject buttons only) with an app inside the helpdesk (Zendesk, Freshdesk or similar): draft in the reply box, route as a queue or tag, agent edits are captured. Webhook in, async job, result written back, with SSO and per-agent permissions. | Agents never leave their tool; every action is attributable to an authenticated agent. |
| 5 | **Audit and feedback** | Append-only log: ticket id, KB version, prompt version, model id, flags, draft, final sent text, agent edit distance, reason codes when the agent rejects a draft. | Any reply can be reconstructed and explained. |
| 6 | **Data protection** | Redact account numbers, emails, phone numbers and document images before the model call. Pin provider region and zero-retention terms. Retention policy for the audit log. | Reviewed by compliance and the DPO. |
| 7 | **Reliability and cost** | Queue with retries and idempotency, provider timeout and fallback to "no draft, route to manual", prompt caching for the system prompt and common passages, per-ticket cost and latency dashboards, a kill switch per intent. Validate the model pricing configuration (`config/pricing.json`) in deployment or CI and alert when a configured model has no current pricing entry. Configure provider-side project budgets and alerts: the per-ticket model-cost budget in the code is checked after each call from reported usage, so the provider's limit stays the final spend control. | A provider outage degrades to today's process, never to a wrong reply; spend limits exist outside the application. |
| 8 | **Guards as shared policy** | Compliance owns the trading-advice and KYC/AML pattern lists and the router table. They are data files with tests, reviewed like code. A second, independent model-based check on the draft for the three hard rules. | Policy changes do not need a code deploy by the ML team. |
| 9 | **Account context for the agent** | Only after workstream 4 and the data-governance approvals below. Use only the `customer_id` supplied by the authenticated helpdesk integration, never a customer chosen from free-form ticket text. Fetch typed, read-only fields (for example verification status, last deposit and withdrawal status). Show them to the support agent separately from the generated reply. Do not place account facts in the drafting prompt until authorization, retention, disclosure and grounding rules are approved. | A wrong-person disclosure is not possible by construction; compliance has signed off the fields and their retention. |

## Before any real customer ticket is processed
Phase 1 was built and measured on synthetic tickets only. None of the following exists yet, and none may be skipped before shadow mode runs on real tickets:
0. Known limitation, eval harness: `eval/run_eval.py` and `eval/run_adversarial.py` write the original case text into reports and JSON, and the offline judge receives the original case text. Only the runtime pipeline and the outbox redact. Real customer tickets must not be used as eval datasets or sent to the judge until the harness redacts each case once, before the pipeline run, report writing, JSON persistence and judge calls, with a test that uses a Luhn-valid card number and an email and checks that neither appears in reports, written JSON or the judge request.
1. Provider privacy, retention and regional-processing agreement.
2. DPO and compliance approval.
3. PII and data-flow review (what leaves the helpdesk, what is stored, where).
4. Audit retention policy.
5. Provider-outage fallback and kill switch tested in the deployed environment.
6. Authenticated helpdesk integration (workstream 4).
## Rollout, in this order
7. **Shadow mode** (2 weeks): the co-pilot runs on live tickets, agents do not see it. Compare its classification and routing with what agents did. This produces the labelled held-out set, and measures the share of tickets in languages outside en, ru, es and ar, which get no draft.
8. **Assist for a pilot group** (2 to 4 weeks): drafts visible to 10 to 20% of agents. Measure agent minutes, edit distance, rejection reasons, and escalations that the co-pilot missed.
9. **Assist for everyone.** This is the Phase 1 configuration in the business case. A support agent sends every reply.
Account context (workstream 9) comes after steps 1 to 6 and after its own data-governance approval.
## Automatic sending: deferred
Not built and not planned for the rollout above. It would be considered only after a production pilot establishes an acceptable error rate, for one narrow intent at a time, and only when all of these hold:
- compliance has approved the intent, its reply wording and the incident-cost assumption;
- every factual claim is checked against its cited passage by a method calibrated against human labels;
- no sensitive, complaint, KYC/AML, fraud, trading-advice, prompt-injection, personal-data, partial-answer, KB-conflict, KB-gap or unsupported ticket, and no multi-message thread, can take this path;
- a per-intent kill switch and an append-only audit trail exist, and a person re-reads a random sample of what was sent;
- the measured wrong-reply rate is below the break-even computed from measured inputs (the illustrative scenario in `docs/business_case_details.md` gives about 0.1% at a placeholder $250 per incident; the real figure needs the broker's cost of a wrong reply), with about 3,000 reviewed error-free candidate replies for that intent after a shadow period;
- helpdesk sends are idempotent, monitored and can be rolled back.
## Metrics to watch

- Hard rules: advice in replies, sensitive tickets not escalated, unsupported figures in sent text. Target 0, alert on 1.
- Quality: share of drafts sent unchanged, edit distance, abstain rate and the share of abstains an agent then answered from the KB (missed coverage).
- Routing: under-escalation found by QA sampling, over-escalation rate.
- Business: agent minutes per ticket by queue, cost per ticket, first-response time.
- Drift: all of the above per KB version and per model version.

## Risks and open questions for the business

- Who owns each KB page, and who approves a policy change? Without an owner, conflicts stay.
- Which legal entities and jurisdictions does support serve? The KB's access notice says availability depends on the customer's jurisdiction.
- Does compliance accept the definition of "trading advice" and "KYC outcome" in `copilot/lexicon.py`? That is a legal question, not an ML one.
- Retention and location rules for ticket text sent to a third-party model.
