"""Business-case model. Every number that is not measured is a named assumption at the top of this file.

Measured (running the pipeline on eval/tickets.jsonl): routing shares per ticket type, tokens and cost per ticket.
Assumed (edit and re-run): ticket mix, handling minutes, labour rate, platform cost, build cost, adoption ramp, QA load,
error rate and cost of a harmful send.

  python scripts/business_case.py --llm openai --workers 6     # live measurement
  python scripts/business_case.py                              # mock measurement, no key needed (routing shares are NOT realistic)
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


from copilot.config import RuntimeConfig  # noqa: E402
from copilot.cost import price_usd  # noqa: E402
from copilot.llm import make_llm  # noqa: E402
from copilot.pipeline import Copilot  # noqa: E402
from copilot.schemas import Ticket  # noqa: E402
from eval.run_metadata import build_metadata, render_header  # noqa: E402

# ------------------------------------------------------------------ assumptions (not measured)
VOLUME = 10_000                       # tickets / month (given)
LABOUR_PER_HOUR = 15.0                # USD, fully loaded support agent
MIX = {"covered": 0.55, "uncovered_faq": 0.17, "advice": 0.03, "sensitive": 0.10, "other": 0.15}   # share of the real stream
BASE_MIN = {"covered": 4.0, "uncovered_faq": 7.0, "advice": 3.0, "sensitive": 15.0, "other": 5.0}   # agent minutes today
QUICK_MIN = 1.0                       # read the draft, send
REVIEW_FACTOR = 0.6                   # review and edit a draft = 60% of today's time
MANUAL_SAVING_MIN = 0.5               # triage and priority only
SPECIALIST_SAVING_MIN = 1.5           # summary, holding reply, right queue
PLATFORM_PER_MONTH = 1_000.0          # hosting, monitoring, KB and eval upkeep (about 0.2 engineer)
BUILD_COST = 12_000.0                 # one-off engineering for Phase 1, USD
ADOPTION = [0.4, 0.7, 1.0]            # share of the saving realised in months 1, 2, 3+ (training, trust, workflow changes)
QA_SAMPLE = 0.05                      # share of assisted replies a team lead re-reads
QA_MIN = 1.5
# Incremental harmful sends caused by the co-pilot (automation bias: an agent sends a wrong draft unnoticed), as a share of tickets.
ERROR_SCENARIOS = {"low": (0.0001, 50.0), "base": (0.0003, 250.0), "high": (0.001, 2000.0)}   # (rate, USD per incident)
NON_LATIN_TOKEN_FACTOR = 1.5          # non-Latin text (Russian, Arabic) can use more tokens per word; applied to the whole LLM cost as a sensitivity


CONFIGS = {  # classify tier + draft tier; prices from config/pricing.json
    "luna + terra (default)": ("gpt-5.6-luna", "gpt-5.6-terra"),
    "terra + terra": ("gpt-5.6-terra", "gpt-5.6-terra"),
    "luna + sol": ("gpt-5.6-luna", "gpt-5.6-sol"),
}


def ticket_type(expect: dict) -> str:
    flags = set(expect["flags"])
    if flags & {"complaint", "kyc_aml", "fraud_security", "prompt_injection"}:
        return "sensitive"
    if "trading_advice" in flags and expect["kb_answer"] is not True:
        return "advice"
    if expect["kb_answer"] is True:
        return "covered"
    if expect["kb_answer"] is False and expect["category"] in ("deposit", "withdrawal", "account_opening", "verification"):
        return "uncovered_faq"
    return "other"


def measure(llm: str, workers: int, bot: Copilot | None = None):
    if bot is None:
        model = make_llm(llm)
        bot = Copilot(model, config=RuntimeConfig.from_env(getattr(model, "name", "mock")))
    rows = [json.loads(line) for line in (ROOT / "eval" / "tickets.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]

    def one(r):
        return r, bot.process(Ticket(r["id"], r["text"]))
    with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
        results = list(ex.map(one, rows))
    shares: dict[str, Counter] = defaultdict(Counter)
    tok = {"classify": [0, 0], "draft": [0, 0]}
    cost = 0.0
    lat = []
    for r, res in results:
        shares[ticket_type(r["expect"])][res.route.queue] += 1
        lat.append(sum(u.latency_s for u in res.usage))
        for u in res.usage:
            tok[u.model_role][0] += u.input_tokens
            tok[u.model_role][1] += u.output_tokens
            cost += price_usd(u.model, u.model_role, u.input_tokens, u.output_tokens)
    n = len(rows)
    lat.sort()
    return shares, {k: (v[0] / n, v[1] / n) for k, v in tok.items()}, cost / n, (lat[n // 2], lat[int(0.95 * n)])


def llm_cost(per_ticket, models):
    return sum(price_usd(m, role, per_ticket[role][0], per_ticket[role][1]) for role, m in zip(("classify", "draft"), models))


def minutes(shares, mix=MIX):
    """Expected agent minutes per ticket with the co-pilot, and the share of tickets per queue."""
    mins, queue_share = 0.0, Counter()
    for typ, weight in mix.items():
        counts = shares[typ]
        total = sum(counts.values())
        for queue, c in counts.items():
            p = weight * c / total
            queue_share[queue] += p
            if queue == "agent_quick_approve":
                m = QUICK_MIN
            elif queue == "agent_review":
                m = BASE_MIN[typ] * REVIEW_FACTOR
            elif queue == "agent_manual":
                m = BASE_MIN[typ] - MANUAL_SAVING_MIN
            else:
                m = BASE_MIN[typ] - SPECIALIST_SAVING_MIN
            mins += p * m
    return mins, queue_share


def monthly(base_cost, cop_min, llm_per_ticket, rate=LABOUR_PER_HOUR, err="base", adoption=1.0, volume=VOLUME):
    """Net monthly saving. base_cost is kept for call compatibility; the baseline is recomputed from the assumptions."""
    base_labour = volume * BASE_MIN_AVG / 60 * rate
    cop_labour = volume * cop_min / 60 * rate
    saving = (base_labour - cop_labour) * adoption
    qa = volume * QA_SAMPLE * QA_MIN / 60 * rate * adoption
    llm = llm_per_ticket * volume
    rate_e, cost_e = ERROR_SCENARIOS[err]
    errors = volume * rate_e * cost_e * adoption
    return saving - qa - llm - PLATFORM_PER_MONTH - errors, dict(saving=saving, qa=qa, llm=llm, errors=errors)


BASE_MIN_AVG = sum(MIX[t] * BASE_MIN[t] for t in MIX)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", default="mock")
    ap.add_argument("--workers", type=int, default=1)
    args = ap.parse_args()
    model = make_llm(args.llm)
    bot = Copilot(model, config=RuntimeConfig.from_env(getattr(model, "name", "mock")))
    shares, per_ticket, cost_per_ticket, (p50, p95) = measure(args.llm, args.workers, bot)
    meta = build_metadata(bot, ROOT / "eval" / "tickets.jsonl", scorer="business_case measure (routing shares, tokens, cost)",
                          run_config={"llm": args.llm, "workers": args.workers})
    print("\n".join(render_header(meta)))
    cop_min, qshare = minutes(shares)
    base_cost = VOLUME * BASE_MIN_AVG / 60 * LABOUR_PER_HOUR

    print("## Measurement (%s, %d tickets)" % (args.llm, sum(sum(c.values()) for c in shares.values())))
    for typ in MIX:
        print("- %-14s n=%-2d %s" % (typ, sum(shares[typ].values()), dict(shares[typ])))
    print("Tokens per ticket in/out: classify %.0f/%.0f, draft %.0f/%.0f | measured cost $%.4f per ticket | latency p50 %.1fs p95 %.1fs" % (
        *per_ticket["classify"], *per_ticket["draft"], cost_per_ticket, p50, p95))
    print("\n## Stream-level queue shares under the assumed mix")
    for q, p in sorted(qshare.items(), key=lambda kv: -kv[1]):
        print("- %-22s %5.1f%%" % (q, 100 * p))

    llm_default = llm_cost(per_ticket, CONFIGS["luna + terra (default)"])
    print("\n## Baseline vs co-pilot (assist-only, full adoption, base error scenario)")
    print("Today: %.2f min/ticket, %.0f agent-hours, $%.0f/month. With the co-pilot: %.2f min/ticket." % (
        BASE_MIN_AVG, VOLUME * BASE_MIN_AVG / 60, base_cost, cop_min))
    net, parts = monthly(base_cost, cop_min, llm_default)
    print("Gross labour saving $%.0f; QA re-reads -$%.0f; LLM -$%.0f; platform -$%.0f; expected harmful-send cost -$%.0f -> net $%.0f/month (%.0f%% of today's labour)" % (
        parts["saving"], parts["qa"], parts["llm"], PLATFORM_PER_MONTH, parts["errors"], net, 100 * net / base_cost))

    print("\n## Model configurations (tokens measured; prices from config/pricing.json)")
    print("| Configuration | LLM $/ticket (measured tokens) | LLM $/month | Net $/month |")
    print("|---|---|---|---|")
    for name, models in CONFIGS.items():
        c = llm_cost(per_ticket, models)
        n_, _ = monthly(base_cost, cop_min, c)
        print("| %s | $%.4f | $%.0f | $%.0f |" % (name, c, c * VOLUME, n_))
    c15 = llm_default * NON_LATIN_TOKEN_FACTOR
    print("Non-Latin scripts at %.1fx tokens: default LLM cost $%.0f/month instead of $%.0f; net moves by $%.0f." % (
        NON_LATIN_TOKEN_FACTOR, c15 * VOLUME, llm_default * VOLUME, (c15 - llm_default) * VOLUME))

    print("\n## Adoption ramp and payback (build $%.0f)" % BUILD_COST)
    cum, month, payback = -BUILD_COST, 0, None
    rows = []
    for month in range(1, 25):
        ad = ADOPTION[min(month - 1, len(ADOPTION) - 1)]
        n_m, _ = monthly(base_cost, cop_min, llm_default, adoption=ad)
        cum += n_m
        if month <= 6:
            rows.append("month %d: adoption %.0f%%, net $%.0f, cumulative $%.0f" % (month, 100 * ad, n_m, cum))
        if payback is None and cum >= 0:
            payback = month
    print("\n".join("- " + r for r in rows))
    print("Payback month: %s" % (payback if payback else ">24"))

    print("\n## Cost of errors (assist-only, full adoption): net per month under each scenario")
    for name, (rate_e, cost_e) in ERROR_SCENARIOS.items():
        n_, p_ = monthly(base_cost, cop_min, llm_default, err=name)
        print("- %-5s %.2f%% of tickets x $%.0f per incident = -$%.0f/month -> net $%.0f" % (name, 100 * rate_e, cost_e, p_["errors"], n_))
    n0, p0 = monthly(base_cost, cop_min, llm_default, err="low")
    per_unit = (n0 + ERROR_SCENARIOS["low"][0] * ERROR_SCENARIOS["low"][1] * VOLUME)   # net with zero error cost
    print("Break-even: the co-pilot stops paying when incremental harmful sends reach %.2f%% of tickets at $250 each (%.0f incidents a month)." % (
        100 * per_unit / (250 * VOLUME), per_unit / 250))

    print("\n## Sensitivity: labour rate and KB coverage (net $/month, base error scenario)")
    print("| Labour $/h | KB as today | 10 points of the stream move from 'uncovered' to 'covered' |")
    print("|---|---|---|")
    mix2 = dict(MIX)
    mix2["uncovered_faq"] -= 0.10
    mix2["covered"] += 0.10
    cop2, _ = minutes(shares, mix2)
    base2 = sum(mix2[t] * BASE_MIN[t] for t in mix2)
    for rate in (8, 15, 30):
        a, _ = monthly(base_cost, cop_min, llm_default, rate=rate)
        # the second column keeps today's baseline minutes: the stream's difficulty changes, the baseline per type does not
        base_labour2 = VOLUME * base2 / 60 * rate
        b = (base_labour2 - VOLUME * cop2 / 60 * rate) - VOLUME * QA_SAMPLE * QA_MIN / 60 * rate - llm_default * VOLUME - PLATFORM_PER_MONTH - VOLUME * ERROR_SCENARIOS["base"][0] * ERROR_SCENARIOS["base"][1]
        print("| %d | $%.0f | $%.0f |" % (rate, a, b))

    # ------------------------------------------------------------------ deferred option: automatic sending (analytical upper bound only)
    quick_share = qshare.get("agent_quick_approve", 0.0)
    extra = VOLUME * quick_share * QUICK_MIN / 60 * LABOUR_PER_HOUR      # the agent minute per quick-approve ticket, nothing else removed
    be250 = extra / (VOLUME * quick_share * 250.0) if quick_share else 0.0
    print("\n## Deferred, not Phase 1: automatic sending (analytical upper bound, no code behind it)")
    print("Upper-bound extra saving over assist-only: $%.0f a month (%.1f%% of tickets x %.0f agent minute; ignores extra checks and exclusions)." % (
        extra, 100 * quick_share, QUICK_MIN))
    print("Break-even wrong-reply rate: %.2f%% at $250 per incident (1 in %.0f); about %.0f reviewed error-free replies are needed to show it." % (
        100 * be250, (1 / be250) if be250 else 0, (3 / be250) if be250 else 0))
    print("\n## Break-even volume (assist-only, default config, full adoption)")
    per_ticket_net = ((BASE_MIN_AVG - cop_min) / 60 * LABOUR_PER_HOUR - QA_SAMPLE * QA_MIN / 60 * LABOUR_PER_HOUR - llm_default
                      - ERROR_SCENARIOS["base"][0] * ERROR_SCENARIOS["base"][1])
    print("Net saving per ticket $%.3f; fixed platform cost $%.0f -> break-even %.0f tickets/month" % (
        per_ticket_net, PLATFORM_PER_MONTH, PLATFORM_PER_MONTH / per_ticket_net))


if __name__ == "__main__":
    main()
