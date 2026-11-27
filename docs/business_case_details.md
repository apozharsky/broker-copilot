# Business case scenario: illustrative arithmetic, not an estimate
**We have no economic data from the broker.** Every input below except the measured tokens, cost per ticket, latency and routing of the 62 synthetic tickets is an invented placeholder: labour rate, handling minutes per ticket type, ticket mix, quick-approve and review times, QA load, platform and upkeep, build cost, adoption ramp and the cost and rate of harmful sends. None has a source. The money figures (net per month, payback, break-even volume) are the arithmetic of those placeholders and must not be quoted as results. The decision page is `docs/business_case.md`; this file shows the formula, which inputs move it most, and where `scripts/business_case.py` takes them from.

**With the invented placeholders below, the scenario nets about $2,200 a month (15% of placeholder labour), repays a $12k placeholder build in 7 months after a 3-month placeholder adoption ramp, and breaks even at about 3,100 tickets a month.** These outputs only show how the arithmetic behaves. Model cost is the one real number: about $51 a month. Automatic sending is not part of Phase 1.
Reproduce: `python scripts/business_case.py --llm openai --workers 6` (about $0.3 of model calls). Every number that was not
measured is an assumption named at the top of that file.

## What was measured, and what was assumed

Measured on 62 synthetic tickets, live, `gpt-5.6-luna` classifying and `gpt-5.6-terra` drafting, whole KB in the prompt, on candidate
commit `7974774` (`docs/eval-runs/final/business-case-openai.md`): cost **$0.0051 per ticket**, 926+59 tokens to classify and 1,742+111 to
draft, latency **p50 3.2 s, p95 4.2 s**, and where the tickets go. Of the tickets the KB can answer, 11 of 27 reach `quick approve`,
15 go to review and 1 to manual handling (the four KB pages conflict, which forces review). Earlier runs gave $1,923 a month, $0.0053 per
ticket and payback in month 8. The final run replaces them as the current-revision figures; the cause of the difference was not isolated (the system and prompts changed in between, and each live run is a single sample).

Placeholders (no broker data was available; none has a source): 5.73 agent minutes per ticket today, a ticket mix (55% answerable from the KB, 17%
FAQ-type questions the KB does not cover, 3% advice requests, 10% complaints/KYC/AML/fraud, 15% other), $15 per hour fully
loaded, quick-approve takes 1 minute, a review takes 60% of today's time, $1,000 a month platform and upkeep, 5% of replies
re-read by a team lead, adoption of 40% / 70% / 100% in months 1 / 2 / 3.

## The numbers (assist-only, default configuration)

| | Per month |
|---|---|
| Agent minutes per ticket: today 5.73, with the co-pilot | 4.06 |
| Gross labour saving (at full adoption) | $4,183 |
| Team-lead QA re-reads | -$188 |
| Model cost | -$51 |
| Platform and upkeep | -$1,000 |
| Expected harmful-send cost (base scenario: 0.03% of tickets at $250) | -$750 |
| **Net** | **$2,195** |

Queue shares in the assumed stream: 41% careful review, 27% manual handling (little saving), 22% quick approve, 9% specialist queues.

## Which configuration

| Choice | Recommendation | Why |
|---|---|---|
| Who sends | A support agent sends every reply. Routine, fully grounded tickets go to `agent_quick_approve`: the agent reads the draft and sends it in about a minute, without the specialist or careful-review queues. | "Route to a human reviewer whenever required" is read as: routine tickets avoid specialist and careful-review queues, not as sending without a person. Automatic sending is not built; see the next section. |
| Models | luna classifies, terra drafts | `terra+terra` and `luna+sol` cost 43% and 85% more per ticket on the regression tickets (50% and 87% on the adversarial set) and showed no measured gain on 60 adversarial cases (ADR-17). |
| Fixed behaviours | Complaints, KYC/AML and security get handover replies with no KB facts; declined advice and partial answers are reviewed | These are where wrong replies are most expensive. |

## Automatic sending: deferred

Automatic sending could add at most about $560 a month (the 22.4% of tickets that reach `agent_quick_approve`, one agent minute each), and it
pays only if fewer than about 0.1% of the replies sent are wrong ($250 per incident, break-even 1 in 1,000). Showing that takes about
3,000 reviewed, error-free candidate replies. Current evidence cannot show it: an earlier experiment found no unsafe reply among 19 distinct
replies, which bounds the rate only below about 15% (`docs/eval-history.md`). The figures come from an analytical section of
`scripts/business_case.py`, not from any automatic-send code. Prerequisites for a future phase: `docs/phase2.md`.

## What moves the answer

| Lever | Effect on monthly net |
|---|---|
| Harmful-send scenario: low (0.01% at $50) / base (0.03% at $250) / **high (0.1% at $2,000)** | $2,895 / $2,195 / **-$17,055** |
| Labour rate $8 / $15 / $30 per hour | $330 / $2,195 / $6,190 |
| Ten points of the stream move from "KB does not cover it" to "covered" (adding the payment-methods page and similar) | +$215 at $15/h |
| LLM token cost 1.5x higher (non-Latin text in the supported languages ru and ar, or a price rise) | -$25 |
| Break-even harmful sends | 0.12% of tickets at $250 each, 12 incidents a month |

Language scope: the estimate assumes a pilot population whose tickets are in English, Russian, Spanish or Arabic, the only languages Phase 1 drafts in (ADR-21). Tickets in other languages get a classification, a priority and the right queue but no draft, so they save little or no handling time. Their share of the real stream is unknown and must be measured in the shadow period; the 55% answerable-from-the-KB share in the assumed mix applies to supported-language tickets only. The token-cost row above is a cost sensitivity on the supported languages only; Thai, Chinese and other languages are not drafted in Phase 1.

The result is sensitive to two things, neither of which the co-pilot's model controls: what a harmful send costs a regulated
broker, and how often a tired agent sends a draft without reading it. At $8 an hour the case is marginal.

## What these numbers do not prove

1. **Agent minutes, ticket mix and the cost of an incident were not measured.** A two-week shadow period on 200 real tickets
   replaces all three. Until then this is a scenario, not a forecast.
2. **Quality was measured on synthetic tickets.** The two adversarial sets (60 cases each) show 0 hard-rule violations in the
   latest runs, including the final run on the candidate commit; 0 of 60 means a true rate up to about 6% cannot be excluded. The sets were used to find and fix issues, so the
   latest runs are regression runs (`docs/eval-history.md` keeps the first runs, unedited).
3. **The KB limits the benefit.** The four pages conflict, are silent on fees, limits and payment methods, and the cheapest lever is
   fixing them (`docs/kb_findings.md`).
4. **Prices are the published list prices of 2026-11-26** (`config/pricing.json`); `gpt-5.6-sol` has a promotional price until 30 November.

## Decision rule

Run Phase 1 if a shadow period shows at least 3 agent minutes per ticket today (break-even is about 2.7 minutes at the same mix and
savings ratio), the compliance team
accepts the incident-cost assumption or measures it, and a held-out live eval keeps hard-rule violations at 0. Stop otherwise.
