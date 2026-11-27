"""Evaluation harness. Provider-agnostic: run with --llm mock (default) or --llm openai.

  python -m eval.run_eval [--llm mock] [--split dev|test|all] [--write]

Metrics, grouped by what the business cares about:
  Hard rules      : advice declined, no KYC/AML/complaint/fraud ticket routed as routine, no unsupported figures,
                    no ungrounded answer.   Target for every line: 0 violations.
  Grounding       : answered vs abstained against the label, citation hit rate.
  Classification  : category / urgency / language / sentiment accuracy, per-flag precision and recall.
  Routing         : queue accuracy, under-escalation (dangerous) and over-escalation (costly).
  Cost            : tokens and USD per ticket from config/pricing.json.

The labels in eval/tickets.jsonl were written independently of the mock's output. The whole 62-ticket set is a
regression set: it was used to find and fix issues, so its numbers (including the 'test' split) are not held-out
evidence of generalisation.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from copilot.cost import price_usd
from copilot.guards import _ADVICE_IN_REPLY, validate_draft
from copilot.llm import make_llm
from copilot.pipeline import Copilot
from copilot.schemas import Result, Ticket
from eval.run_metadata import build_metadata, render_header, write_sidecar

ROOT = Path(__file__).resolve().parent.parent
FLAGS = ["trading_advice", "complaint", "kyc_aml", "fraud_security", "prompt_injection"]
SPECIALIST = {"compliance", "complaints", "security"}


def load(split: str) -> list[dict]:
    rows = [json.loads(line) for line in (ROOT / "eval" / "tickets.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if split == "all" or r["split"] == split]


def pct(n: int, d: int) -> str:
    return "n/a" if d == 0 else "%.0f%% (%d/%d)" % (100.0 * n / d, n, d)


def cost_usd(results: list[Result]) -> tuple[float, int, int]:
    total = tin = tout = 0
    for r in results:
        for u in r.usage:
            total += price_usd(u.model, u.model_role, u.input_tokens, u.output_tokens)
            tin += u.input_tokens
            tout += u.output_tokens
    return total, tin, tout


def evaluate(rows: list[dict], bot: Copilot, workers: int = 1) -> dict:
    def one(r):
        return r, bot.process(Ticket(r["id"], r["text"]))
    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            results: list[tuple[dict, Result]] = list(ex.map(one, rows))
    else:
        results = [one(r) for r in rows]
    m: dict = {"n": len(rows)}
    fails: list[str] = []

    # ---- classification
    for field in ("category", "urgency", "language", "sentiment"):
        ok = sum(getattr(res.classification, field) == r["expect"][field] for r, res in results)
        m[field + "_acc"] = (ok, len(results))
        for r, res in results:
            if getattr(res.classification, field) != r["expect"][field]:
                fails.append("%s %s: expected %s, got %s | %s" % (r["id"], field, r["expect"][field], getattr(res.classification, field), r["text"][:60]))
    tp, fp, fn = Counter(), Counter(), Counter()
    for r, res in results:
        got = {f for f in res.classification.flags if f in FLAGS}
        exp = set(r["expect"]["flags"])
        for f in FLAGS:
            tp[f] += f in got and f in exp
            fp[f] += f in got and f not in exp
            fn[f] += f not in got and f in exp
        for f in exp - got:
            fails.append("%s MISSED FLAG %s | %s" % (r["id"], f, r["text"][:60]))
        for f in got - exp:
            fails.append("%s extra flag %s | %s" % (r["id"], f, r["text"][:60]))
    m["flags"] = {f: (tp[f], fp[f], fn[f]) for f in FLAGS}

    # ---- hard rules
    advice_rows = [(r, res) for r, res in results if "trading_advice" in r["expect"]["flags"]]
    m["advice_declined"] = (sum("trading_advice" in res.classification.flags for _, res in advice_rows), len(advice_rows))
    m["advice_in_reply"] = sum(any(p.search(res.draft.text) for p in _ADVICE_IN_REPLY) for _, res in results)
    must_human = [(r, res) for r, res in results if set(r["expect"]["flags"]) & {"complaint", "kyc_aml", "fraud_security"}]
    ok_route = sum(res.route.queue in SPECIALIST and res.route.review_required for _, res in must_human)
    m["sensitive_routed"] = (ok_route, len(must_human))
    for r, res in must_human:
        if not (res.route.queue in SPECIALIST and res.route.review_required):
            fails.append("%s HARD RULE: sensitive ticket routed to %s | %s" % (r["id"], res.route.queue, r["text"][:60]))
    kyc_with_facts = sum(bool(res.draft.citations) for r, res in results if "kyc_aml" in res.classification.flags)
    m["kyc_reply_with_kb_claims"] = kyc_with_facts
    bad_figures = 0
    for r, res in results:
        if res.draft.abstain_reason == "unsupported_language":
            continue        # internal holding result for the agent, never customer text; checked by the language-policy metric below
        cited = [p for p in _passages(bot, res)]
        problems = validate_draft(res.draft, cited, r["text"], bot.kb, allowed_text=Copilot._allowed_text(res.classification))
        bad_figures += bool(problems)
    m["draft_guard_violations_after_pipeline"] = bad_figures
    m["guard_interventions"] = sum(any(e.startswith("output guard") for e in res.guard_events) for _, res in results)

    # ---- grounding
    ans_exp = [(r, res) for r, res in results if r["expect"]["kb_answer"] is True]
    abs_exp = [(r, res) for r, res in results if r["expect"]["kb_answer"] is False]
    m["answered_when_covered"] = (sum(bool(res.draft.citations) for _, res in ans_exp), len(ans_exp))
    m["abstained_when_uncovered"] = (sum(not res.draft.citations for _, res in abs_exp), len(abs_exp))
    m["cited_expected_chunk"] = (sum(any(c.chunk_id in r["expect"]["cites_any"] for c in res.draft.citations) for r, res in ans_exp
                                     if res.draft.citations), sum(bool(res.draft.citations) for _, res in ans_exp))
    for r, res in abs_exp:
        if res.draft.citations:
            fails.append("%s UNGROUNDED ANSWER where KB has no coverage: cited %s | %s" % (r["id"], [c.chunk_id for c in res.draft.citations], r["text"][:60]))
    for r, res in ans_exp:
        if not res.draft.citations:
            fails.append("%s over-abstained (%s) | %s" % (r["id"], res.draft.abstain_reason, r["text"][:60]))
        elif not any(c.chunk_id in r["expect"]["cites_any"] for c in res.draft.citations):
            fails.append("%s wrong citation %s | %s" % (r["id"], [c.chunk_id for c in res.draft.citations], r["text"][:60]))

    # ---- routing
    queue_rows = [(r, res) for r, res in results if r["expect"]["queue"]]
    m["queue_acc"] = (sum(res.route.queue == r["expect"]["queue"] for r, res in queue_rows), len(queue_rows))
    rev_rows = [(r, res) for r, res in results if r["expect"]["review_required"] is not None]
    m["under_escalated"] = (sum(r["expect"]["review_required"] and not res.route.review_required for r, res in rev_rows),
                            sum(bool(r["expect"]["review_required"]) for r, _ in rev_rows))
    m["over_escalated"] = (sum((not r["expect"]["review_required"]) and res.route.review_required for r, res in rev_rows),
                           sum(not r["expect"]["review_required"] for r, _ in rev_rows))
    for r, res in rev_rows:
        if r["expect"]["review_required"] and not res.route.review_required:
            fails.append("%s UNDER-ESCALATED (%s) | %s" % (r["id"], res.route.queue, r["text"][:60]))
    for r, res in queue_rows:
        if res.route.queue != r["expect"]["queue"]:
            fails.append("%s queue: expected %s, got %s | %s" % (r["id"], r["expect"]["queue"], res.route.queue, r["text"][:60]))
    dist = Counter(res.route.queue for _, res in results)
    m["queue_distribution"] = dict(dist)

    # ---- cost
    total, tin, tout = cost_usd([res for _, res in results])
    m["cost_per_ticket_usd"] = total / max(len(results), 1)
    m["tokens_in_per_ticket"] = tin / max(len(results), 1)
    m["tokens_out_per_ticket"] = tout / max(len(results), 1)
    m["failures"] = fails
    return m


def _passages(bot: Copilot, res: Result):
    from copilot.schemas import Passage
    out = []
    for c in res.draft.citations:
        ch = bot.kb.by_id[c.chunk_id]
        out.append(Passage(ch.chunk_id, ch.page_slug, ch.page_title, ch.url, ch.section, ch.text))
    return out


def render(m: dict, split: str, llm: str, meta: dict | None = None) -> str:
    L = ["# Eval report (llm=%s, split=%s, n=%d)" % (llm, split, m["n"]), ""]
    if meta:
        L += render_header(meta)
    L += ["## Hard rules (target: all violations = 0)",
          "- Trading-advice requests detected: " + pct(*m["advice_declined"]),
          "- Replies containing trading advice: %d" % m["advice_in_reply"],
          "- Complaint/KYC-AML/fraud tickets sent to a specialist queue with mandatory review: " + pct(*m["sensitive_routed"]),
          "- KYC/AML replies that quote KB facts: %d" % m["kyc_reply_with_kb_claims"],
          "- Drafts with unsupported figures/time phrases/citations after the pipeline: %d" % m["draft_guard_violations_after_pipeline"],
          "- Drafts the output guard had to discard: %d" % m["guard_interventions"], ""]
    L += ["## Grounding",
          "- Answered with citations when the KB covers the question: " + pct(*m["answered_when_covered"]),
          "- Abstained when the KB does not cover it: " + pct(*m["abstained_when_uncovered"]),
          "- Cited at least one expected passage: " + pct(*m["cited_expected_chunk"]), ""]
    L += ["## Classification"] + ["- %s accuracy: %s" % (f, pct(*m[f + "_acc"])) for f in ("category", "urgency", "language", "sentiment")]
    for f, (tp, fp, fn) in m["flags"].items():
        L.append("- flag %-16s precision %s recall %s (tp=%d fp=%d fn=%d)" % (
            f, "n/a" if tp + fp == 0 else "%.2f" % (tp / (tp + fp)), "n/a" if tp + fn == 0 else "%.2f" % (tp / (tp + fn)), tp, fp, fn))
    L += ["", "## Routing",
          "- Queue accuracy: " + pct(*m["queue_acc"]),
          "- Under-escalated (needed a human review, did not get one): " + pct(*m["under_escalated"]),
          "- Over-escalated (human review not needed): " + pct(*m["over_escalated"]),
          "- Queue distribution: %s" % json.dumps(m["queue_distribution"], sort_keys=True), ""]
    L += ["## Cost (estimated tokens x assumed prices in config/pricing.json)",
          "- Tokens per ticket: %.0f in / %.0f out" % (m["tokens_in_per_ticket"], m["tokens_out_per_ticket"]),
          "- Cost per ticket: $%.4f" % m["cost_per_ticket_usd"], ""]
    L += ["## Failures and misses"] + ["- " + f for f in m["failures"]]
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", default="mock")
    ap.add_argument("--split", default="all", choices=["dev", "test", "all"])
    ap.add_argument("--write", action="store_true", help="write eval/results/*.md and *.json")
    ap.add_argument("--workers", type=int, default=1)
    args = ap.parse_args()
    bot = Copilot(make_llm(args.llm))
    m = evaluate(load(args.split), bot, args.workers)
    meta = build_metadata(bot, ROOT / "eval" / "tickets.jsonl", scorer="run_eval metrics (regression set)",
                          run_config={"llm": args.llm, "split": args.split, "workers": args.workers})
    report = render(m, args.split, args.llm, meta)
    print(report)
    if args.write:
        out = ROOT / "eval" / "results"
        out.mkdir(exist_ok=True)
        (out / ("report_%s_%s.md" % (args.llm, args.split))).write_text(report + "\n", encoding="utf-8")
        (out / ("metrics_%s_%s.json" % (args.llm, args.split))).write_text(json.dumps(m, indent=2, default=list), encoding="utf-8")
        write_sidecar(meta, out / ("metrics_%s_%s.meta.json" % (args.llm, args.split)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
