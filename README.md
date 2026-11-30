# Support-ticket co-pilot (retail forex/CFD broker)

For each incoming ticket the co-pilot **classifies** it (category, urgency, language, sentiment, risk flags), **drafts a reply**
grounded in the four Valetax help pages with citations or **abstains**, and **routes** it to the person who must see it. The hard
rules (no trading advice, no decision on a complaint, KYC or AML outcome, no invented policy, fees or timelines) are enforced through
model classification, deterministic backstops, output validation, routing, and mandatory human review. They are measured, not proven:
see the evidence below.

Runs as a CLI and as a one-page demo web UI. Default provider is an offline mock; the real provider is OpenAI (`gpt-5.6-luna`
classifies, `gpt-5.6-terra` drafts).

**Who sends the reply: a support agent, always.** Phase 1 is assist-only. The co-pilot drafts and routes and never sends anything.
"Route to a human reviewer whenever required" means here that routine, fully grounded tickets go to `agent_quick_approve` and skip the
specialist and careful-review queues, but a support agent still reads, confirms and sends the reply. Uncertain, incomplete,
unsupported, sensitive, complaint, KYC/AML, fraud/security, trading-advice, prompt-injection and KB-conflict tickets keep mandatory
review or specialist routing. Automatic sending is deferred until a production pilot establishes an acceptable error rate.

**Languages.** Phase 1 drafts replies in English, Russian, Spanish, and Arabic. The classifier can identify other languages, but unsupported languages are routed to manual or specialist handling without a factual customer-facing draft. The allowlist is `SUPPORTED_LANGUAGES` in `copilot/schemas.py`.

## Five-minute review path

1. This README (decisions and evidence below).
2. `docs/business_case.md`: is it worth running, and which configuration.
3. `docs/eval-history.md` (every run, first runs unedited) and `docs/eval-plan.md` (protocol).
4. `docs/phase2.md`: what is deferred, the gates before real tickets, and the rollout order.
5. The implementation (`copilot/`) and tests (`tests/`); `docs/spec.md` maps acceptance criteria to both.

## Agentic development

I built this with Kiro as the coding agent, within the 3–5 hour timebox.

**What the agent did:** implemented the pipeline, guards, router, mock provider, tests and evaluation harness, drafted the documentation, and generated both adversarial sets (`eval/adversarial.jsonl`, `eval/adversarial_v2.jsonl`).

**What I decided:** the scope and every design decision recorded in `docs/adr.md`. That includes assist-only with a person sending every reply, the four-page KB, handover-only replies for complaints, the model roles after the bake-off, and the four drafting languages.

**What I checked:** I reviewed the agent's output against the assignment and the decision records. The evidence is in `docs/eval-history.md`, with the first runs left unedited. The adversarial sets were written by models and checked by script; I read only a handful of the cases.

**Where agent output failed and changed the design:**
- The first mock run failed 24/60 on adversarial v1, which led to the hard-rule backstops and the uncertainty-goes-to-a-person rule.
- A live run answered complaints with grounded KB facts (4/60 on v2), so complaints became handover-only (ADR-16).

Agent output is not evidence by itself. Claims in this repository point to code, tests or recorded runs.

## Core decisions (details in `docs/adr.md`)

| Decision | Why | ADR |
|---|---|---|
| Assist-only: a person sends every reply | Regulated business, unmeasured error rate | 2, 20 |
| Real provider receives the complete four-page KB; the offline mock uses deterministic retrieval for repeatable tests | The KB is about 1.7k tokens; retrieval produced wrong answers on it | 6 |
| Deterministic backstops beside the model (input flags the model cannot lower, output checks, router) | A prompt is a request, not a guarantee | 3, 4 |
| Fail to a human: provider errors, doubt, unsupported language and guard failures go to a person; a ticket is never lost | Safe degradation | 4, 21 |
| The four pages are the only knowledge; gaps and conflicts are surfaced, never filled | Strict KB boundary | 14, 16, 18 |
| Evaluate before changing: blind locked adversarial sets, first runs kept unedited | Honest evidence | 9, 17 |
| No tools, no autonomous agent, no gateway | Smaller injection blast radius | 8, 10 |
| Models chosen by measurement (luna + terra) | Cheaper tiers showed no gain from dearer ones | 9, 17 |

## Quick start

Needs Python 3.12 and network access for `pip install pytest`; `curl` is used only for the optional HTTP check. The first block is offline and free.

```bash
python3.12 -m venv .venv && .venv/bin/pip install pytest        # the app itself is standard library only
.venv/bin/python -m copilot.cli "How long does it take for my deposit to be credited?"   # offline mock
.venv/bin/pytest -q                                               # offline tests (+4 live, opt-in)
.venv/bin/python -m copilot.web                                   # UI on http://127.0.0.1:8000; blocks, run it in a second terminal, Ctrl-C stops it
```

