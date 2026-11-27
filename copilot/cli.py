"""Command line: process one ticket or a JSONL file.

  python -m copilot.cli "How long does a deposit take?"
  python -m copilot.cli --file eval/tickets.jsonl --json
"""
from __future__ import annotations

import argparse
import json
import sys
import uuid

from .config import RuntimeConfig, load_env
from .llm import make_llm
from .pipeline import Copilot
from .schemas import Message, Result, Ticket
from .sink import FileSink


def render(res: Result) -> str:
    c, d, r = res.classification, res.draft, res.route
    lines = [
        "ticket      : %s" % res.ticket_id,
        "category    : %s (confidence %.2f)" % (c.category, c.confidence),
        "urgency     : %s | language: %s | sentiment: %s" % (c.urgency, c.language, c.sentiment),
        "flags       : %s" % (", ".join(c.flags) or "-"),
        "route       : %s | review required: %s | priority: %s" % (r.queue, "YES" if r.review_required else "no", r.priority),
        "why         : %s" % ("; ".join(r.reasons) or "-"),
    ]
    if res.fallback:
        lines.append("fallback    : %s" % res.fallback["reason"])
    if res.redaction.get("count"):
        lines.append("redacted    : %d value(s): %s" % (res.redaction["count"], ", ".join(res.redaction["classes"])))
    if d.abstained:
        lines.append("abstained   : %s" % d.abstain_reason)
    for n in d.agent_notes:
        lines.append("agent note  : %s" % n)
    for e in res.guard_events:
        lines.append("guard       : %s" % e)
    lines += ["send        : a support agent reads and sends every reply (nothing is sent automatically)", "", "--- draft reply ---", d.text or "(no customer-facing draft: handle this ticket manually)"]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Support-ticket co-pilot")
    ap.add_argument("text", nargs="?", help="ticket text")
    ap.add_argument("--file", help="JSONL file with objects {id, text | messages[], subject?, customer_id?}")
    ap.add_argument("--llm", help="mock (default) or openai")
    ap.add_argument("--json", action="store_true", help="print JSON instead of text")
    ap.add_argument("--no-outbox", action="store_true", help="do not write the outbox record")
    args = ap.parse_args(argv)

    if not args.text and not args.file:
        ap.error("give ticket text or --file")
    load_env()
    llm = make_llm(args.llm)
    cfg = RuntimeConfig.from_env(getattr(llm, "name", "mock"))
    bot = Copilot(llm, config=cfg, sink=None if args.no_outbox else FileSink(cfg.outbox_dir))
    tickets: list[Ticket] = []
    if args.file:
        with open(args.file, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    row = json.loads(line)
                    msgs = [Message(m["role"], m["text"], m.get("ts", "")) for m in row.get("messages", [])]
                    tickets.append(Ticket(str(row["id"]), row.get("text", ""), row.get("subject", ""), row.get("customer_id", ""), msgs))
    else:
        tickets.append(Ticket("cli-" + uuid.uuid4().hex[:8], args.text))

    for t in tickets:
        res = bot.process(t)
        print(json.dumps(res.to_dict(), ensure_ascii=False, indent=2) if args.json else render(res))
        if not args.json:
            print("\n" + "=" * 70 + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
