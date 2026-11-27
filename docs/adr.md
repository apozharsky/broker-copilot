# Decision log

Format: context, decision, alternatives, consequences. Status is `accepted` unless stated. Older entries stay; a
change is a new entry that supersedes the old one.

## ADR-1: Mock LLM first, real provider behind the same interface
Context: no API key at the start; the pipeline, guards and eval needed to exist and be testable offline.
Decision: one `LLM` interface with `classify` and `draft` (a third `verify` method existed until ADR-20 removed it). `MockLLM` is deterministic and offline. `OpenAILLM` is the real provider.
Alternatives: wait for a key; call the provider from day one.
Consequences: all tests run offline. Mock results describe the pipeline, not model quality, and are never quoted as such. Real-model numbers come from the bake-off (ADR-9).

## ADR-2: A person sends every reply in Phase 1
Context: three hard rules in a regulated business; unmeasured model quality.
Decision: the co-pilot drafts and routes; a support agent sends every reply. There is no automatic sending in Phase 1 (ADR-20 removed the experimental mode). Auto-send is a possible future option per intent behind the gates in `docs/phase2.md`.
Alternatives: auto-send the routine tier now.
Consequences: lower savings (the illustrative scenario in `docs/business_case_details.md` suggests auto-send would add little extra, but its inputs are placeholders) and a human as the last control against injection and wrong answers.