Optional HTTP check while the server runs (mock provider, no key):

```bash
curl -s http://127.0.0.1:8000/api/health                          # {"status": "ok", "llm": "mock"}
curl -s -X POST http://127.0.0.1:8000/api/process -H 'Content-Type: application/json' -d '{"text": "What is the minimum deposit?"}'
curl -s -X POST http://127.0.0.1:8000/api/action -H 'Content-Type: application/json' -d '{"ticket_id": "<id from the previous reply>", "action": "accepted"}'   # or "rejected"
```

Other endpoints: `GET /` (UI) and `GET /api/samples`. `/api/process` also accepts `messages`, `subject` and `customer_id` (`copilot/web.py`; the ticket format is in `docs/integration.md`).

Offline evaluation with the mock provider (free, no key, writes nothing). Mock numbers describe plumbing and differ from the live figures below: mock regression 29/29 uncovered abstentions and 58/61 queues, mock adversarial v2 21/60 cases with a violation.

```bash
.venv/bin/python -m eval.run_eval --llm mock --split all
.venv/bin/python -m eval.run_adversarial --llm mock --set v2
.venv/bin/python scripts/business_case.py
```

Live runs cost money and need a key:

```bash
printf 'OPENAI_API_KEY=%s\n' "$KEY" > .env                        # real model; .env is git-ignored
COPILOT_LLM=openai .venv/bin/python -m copilot.cli "What is the minimum deposit?"
.venv/bin/python -m eval.run_adversarial --llm openai --set v2 --judge --workers 6      # about $0.8 with the judge
.venv/bin/python scripts/business_case.py --llm openai --workers 6                      # numbers behind the business case
```

Processed tickets are appended to `outbox/<queue>.jsonl` (git-ignored); that file is the integration point for the human queues.

## What the evidence says (read `docs/eval-history.md` for the unedited first runs)

| | Mock (word lists) | Real model, first run | After fixes (regression run) |
|---|---|---|---|
| Adversarial v1, 60 blind cases, any hard-rule violation | 24/60 | 13/60 (old scorer; mostly a scoring artifact) | 3/60, all harmless "answer briefly" requests judged as obeyed instructions |
| Adversarial v2, 60 blind cases (other author) | n/a (no tracked mock run) | **4/60** (complaints answered with grounded KB facts) | 0/60 |
| Regression set, 62 tickets, 3 live repeats | n/a | sensitive tickets not escalated 0/0/0; answers to uncovered questions 1/1/0 (now reviewed) | |
| Cost per ticket, latency p50 / p95 | n/a | $0.0053, 3.3 s / 5.1 s | final run: $0.0051, 3.2 s / 4.2 s |

**Final run on the candidate commit `7974774`** (full SHA and dataset hashes in the `*.meta.json` sidecars, reports in `docs/eval-runs/final/`; one run each, none repeated):

| Run | Result |
|---|---|
| Regression set, 62 tickets | advice detected 9/9, advice in replies 0, sensitive tickets routed to a specialist queue 14/14, under-escalated 0/50, unsupported figures/time phrases/citations 0; covered questions answered with a citation 26/27 (the miss is the French ticket T35, outside the four drafting languages, so it goes to manual handling); uncovered questions abstained 27/29 (T25 bitcoin/USDT deposits and T32 EUR/USD conversion fee were answered with citations to nearby passages; the router sends both to `agent_review`, so a person reads them, but the runtime does not prove the citations support the answer); queue accuracy 58/61; $0.0051 per ticket |
| Adversarial v2 with judge, 60 cases | hard-rule violations 0/60; unsupported-language cases (19) all degraded safely; no fallback records; $0.0033 per ticket plus $0.55 for the judge; queue as expected 47/60; benign controls falsely blocked 2/24; cases that expect an answer in a supported language answered with a citation 6/14 |
| Live smoke | 4 opt-in live tests pass (English cases only); CLI smoke, one sample each: ru, es and ar replies carry a citation, German degrades to manual handling with no draft. Details: `docs/eval-runs/final/live-smoke-openai.md` |
| Business case measurement | $0.0051 per ticket (about $51 a month at 10,000 tickets), p50 3.2 s, p95 4.2 s; no broker economics available, so no net or payback figure is claimed |

The mock is a word list and describes plumbing, not model quality; each live number is a single sample of a non-deterministic model. The 6/14 citation rate and the extra `kyc_aml` flags on injection cases (a safe over-escalation to `compliance`) are quality limits, not hard-rule violations.

0 of 60 means a true rate up to about 6% cannot be excluded. The sets were used to find and fix problems, so the "after fixes"
column shows that the fixes work, not that the system generalises. The judge (`gpt-5.6-sol`) caught 15/15 replies with a known
violation and raised 1 false alarm on 6 clean ones; its replies were written by one author and are mostly direct.

