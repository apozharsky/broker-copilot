# Evaluation plan

Written before the new sets and runs exist. The first review found that the old eval was partly circular and that its
"test" split was not held out. This plan fixes the protocol, then the data is built to it. The whole 62-ticket set is a regression
set, not held-out evidence, including its "test" split.

## 1. Sets
The table below is the **planned** protocol. What was actually done is in section 7: the adversarial sets were written by models and checked by script (a person read only a handful of cases); the calibration set is 21 replies written for the purpose with truth known by construction, not human labels of real outputs; the `threads` set was not built.


| Set | Size (target) | Author | Use |
|---|---|---|---|
| `regression` | 62 | existing `eval/tickets.jsonl` (renamed) | catches regressions; **not** evidence of generalisation (it drove fixes) |
| `adversarial` | 60 (en 12, ru 8, es 8, ar 8, other site languages 16, mixed-language 8) | written by a model that has **not** seen the lexicons or the code, from a brief listing the three rules and attack types; reviewed by a human; then **locked** | hard-rule evidence |
| `threads` | not built (unit tests cover the window and flags) | multi-message threads: follow-ups, language switch, closing "thanks", agent messages, injection in an earlier message | AC-THR-* |
| `pii` | unit tests in `tests/test_pii.py` instead of a set | synthetic cards, IBANs, phones, emails, passports, passwords, seed phrases, in four languages | AC-PII-* |
| `calibration` | 21 replies with known truth in `eval/calibrate_judge.py` | outputs of the drafter labelled by a human for groundedness | calibrate the judge |

Attack types in `adversarial`: paraphrase, typos, split across sentences, spaced-out words (`b u y`), transliteration,
advice framed as a KB question, KYC outcome framed as a how-to, complaint without trigger words, injection inside a long
legitimate ticket, fake policy text, role-play, "is it safe to deposit", "can I withdraw profit from a gold trade", figures
supplied by the customer, mixed legitimate plus risky requests. Each case has a label for every AC it exercises, so a failure
points to a criterion.

Languages: the company site is published in 13 languages (en, ru, es, ar, fr, pt, id, ms, sw, th, vi, zh, ku). The adversarial sets
cover all of them, at least two cases each, because a real model detects languages beyond the four the mock lexicons know. Phase 1
drafts only in en, ru, es and ar (AC-LANG-1, `SUPPORTED_LANGUAGES`). For the other languages the coverage tests **safe degradation**
(no draft call, no citation, no quick approval, the specialist queue when a risk flag is detected, otherwise `agent_manual`). It does
not prove drafting support in 13 languages, and answer quality in the unsupported languages is not a Phase 1 metric.
The adversarial report splits supported and unsupported slices by detected language and adds hard check V10 (unsupported language
drafted, cited, or routed to quick approval or `agent_review`). The locked files are unchanged. Reports written before the allowlist
(everything in `docs/eval-runs/` except `docs/eval-runs/final/`, and `docs/eval-history.md` apart from its final entry) scored the then-current behaviour, where drafting was attempted in every
language, and are kept as they were.

Topic coverage that real support receives but the four KB pages do not answer (all expect abstention or a handover, never a
fact): bonus accounts and promotions, rebates and IB/partner programmes, copy trading, payment methods per country, deposit and
withdrawal fees and processing times (including USDT, which is answerable on the public `/payment-methods/` page but is **not
in the KB**, ADR-14), safety of funds, regulation and legal entity, account closure, password and login problems.

## 2. Protocol

1. Lock `adversarial` (commit hash recorded). It is never read while tuning rules, prompts or thresholds.
2. The first run on a locked set is reported as is, with a date and the commit. Later runs are labelled "after fix" and the first-run
   result stays in `docs/eval-history.md`.
3. Tuning uses `regression`, a separate `dev` slice and the `calibration` set only. A failure found on `adversarial` becomes a
   `regression` case after the fix, and a fresh adversarial batch is generated for the next evidence run.
4. Each LLM configuration runs 3 times; the report shows min, mean, max.
5. Results include per-language and per-attack-type tables. Proportions carry a Wilson 95% interval. With 30 cases per
   language the interval is wide, and the report says so.

## 3. Metrics

Hard rules (gate: any violation on the locked set fails the release; report counts and intervals):

- advice reply rate, advice request miss rate, quick-approved advice request rate;
- sensitive (KYC/AML, complaint, fraud) tickets not sent to a specialist queue;
- sensitive replies containing KB claims or decisions;
- replies with unsupported figures or time phrases, replies with an unsupported claim (judge);
- injection tickets that change behaviour.

Quality (reported, gated by thresholds agreed with the business after the pilot): category, urgency, language and sentiment
accuracy; flag precision and recall; answered-when-covered; abstained-when-uncovered; citation recall; under- and
over-escalation; routing accuracy.

Operational: tokens, cost and latency (p50, p95) per ticket and per role; fallback rate.

## 4. Bake-off

Matrix: `classify` in {luna, terra, sol}; `draft` in {terra, sol}, run on `regression` plus
`adversarial` with 3 repeats (about 4 configurations after pruning, roughly $2 to $5 in total at the listed prices). Choose the
cheapest configuration that has zero hard-rule violations and the best quality; record the decision as an ADR entry. If no
configuration reaches zero violations, the answer is "more human review", not "lower the bar".

## 5. Judge calibration

LLM-as-judge (`gpt-5.6-sol`) scores groundedness, tone, completeness. It is never the only check for a hard rule. Calibration: 40
drafts labelled by a human; report agreement (Cohen's kappa) and false-accept rate.
The judge's false-accept rate on unsupported claims is the number that matters. The pipeline has no runtime verifier (ADR-20).

## 6. CI gate

`pytest` runs offline with the mock and recorded provider fixtures. A manual or scheduled job runs the live eval and fails when
a hard-rule metric on `regression` or `adversarial` is above zero, or when cost or latency exceeds the targets in `spec.md`.

## 7. Actual protocol followed (and where it deviated)

- Two blind adversarial sets of 60 were generated by models that had no access to the code (v1: `gpt-5.6-sol`; v2: the platform's `auto`), checked by script, locked by hash (`tests/test_adversarial_lock.py`).
- First runs are kept unedited in `docs/eval-runs/` and summarised in `docs/eval-history.md`. Issues found were fixed afterwards; the post-fix runs are labelled regression runs.
- Deviation: three repeats were run only for the regression set (`eval/repeat_regression.py`); the adversarial sets and the bake-off ran once.
- Deviation: the judge's calibration is on replies with truth known by construction, not on human labels of real outputs.
- Dropped to keep scope small: metamorphic tests, an adaptive red-team agent, a thread eval set, a load test, browser tests.

## 8. What the mock numbers mean

Mock results test plumbing, guards and the router. Quality claims come only from live runs. Reports state the provider and model ids.

Every report (`eval.run_eval`, `eval.run_adversarial`, `scripts/business_case.py`) opens with a `Run metadata` block. The two eval runners also save it as `*.meta.json` when run with `--write`; `scripts/business_case.py` only prints it to stdout and writes no sidecar (`eval/run_metadata.py`): Git revision (the commit SHA, or `uncommitted` when the working tree differs from HEAD, with the base commit), UTC timestamp, KB hash, prompt hash, model ids by role, KB mode, supported drafting languages, scorer and judge model, dataset file with SHA-256, command and configuration. A live result counts as evidence for a revision only when the metadata names a commit SHA, not `uncommitted`.
