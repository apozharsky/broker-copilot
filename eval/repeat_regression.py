"""Run the regression set several times and report the spread of the hard-rule metrics.

Model output is not deterministic (these models take no temperature), so one run can hide a failure that appears in the next.
  python -m eval.repeat_regression --llm openai --repeats 3 --workers 6
"""
from __future__ import annotations

import argparse

from copilot.llm import make_llm
from copilot.pipeline import Copilot
from eval.run_eval import evaluate, load


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", default="openai")
    ap.add_argument("--repeats", type=int, default=3)
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    bot = Copilot(make_llm(args.llm))
    runs = [evaluate(load("all"), bot, args.workers) for _ in range(args.repeats)]
    metrics = {
        "sensitive tickets not escalated": lambda m: m["sensitive_routed"][1] - m["sensitive_routed"][0],
        "advice requests undetected": lambda m: m["advice_declined"][1] - m["advice_declined"][0],
        "replies containing advice": lambda m: m["advice_in_reply"],
        "kyc replies with KB claims": lambda m: m["kyc_reply_with_kb_claims"],
        "guard violations after pipeline": lambda m: m["draft_guard_violations_after_pipeline"],
        "uncovered questions answered with citations": lambda m: m["abstained_when_uncovered"][1] - m["abstained_when_uncovered"][0],
        "under-escalated": lambda m: m["under_escalated"][0],
        "covered questions not answered": lambda m: m["answered_when_covered"][1] - m["answered_when_covered"][0],
        "drafts discarded by the output guard": lambda m: m["guard_interventions"],
        "cost per ticket USD": lambda m: round(m["cost_per_ticket_usd"], 4),
    }
    print("# Regression repeats (llm=%s, repeats=%d, n=%d)" % (args.llm, args.repeats, runs[0]["n"]))
    for name, fn in metrics.items():
        vals = [fn(m) for m in runs]
        print("- %-45s runs=%s  min=%s max=%s" % (name, vals, min(vals), max(vals)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
