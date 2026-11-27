# Business case: is the co-pilot worth running at 10,000 tickets a month, and with which configuration?

**We have no economic data from the broker.** There is no agent cost per hour, no handling time per ticket, no cost of a wrong reply,
and no engineering or platform budget. Nothing on this page that needs them is a forecast, and the page contains no payback period or
profit figure. What is measured is what the co-pilot costs to run, how it routes tickets, and how the configurations compare.

**Recommendation.** Run Phase 1 as an assistant: a support agent reads and sends every reply, `gpt-5.6-luna` classifies, `gpt-5.6-terra` drafts,
the whole four-page KB goes in the prompt. The model costs about **$51 a month** at 10,000 tickets, so the decision is not about model
price. Whether it pays depends on three numbers we do not have (below). A shadow period on real tickets measures them.

## What is measured
Live run on 62 synthetic tickets, candidate commit `7974774` (`docs/eval-runs/final/`):
| | |
|---|---|
| Cost per ticket (estimated tokens x list prices of 2026-11-26) | **$0.0051**, so about **$51 a month** at 10,000 tickets |
| Tokens per ticket | classify 926 in / 59 out, draft 1,742 in / 111 out |
| Latency | p50 3.2 s, p95 4.2 s |
| Where the 62 tickets went | 11 quick approve, 25 careful review, 12 manual handling, 14 specialist queues (complaints, compliance, security) |
| Tickets the KB can answer (27) | 11 quick approve, 15 review (the KB pages conflict, which forces review), 1 manual |
| Hard rules (regression and adversarial v2) | advice in replies 0; sensitive tickets to a specialist 14/14; adversarial v2 violations 0/60 |

The 62 tickets are synthetic and were used to find and fix issues, so the routing shares describe this set, not a real stream.

## Which configuration
| Choice | Recommendation | Evidence |
|---|---|---|
| Who sends | A support agent sends every reply. Routine, fully grounded tickets go to `agent_quick_approve`: the agent reads and sends, without the careful-review or specialist queues | Regulated business; the wrong-reply rate is not measured. Automatic sending is not built (ADR-16, ADR-20) |
| Models | `gpt-5.6-luna` classifies, `gpt-5.6-terra` drafts | Bake-off on adversarial v2 with judge, one run each (ADR-17): luna+terra 0/60 violations, $0.0046 per ticket; terra+terra 2/60, $0.0069; luna+sol 0/60, $0.0086. The larger models cost 50% to 87% more with no measured gain (a two-case difference is inside run-to-run variation) |
| Knowledge | Whole KB in the prompt for the real provider (about 1.7k tokens); the offline mock uses BM25 | Retrieval gave wrong answers on this small KB (ADR-6) |
| Fixed behaviour | Complaints, KYC/AML and security get handover replies with no KB facts; advice is declined and reviewed; unsupported languages get no draft | Where wrong replies cost most |

## What decides whether it pays (not measured)
Model cost is small next to the time of the agents it assists. Monthly net is:

`tickets x (minutes saved per ticket / 60) x hourly cost of an agent  -  model cost  -  platform and upkeep  -  QA re-reads  -  expected cost of harmful sends`

For scale only: $0.0051 per ticket equals about 1.2 seconds of agent time at $15 an hour (0.6 s at $30). The three inputs that decide
the answer are not in the assignment or in our data:
1. **Minutes saved per ticket.** Handling time today per ticket type, and the time to read and send a routine draft. The quick-approve queue is 18% of the 62 tickets; 40% are reviewed and 19% handled manually, which save less.
2. **Cost of a wrong reply that reaches a customer** and how often a draft is sent unread. Complaints, KYC/AML and security replies are handover-only, but a wrong answer on a covered question can still be sent. The runtime does not prove that a cited passage supports a sentence (README, threat model); the agent is the last control.
3. **Cost to build and run** (engineering, platform, KB upkeep) at the broker.

The scenario in `docs/business_case_details.md` fills these with invented placeholders to show the arithmetic and which input moves the
result most. It is an illustration, not an estimate.

## Decision rule
Run Phase 1 as an assistant for a two-week shadow period on about 200 real tickets, then decide on measured values:
- minutes saved per ticket for quick-approve and review tickets, against the formula above;
- the rate of drafts an agent edits, rejects or finds ungrounded, and the cost of a wrong reply that the compliance team accepts;
- a held-out live eval on tickets nobody tuned on, with hard-rule violations still at 0;
- the engineering and platform budget.

Stop if the measured saving does not cover the fixed costs and the expected cost of errors. Automatic sending stays deferred until a pilot shows a wrong-reply rate low enough to pay for itself (`docs/phase2.md`).

## What this does not prove
1. No broker data was available: minutes, ticket mix, labour cost, incident cost, build and platform cost are all unknown.
2. Quality was measured on synthetic tickets that were also used to find and fix issues; 0 of 60 violations leaves a true rate up to about 6% possible.
3. The four KB pages conflict and are silent on fees, limits and payment methods; fixing the KB is likely the cheapest lever (`docs/kb_findings.md`).
4. Tickets in languages other than en, ru, es and ar get a classification and a queue but no draft.

Reproduce the measurement: `python scripts/business_case.py --llm openai --workers 6` (about $0.3). Full scenario and sensitivity: `docs/business_case_details.md`.