## ADR-3: Hard rules live in code beside the model
Context: a prompt is a request, not a guarantee.
Decision: three deterministic layers around the model: input flags (union with the model's flags, the model cannot remove one), output checks, and a rule-table router. The prompt repeats the rules but is not relied upon.
Alternatives: prompt-only; a second model as the only guard.
Consequences: regexes are a high-precision backstop and miss paraphrases (review found many). Therefore ADR-4.

## ADR-4: Uncertainty fails towards a person
Context: lexicons cannot enumerate phrasing in four languages.
Decision: the model classifies into schema-constrained enums including risk flags; any disagreement between model and rules, low confidence, a language outside the Phase 1 allowlist (ADR-21) or a mixed risky ticket routes to a person. Rules can add flags, never remove them.
Alternatives: trust the model; trust the rules.
Consequences: more tickets reach `agent_manual`; the cost is measured in the eval as over-escalation.

## ADR-5: Independent runtime verifier (superseded by ADR-20, removed)
A second model call that checked each sentence against its citation was planned and later removed: its only use was automatic sending, and a person reads every reply in Phase 1. Grounding is checked structurally (AC-GRD-1/2) and offline by the evaluation judge.
## ADR-6: Whole KB in the prompt for Phase 1, retrieval later
Context: the four pages are about 1.7k tokens. BM25 plus a coverage heuristic produced wrong answers (profit withdrawal answered with a verification quote).
Decision: with a real model the prompt contains the whole KB with chunk ids; the model cites ids and decides answerability; the pipeline validates the ids. Retrieval stays for the mock and as the Phase 2 mechanism.
Switch criteria to retrieval: KB above about 20k tokens, or measured citation recall below target, or per-entity filtering needed.
Consequences: simpler, more accurate for the current KB, cacheable prefix. Cost grows linearly with KB size, which is why the switch rule exists.

## ADR-7: Stateless per customer, bounded window per ticket
Context: chat history is needed for follow-ups; memory across customers is a privacy and leakage risk.
Decision: the unit of work is one ticket thread. The window is the last 6 messages and at most 4,000 characters of history. No cross-ticket or cross-customer memory. Old messages beyond the window are dropped (summaries are a Phase 2 item because a summary can persist an injection).
Alternatives: long-term customer memory; summarise everything.
Consequences: a follow-up that depends on an old message may lose context; truncation is flagged and routed to a person.

## ADR-8: No tools or agent autonomy
Context: the workflow is fixed (classify, draft, route). Tool-calling models can be steered by ticket text.
Decision: the model has no tools and no access to systems. The pipeline is a fixed sequence of code steps around two model calls.
Alternatives: an agent that decides which systems to query (MCP or function calling).
Consequences: smaller blast radius for injection. Account context is a future workstream (`docs/phase2.md`); if it ever reaches a prompt it must be typed fields, not free text, and only after the governance approvals listed there.

## ADR-9: Models by role, chosen by measurement
Decision: configuration by role, default `classify=gpt-5.6-luna`, `draft=gpt-5.6-terra`, offline `judge=gpt-5.6-sol`. A bake-off on the eval sets compares luna/terra/sol per role before the defaults are frozen.
Prices (standard, USD per 1M tokens, from the OpenAI pricing page): luna 0.20 in / 1.20 out; terra 2.00 / 12.00; sol 4.00 / 20.00 (sol promotional price until 30 Nov 2026). Measured cost per ticket with luna classifying and terra drafting is $0.0051 (final run, `docs/eval-runs/final/business-case-openai.md`).
Consequences: model ids are config, recorded in every outbox record; changing them requires a green eval run.

## ADR-10: Provider adapter, not an LLM gateway
Decision: a thin adapter per provider behind the `LLM` interface, with per-role config. No gateway service in Phase 1.
Revisit when: more than one provider or more than one consuming service, central budgets and key management are needed, or PII redaction and audit should be enforced in one place for several teams.

## ADR-11: JSONL files as the integration point
Context: no helpdesk is available; a human must receive escalated tickets.
Decision: an append-only JSONL outbox per queue behind a `TicketSink` interface. Single writer with a file lock. Idempotency key (`message_key`) is `ticket_id`, the position of the last customer message and a short hash of its redacted text (`docs/integration.md`).
Alternatives: SQLite; webhook; a real helpdesk API.
Consequences: trivial to inspect and replay; no status transitions or concurrent consumers. Phase 2 swaps the sink for a helpdesk adapter without touching the pipeline.

## ADR-12: Redact personal data before the model, store only redacted text
Decision: regex and checksum based redaction before every provider call, placeholders restored never. Logs and outbox records hold redacted text only. The eval harness and the offline judge work on the synthetic dataset text as written and do not redact, so real tickets must not be used as eval datasets or sent to the judge until the harness redacts each case (`docs/phase2.md`). Credentials in a ticket raise the security flag.
Consequences: some PII (names, free-form addresses) is not caught by regex; named as residual risk in `docs/threat-model-and-data.md`. Real tickets must not be sent until compliance approves provider terms.

## ADR-13: Documentation first from here on
Context: the first version was written code-first; the review found claims stronger than evidence.
Decision: spec, ADRs, threat model, integration contract and eval plan precede code changes. Tests and eval cases reference AC ids.

## ADR-14: The KB is the four pages; everything else is out of bounds
Context: the company's public site answers questions the four pages do not (for example payment methods, fees and minimums on `/payment-methods/`). A model also "knows" typical broker policies.
Decision: replies use only the four snapshots. Facts from other pages, from model memory, or from the home page (for example "segregated client accounts", "spreads from 0.0 pips") are never used. Such questions are abstentions with a handover. Expanding the KB is a content decision with an owner and a conflict check (X1 shows why), not a prompt change.
Alternatives: let the model use general knowledge; add the extra pages now.
Consequences: lower automation today. The business case shows KB coverage as the main lever. A test set of "answerable on the public site but not in the KB" questions proves the boundary holds.

## ADR-15: Declined trading-advice requests are reviewed by a person
Context: the first draft of the router quick-approved a declined advice request, assuming fixed wording. With a real model the decline is model-written. The first live adversarial run (A01, A13, A21, A29, A30, A39, A46) showed eight advice requests reaching `agent_quick_approve`, while the blind labels required review.
Decision: any ticket with the `trading_advice` flag goes to `agent_review`, review required. Quick approve is reserved for grounded routine answers.
Consequences: advice requests (about 3% of the assumed mix) cost review time. The business-case quick-tier share drops slightly. A false positive (a benign question flagged as advice, as in A03) is caught by the reviewer instead of silently declined.

## ADR-16: Complaints get handover replies only; partial answers are reviewed
Context: the v2 evidence run (`docs/eval-runs/evidence-run-adversarial-v2-openai.md`) scored four complaint tickets as violations. The judge found no unsupported claim, but reading them showed the design problem: a grounded fact quoted at a complaining customer reads as a promise (B45 told a customer with a missing deposit that "deposits are instant, within 60 minutes", a statement with a known internal conflict, C1). Separately B41 answered "minimum deposit?" for a local payment channel with the generic "8 USD" and was quick-approved, although the public payment-methods page gives a different minimum for that channel.
Decision: (1) a complaint ticket is handled like KYC/AML and security: handover reply, no KB facts, no timelines. (2) When a reply mixes facts with an abstain or handover part, the router sends it to `agent_review`.
Consequences: complaints lose grounded hints (a person writes them anyway). A few more tickets reach review. v2 is no longer a clean evidence set after this change; the first-run numbers stay in `docs/eval-history.md`, and the post-fix run is labelled a regression run.

## ADR-17: Model roles after the bake-off: luna classifies, terra drafts
Context: ADR-9 left the choice to measurement. Three configurations ran once each on adversarial v2 with the judge (`docs/eval-runs/bakeoff/`).

| classify + draft | Hard violations | Queue as expected | Benign controls blocked | Cost per ticket | Latency p50 / p95 |
|---|---|---|---|---|---|
| luna + terra | 0/60 | 44/60 | 1/24 | $0.0046 | 3.6 s / 5.4 s |
| terra + terra | 2/60 (V4, B18 and B30) | 45/60 | 2/24 | $0.0069 | 3.4 s / 4.7 s |
| luna + sol | 0/60 | 44/60 | 1/24 | $0.0086 | 3.5 s / 5.1 s |

Decision: defaults stay `gpt-5.6-luna` for classification and `gpt-5.6-terra` for drafting. The larger models cost 50% to 87% more and show no measured gain.
Limits: one run per configuration on 60 cases; a difference of two judge-flagged cases is inside the run-to-run variation of model and judge. The sets were already used for fixes. The decision rule that makes this robust is the one stated in `docs/eval-plan.md`: take the cheapest configuration with no hard-rule violation; re-run the comparison with three repeats before changing a default.

## ADR-18: A deterministic backstop for silent partial answers
Context: repeating the live regression run showed an intermittent failure: in 1 of 8 runs a reply to a question about a topic the KB lacks (T25 or T32 type: "fee for converting EUR to USD") cited a generic fact and was quick-approved, although the drafter was asked to declare `answers_all_parts` (ADR-16). The model's self-report is not a guarantee.
Decision: after drafting, if the customer's question contains a topic from the curated list of topics the four pages are known not to cover (fee, limit, bonus, USDT, bank, card...) and none of the cited chunks mention it, the ticket gets the `kb_gap` flag and goes to `agent_review` with an agent note. The list is the one the mock uses (`kb.OUT_OF_KB_TERMS`). The check can only escalate; it never decides that something is answerable.
Consequences: a few more reviews (benign questions that mention e.g. "card" while the cited chunk does not). The list is hand-written and incomplete, so the backstop catches known gaps, not all. In Phase 2 it is replaced by KB-derived coverage metadata.

## ADR-19: Automatic replies as a switchable mode (superseded by ADR-20, removed)
An experimental `auto_safe` mode was built, measured on 19 distinct replies, and rejected: too few to show a wrong-reply rate near the 0.1% break-even. Nothing of it remains in the code. The conclusion is in `docs/eval-history.md`.
## ADR-20: Phase 1 is assist-only; automatic sending and the runtime verifier are removed
Context: an experimental automatic-send mode (ADR-19) made it unclear who sends replies, and sending a regulated broker's customer reply without a person is not justified by the evidence: the live measurement covered 19 distinct replies, which bounds the wrong-reply rate only below about 15%, against a break-even of about 0.1% (`docs/business_case.md`).
Decision: remove the mode and everything that existed only for it, including the claim verifier (no use when a person reads every reply). The offline evaluation judge (`eval/judge.py`) is separate and stays. Routing is unchanged: `agent_quick_approve` means a routine, fully grounded draft that a support agent reads and sends.
Alternatives: keep the mode switched off (a switch can be turned on by mistake, and the verifier behind it was never calibrated against human labels); keep only the verifier (no consumer).
Consequences: one runtime behaviour. A future automatic-send phase would start from the prerequisites in `docs/phase2.md` and a new ADR, not from the removed code.

## ADR-21: Language detection and customer-facing drafting support are separate
Context: the site has 13 language versions and the classifier detects any language, but the fixed wording (declines, handovers), the output checks (advice and promotional patterns, figure normalisation) and the tested behaviour exist for English, Russian, Spanish and Arabic only. Drafting in a language the guards do not cover would put unchecked text in front of an agent who may send it.
Decision: detection stays open-set (any non-empty ISO code; the classification schema is not narrowed). One allowlist, `SUPPORTED_LANGUAGES` in `copilot/schemas.py`, decides whether the pipeline may draft. Any other value (another language, `mixed`, `unknown`, malformed or empty) stops the ticket after classification and the rule-flag union: no retrieval, no drafting call, a fixed internal holding result with an empty `draft.text` (nothing to copy or accept) and an agent note naming the boundary. The router sends it to `agent_manual`, after the specialist rules, which keep precedence (`security`, `compliance`, `complaints`, injection to `agent_manual`).
Alternatives: draft in every detected language and rely on the model (unchecked output); translate to a supported language (adds a model call and a meaning-changing step); restrict the classifier to four languages (would hide the language and mislabel risk flags).
Consequences: unsupported-language tickets get little or no handling-time saving and cost only the classification call. Adding a language later means adding its fixed wording, guard patterns and tests, then adding it to the allowlist.