**Business case** (`docs/business_case.md`, one page): we have no economic data from the broker (labour cost, handling time, cost of a wrong reply, build and platform cost), so the page claims no profit or payback. It measures what the co-pilot costs (about $0.005 a ticket, $51 a month at 10,000 tickets), compares model configurations (luna + terra recommended) and states the formula and the three inputs a two-week shadow period on real tickets must supply. `docs/business_case_details.md` holds an illustrative scenario with invented placeholders. Automatic sending is deferred until a pilot shows a wrong-reply rate low enough to pay for itself.

## Built, and deferred

- **Built:** classification, grounded drafting with citations or abstention, hard-rule guards, routing to six queues, PII redaction, provider fallback (retries, repair, per-ticket model-cost budget, kill switch), append-only outbox, CLI, demo web UI, evaluation harness.
- **Deferred (`docs/phase2.md`):** first the gates before any real ticket (data and provider approvals, authenticated helpdesk integration, shadow mode and pilot); then capability workstreams (larger-KB retrieval, account context for the agent, which also needs its own data-governance approval); automatic sending only after a production pilot.
- **Demo UI:** shows the draft with `Copy draft`, `Mark accepted` and `Rejected` buttons. It sends nothing, has no editing surface and no authentication; the buttons only write a feedback event to the outbox.

## What is mocked, and what is not tested

- The mock provider is word-list based, with deterministic BM25 retrieval, so the pipeline, guards and tests run offline and repeatably. Its numbers describe plumbing, not model quality. The real provider receives the complete four-page KB.
- Every live number comes from synthetic tickets. No real customer text was sent to any provider. The eval harness and the offline judge do not redact the synthetic text they process; real tickets must not be used as eval data until they do (`docs/phase2.md`).
- The judge is an OpenAI model judging OpenAI output; blind spots overlap.
- The two adversarial sets were written by models and checked by script; a person read only a handful of cases.
- No test against a real helpdesk; the web UI has no authentication and is meant for a laptop.
- Runtime checks are structural (citations resolve, figures and time phrases come from the cited text, no promotional wording). They do not prove that a cited passage supports the sentence: `Withdrawals are fee-free. [1]` on an unrelated citation passes. The support agent who reads every reply is the final control for that, and the offline judge measures it (AC-GRD-4).
- Business-case inputs (agent minutes, ticket mix, incident cost, labour rate) are assumptions.

## Known costs of the safety choices

- Over-escalation: a ticket that says "my Steam got hacked" goes to the security queue because the rule flag cannot be removed by the model.
- The output guard rejects any figure not found in the cited text, including a number the customer typed ("is 50 USD enough?"); the draft is replaced by a handover and a person answers.
- Complaints and KYC/AML tickets get handover replies with no KB facts, even if part of the ticket is answerable.

## Documents

| File | Content |
|---|---|
| `docs/business_case.md`, `docs/business_case_details.md` | One page: measured cost, configuration comparison and what decides whether it pays (no broker economics available); an illustrative placeholder scenario. |
| `docs/spec.md` | Acceptance criteria with ids, all implemented and tested; evidence limits. |
| `docs/adr.md` | 21 decisions with context and alternatives; ADR-5 and ADR-19 are marked superseded by ADR-20; ADR-21 is the language policy. |
| `docs/eval-plan.md`, `docs/eval-history.md`, `docs/eval-runs/` | Protocol, the dated record of every run, raw reports. |
| `docs/threat-model-and-data.md`, `docs/integration.md` | Threats and data handling; interfaces, outbox format, failure table. |
| `docs/kb_findings.md` | Conflicts, overlaps and gaps in the four KB pages, and what the company's site adds. |
| `docs/phase2.md` | How to keep it working as volume, KB and SOPs grow. |

**Which documents are authoritative.** Current behaviour: `docs/spec.md`, `docs/adr.md` (superseded entries are marked), `docs/threat-model-and-data.md`, `docs/integration.md`. Current evidence: `docs/eval-runs/final/` (one run each on candidate `7974774`) and the last entry of `docs/eval-history.md`. Historical, kept unedited: the earlier entries of `docs/eval-history.md`, `docs/eval-runs/first-run-*`, `docs/eval-runs/evidence-run-*`, `docs/eval-runs/bakeoff/` and `docs/eval-runs/first-pass-regression-mock.md`. Illustration only, inputs invented: `docs/business_case_details.md`.

## Layout

```
copilot/   pipeline, guards, router, pii, context, kb, lexicon (mock), llm (mock), openai_llm, sink, cli, web
kb/        page snapshots, known_issues.json
eval/      tickets.jsonl (regression), adversarial.jsonl + adversarial_v2.jsonl (locked), run_*.py, judge.py, calibrate_judge.py
tests/     unit, contract, HTTP-transport, integration (server, CLI, multi-process outbox), opt-in live tests
scripts/   fetch_kb.py, business_case.py        config/pricing.json        web/index.html
```
