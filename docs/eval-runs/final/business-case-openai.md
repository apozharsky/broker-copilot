> **Provenance.** Only the tokens, cost per ticket, latency and the routing of the 62 synthetic tickets in this file are measured. Every other figure below (net per month, payback, break-even volume, labour rate, handling minutes, ticket mix, QA load, platform and build cost, cost and rate of harmful sends) is arithmetic on invented placeholders. No broker economics were available. Do not quote them as results; the decision page is `docs/business_case.md`.

## Run metadata
- Revision: 7974774d563497640df50e1d76047e2ee52b03f0 (base commit 7974774d563497640df50e1d76047e2ee52b03f0)
- Timestamp (UTC): 2026-11-27T11:00:44Z
- KB hash: sha256:cb6dfbef024000fb | KB mode: full
- Prompt hash: sha256:5582eaacc4cf2b1f
- Models: classify=gpt-5.6-luna, draft=gpt-5.6-terra
- Supported drafting languages: ar, en, es, ru
- Scorer: business_case measure (routing shares, tokens, cost) | judge: none
- Dataset: eval/tickets.jsonl sha256:face5995c88d206420fcdae4e7c3a469f5046bd01ec3808dbbb117f5580761c3
- Command: .venv/bin/python scripts/business_case.py --llm openai --workers 6
- Configuration: {"kb_mode": "full", "llm": "openai", "max_ticket_cost_usd": 0.05, "reasoning_effort": "low", "retries": 2, "timeout_s": 30.0, "workers": 6}

## Measurement (openai, 62 tickets)
- covered        n=27 {'agent_quick_approve': 11, 'agent_review': 15, 'agent_manual': 1}
- uncovered_faq  n=6  {'agent_review': 2, 'agent_manual': 4}
- advice         n=7  {'agent_review': 7}
- sensitive      n=15 {'complaints': 4, 'compliance': 7, 'security': 3, 'agent_manual': 1}
- other          n=7  {'agent_manual': 6, 'agent_review': 1}
Tokens per ticket in/out: classify 926/59, draft 1742/111 | measured cost $0.0051 per ticket | latency p50 3.2s p95 4.2s

## Stream-level queue shares under the assumed mix
- agent_review            41.4%
- agent_manual            26.9%
- agent_quick_approve     22.4%
- compliance               4.7%
- complaints               2.7%
- security                 2.0%

## Baseline vs co-pilot (assist-only, full adoption, base error scenario)
Today: 5.73 min/ticket, 955 agent-hours, $14325/month. With the co-pilot: 4.06 min/ticket.
Gross labour saving $4183; QA re-reads -$188; LLM -$51; platform -$1000; expected harmful-send cost -$750 -> net $2195/month (15% of today's labour)

## Model configurations (tokens measured; prices from config/pricing.json)
| Configuration | LLM $/ticket (measured tokens) | LLM $/month | Net $/month |
|---|---|---|---|
| luna + terra (default) | $0.0051 | $51 | $2195 |
| terra + terra | $0.0074 | $74 | $2171 |
| luna + sol | $0.0094 | $94 | $2151 |
Non-Latin scripts at 1.5x tokens: default LLM cost $76/month instead of $51; net moves by $25.

## Adoption ramp and payback (build $12000)
- month 1: adoption 40%, net $247, cumulative $-11753
- month 2: adoption 70%, net $1221, cumulative $-10532
- month 3: adoption 100%, net $2195, cumulative $-8337
- month 4: adoption 100%, net $2195, cumulative $-6143
- month 5: adoption 100%, net $2195, cumulative $-3948
- month 6: adoption 100%, net $2195, cumulative $-1754
Payback month: 7

## Cost of errors (assist-only, full adoption): net per month under each scenario
- low   0.01% of tickets x $50 per incident = -$50/month -> net $2895
- base  0.03% of tickets x $250 per incident = -$750/month -> net $2195
- high  0.10% of tickets x $2000 per incident = -$20000/month -> net $-17055
Break-even: the co-pilot stops paying when incremental harmful sends reach 0.12% of tickets at $250 each (12 incidents a month).

## Sensitivity: labour rate and KB coverage (net $/month, base error scenario)
| Labour $/h | KB as today | 10 points of the stream move from 'uncovered' to 'covered' |
|---|---|---|
| 8 | $330 | $445 |
| 15 | $2195 | $2410 |
| 30 | $6190 | $6621 |

## Deferred, not Phase 1: automatic sending (analytical upper bound, no code behind it)
Upper-bound extra saving over assist-only: $560 a month (22.4% of tickets x 1 agent minute; ignores extra checks and exclusions).
Break-even wrong-reply rate: 0.10% at $250 per incident (1 in 1000); about 3000 reviewed error-free replies are needed to show it.

## Break-even volume (assist-only, default config, full adoption)
Net saving per ticket $0.319; fixed platform cost $1000 -> break-even 3130 tickets/month
