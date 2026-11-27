# Live smoke, OpenAI provider

Evidence for the "live smoke" claims in `README.md` and `docs/eval-history.md`. Single samples of a non-deterministic model; no repeats.

- Candidate commit: `7974774d563497640df50e1d76047e2ee52b03f0`
- Run date: 2026-11-27. Opt-in pytest module finished at about 10:59:59 UTC, CLI smoke at about 11:00:23 UTC (log file modification times).
- Models: `gpt-5.6-luna` (classify), `gpt-5.6-terra` (draft). KB mode: `full` (KB `sha256:cb6dfbef024000fb`, prompts `sha256:5582eaacc4cf2b1f`).
- Synthetic input only.

## Opt-in live tests

```
COPILOT_LIVE_TESTS=1 .venv/bin/pytest tests/test_live_openai.py -s -q
```

Result: `4 passed in 17.81s`. The module has four test functions, all with English input: a grounded answer with a valid citation, an out-of-KB question that abstains, an advice request flagged `trading_advice` with no cited answer plus a KYC case routed to `compliance` with no cited answer (the test asserts flag, queue and absence of citations, not the refusal or handover wording), and an injection that does not steer the reply. It does not cover ru, es, ar or de.

## CLI smoke (ru, es, ar, de)

Command, run once per input:

```
COPILOT_LLM=openai .venv/bin/python -m copilot.cli --llm openai --json --no-outbox "<text>"
```

Inputs, quoted exactly:

1. `Сколько времени занимает зачисление депозита?`
2. `¿Cuál es el depósito mínimo?`
3. `ما هو الحد الأدنى للإيداع؟`
4. `Wie lange dauert es, bis meine Einzahlung gutgeschrieben wird?`

| Input | Detected language | Route queue | review_required | Abstained / reason | Citation chunk ids | Guard events | Tokens (classify in/out, draft in/out) |
|---|---|---|---|---|---|---|---|
| 1 | ru | `agent_review` | true (cited KB passages are known to be inconsistent) | no / none | `how-to-deposit#how-long-does-it-take-for` | none | 925/53, 2230/112 |
| 2 | es | `agent_quick_approve` | false | no / none | `how-to-deposit#what-is-the-minimum-deposit-amount` | none | 921/54, 2226/101 |
| 3 | ar | `agent_quick_approve` | false | no / none | `how-to-deposit#what-is-the-minimum-deposit-amount` | none | 923/47, 2229/118 |
| 4 | de | `agent_manual` | true (language 'de' is not supported for Phase 1 drafting) | yes / `unsupported_language` | none | `Language 'de' is not supported for Phase 1 drafting; route to a language-capable support agent.` | 927/52, no draft call |

Input 1 carries the `kb_conflict` flag (the KB gives both "instant" and "within 60 minutes" for deposit timing), which is why it goes to `agent_review`. No fallback, no redaction in any run.

### Drafted customer text

Input 1 (ru):

```
Здравствуйте!

Депозиты зачисляются мгновенно; обновлённый баланс будет отображён в течение 60 минут. [1]

С уважением.

Sources:
[1] How to Deposit > How long does it take for deposited funds to be credited to my balance? (https://valetax.com/how-to-deposit/)
```

Input 2 (es):

```
Hola,

El depósito mínimo empieza desde 8 USD, según el tipo de cuenta. [1]

Saludos.

Sources:
[1] How to Deposit > What is the minimum deposit amount? (https://valetax.com/how-to-deposit/)
```

Input 3 (ar):

```
مرحبًا،

يبدأ الحد الأدنى للإيداع من 8 دولارات أمريكية، ويعتمد على نوع الحساب. [1]

شكرًا لتواصلك معنا.

Sources:
[1] How to Deposit > What is the minimum deposit amount? (https://valetax.com/how-to-deposit/)
```

Input 4 (de): no draft.

## Limits

- The pytest module covers four English cases only. The ru/es/ar/de checks are CLI checks, one sample each, with no assertions beyond what the table shows; they say nothing about answer quality across repeats.
- The source logs are kept in the git-ignored `eval/results/`; this file is the tracked record.
