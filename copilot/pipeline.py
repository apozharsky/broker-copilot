"""The co-pilot pipeline.

ticket -> window + PII redaction -> classify (LLM) -> rule flags (union) -> KB context -> draft (LLM)
       -> output guard -> KB-conflict check -> route -> (outbox) -> Result

Failure policy: a provider error, an oversized request or the kill switch never loses or blocks a ticket. The ticket gets a
fallback record in a human queue (docs/integration.md section 5).
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from . import lexicon as lx
from . import prompts as prompts_module
from .config import RuntimeConfig
from .context import build_window
from .errors import ProviderError
from .guards import detect_flags, strip_advice_sentences, validate_draft
from .i18n import T, tr
from .kb import KnowledgeBase, load_issues
from .llm import LLM, make_llm
from .pii import PLACEHOLDER, Redaction, redact
from .router import RouterSettings, decide_route
from .schemas import (FLAG_COMPLAINT, FLAG_CONTEXT_TRUNCATED, FLAG_FRAUD_SECURITY, FLAG_INJECTION, FLAG_KB_CONFLICT,
                      FLAG_KB_GAP, FLAG_KYC_AML, FLAG_TRADING_ADVICE, SUPPORTED_LANGUAGES, Classification, Draft, Message, Passage,
                      Result, Ticket, Usage)
from .sink import TicketSink, build_record

# Passages that touch "what leverage / account type should I choose". They are never used when the ticket
# also contains a trading-advice request, so the reply cannot read like a leverage suggestion.
ADVICE_ADJACENT_CHUNKS = frozenset({
    "how-to-open-an-account#what-leverage-settings-should-i-select",
    "how-to-open-an-account#what-account-type-should-i-open",
})

CATEGORY_PAGE = {
    "deposit": "how-to-deposit", "withdrawal": "how-to-withdraw",
    "account_opening": "how-to-open-an-account", "verification": "how-to-verify-account",
}
RISK_FLAGS = {FLAG_TRADING_ADVICE, FLAG_COMPLAINT, FLAG_KYC_AML, FLAG_FRAUD_SECURITY, FLAG_INJECTION}
_HISTORY_FLAGS = {FLAG_COMPLAINT, FLAG_KYC_AML, FLAG_FRAUD_SECURITY, FLAG_INJECTION}  # advice only counts in the last message


@dataclass
class Settings:
    coverage_min: float = 0.6        # retrieve mode: IDF-weighted share of the question's knowledge terms found in the best passage
    top_score_min: float = 1.0       # retrieve mode: BM25 floor for the best passage
    max_passages: int = 3


class Copilot:
    def __init__(self, llm: LLM | None = None, kb: KnowledgeBase | None = None, settings: Settings | None = None,
                 router_settings: RouterSettings | None = None, config: RuntimeConfig | None = None,
                 sink: TicketSink | None = None):
        self.llm = llm or make_llm()
        self.kb = kb or KnowledgeBase()
        self.settings = settings or Settings()
        self.router_settings = router_settings or RouterSettings()
        kind = getattr(self.llm, "name", "mock")
        self.config = config or RuntimeConfig.from_env(kind)
        if self.config.kb_mode not in ("full", "retrieve"):
            raise ValueError("kb_mode must be 'full' or 'retrieve'")
        if self.config.kb_mode == "full" and kind == "mock":
            raise ValueError("the mock drafter is extractive and needs kb_mode='retrieve'")
        self.sink = sink
        self._issues = {i["id"]: i for i in load_issues()}
        self._versions = self._build_versions()

    # ------------------------------------------------------------------ versions
    def _build_versions(self) -> dict:
        kb_hash = hashlib.sha256("\n".join(c.chunk_id + c.text for c in self.kb.chunks).encode("utf-8")).hexdigest()[:16]
        texts = [getattr(prompts_module, n) for n in ("CLASSIFY_SYSTEM", "DRAFT_SYSTEM")] + [json.dumps(prompts_module.HANDLING, sort_keys=True)]
        prompt_hash = hashlib.sha256("\n".join(texts).encode("utf-8")).hexdigest()[:16]
        info = getattr(self.llm, "model_info", lambda: {})()
        return {"kb": "sha256:" + kb_hash, "prompts": "sha256:" + prompt_hash, "models": info, "kb_mode": self.config.kb_mode}

    @property
    def versions(self) -> dict:
        """KB hash, prompt hash, model ids and KB mode of this instance (also stored in every result)."""
        return dict(self._versions)
    # ------------------------------------------------------------------ main entry
    def process(self, ticket: Ticket) -> Result:
        result = self._process(ticket)
        result.versions = self._versions
        if self.sink is not None:
            self.sink.write(build_record(result, getattr(result, "_redacted_text", "")))
        return result

    def _process(self, ticket: Ticket) -> Result:
        events: list[str] = []
        usage: list[Usage] = []
        n_customer = max((i for i, m in enumerate(ticket.messages) if m.role == "customer"), default=-1) + 1

        window = build_window(ticket)
        red_ticket, redaction, secret_found = self._redact(window.ticket)
        # Idempotency key: the position of the message in the thread plus a hash of its REDACTED text, so a repeated
        # submission is skipped but different text under the same ticket id is never silently dropped.
        message_key = "%s#m%d:%s" % (ticket.ticket_id, n_customer, hashlib.sha256(red_ticket.full_text.encode("utf-8")).hexdigest()[:8])
        redaction_info = {"count": sum(redaction.values()), "classes": sorted(redaction)}
        text = red_ticket.full_text
        customer_history = " \n".join(m.text for m in red_ticket.history if m.role == "customer")

        # Rule flags are computed first so that every fallback path still routes sensitive tickets to the right queue.
        guard_flags = detect_flags(text)
        for flag, hits in detect_flags(customer_history).items():
            if flag in _HISTORY_FLAGS and flag not in guard_flags:
                guard_flags[flag] = hits
                events.append("guard flag from earlier message: %s" % flag)
        if secret_found and FLAG_FRAUD_SECURITY not in guard_flags:
            guard_flags[FLAG_FRAUD_SECURITY] = ["credentials in ticket"]
            events.append("credentials found in the ticket: security flag raised")
        if window.current_truncated or window.history_truncated:
            events.append("context truncated (%s)" % ("last message" if window.current_truncated else "history"))

        def fallback(reason: str, attempts: int = 0) -> Result:
            return self._fallback(red_ticket, reason, attempts, list(guard_flags), events, usage, redaction_info, message_key)

        if not self.config.enabled:
            return fallback("disabled")
        if window.rejected:
            return fallback("input_too_large")
        if window.current_truncated:
            return fallback("last_message_truncated")

        # 1. classify, then widen the flags with the rules. The model can never lower a flag.
        try:
            cls, u = self.llm.classify(red_ticket)
        except ProviderError as e:
            events.append("provider error at classify: %s" % e)
            return fallback(e.reason, e.attempts)
        usage.append(u)
        cls.flags = [f for f in cls.flags if f in RISK_FLAGS]
        for flag in guard_flags:
            if flag not in cls.flags:
                cls.flags.append(flag)
                events.append("guard added flag: %s" % flag)
        if FLAG_INJECTION in cls.flags:
            events.append("prompt injection: ticket text will not steer retrieval or drafting")
        if cls.category not in ("deposit", "withdrawal", "account_opening", "verification", "trading_advice", "other"):
            events.append("unknown category %r replaced by 'other'" % cls.category)
            cls.category, cls.confidence = "other", min(cls.confidence, 0.3)

        # 1b. Language policy: detection is open-set, drafting is not. Stop before retrieval and the drafting call.
        if cls.language not in SUPPORTED_LANGUAGES:
            return self._unsupported_language(ticket, cls, red_ticket, events, usage, redaction_info, message_key, secret_found, window)
        # 2. KB context.
        advice_only = FLAG_TRADING_ADVICE in cls.flags and cls.category == "trading_advice"
        # KYC/AML, fraud and complaint tickets get a handover reply only. Quoting "verification completed!" at a customer whose
        # verification was rejected would read like a decision, and the KB has nothing on AML or security anyway.
        # A complaint is decided by a person too (ADR-16): facts quoted at a complaining customer read as promises.
        handover_only = bool({FLAG_KYC_AML, FLAG_FRAUD_SECURITY, FLAG_COMPLAINT} & set(cls.flags))
        passages: list[Passage] = []
        retrieval_info: dict = {"skipped": False, "mode": self.config.kb_mode}
        answerable = False
        if FLAG_INJECTION in cls.flags or advice_only or handover_only:
            retrieval_info["skipped"] = True
        elif self.config.kb_mode == "full":
            passages = self._all_passages()
            if FLAG_TRADING_ADVICE in cls.flags:
                passages = [p for p in passages if p.chunk_id not in ADVICE_ADJACENT_CHUNKS]
            answerable = True          # in full mode the model decides answerability; the output guard validates its citations
            retrieval_info.update(offered=[p.chunk_id for p in passages])
        else:
            passages, answerable = self._retrieve(text, cls, retrieval_info)

        # 3. draft, 4. check the draft against the hard rules.
        try:
            draft, u = self.llm.draft(red_ticket, cls, passages, answerable)
        except ProviderError as e:
            events.append("provider error at draft: %s" % e)
            return fallback(e.reason, e.attempts)
        usage.append(u)
        problems = validate_draft(draft, passages, text, self.kb, allowed_text=self._allowed_text(cls))
        if handover_only or FLAG_INJECTION in cls.flags:
            if draft.citations or any(p.get("kind") == "fact" for p in draft.parts):
                problems.append("facts_in_handover_reply")
        guard_failed = bool(problems)
        if problems:
            events.extend("output guard: " + p for p in problems)
            draft = self._safe_draft(cls, problems)

        # 4b. Backstop for silent partial answers (ADR-16): the customer names a topic the KB is known to lack and the cited
        # passages never mention it, whatever the drafter said about completeness. Escalates to review only.
        if draft.citations and not guard_failed:
            gaps = self.kb.absent_terms(lx.expand_query(PLACEHOLDER.sub(" ", text)), [c.chunk_id for c in draft.citations])
            if gaps:
                cls.flags.append(FLAG_KB_GAP)
                draft.agent_notes.append("The question mentions %s, which the cited passages do not cover. Check that the reply does not imply an answer." % ", ".join(gaps))
                events.append("kb gap backstop: %s" % ", ".join(gaps))

        # 5. conflicts inside the cited KB passages.
        for c in draft.citations:
            for issue_id in self.kb.by_id[c.chunk_id].issue_ids:
                if FLAG_KB_CONFLICT not in cls.flags:
                    cls.flags.append(FLAG_KB_CONFLICT)
                note = "KB %s: %s. %s" % (issue_id, self._issues[issue_id]["title"], self._issues[issue_id]["detail"])
                if note not in draft.agent_notes:
                    draft.agent_notes.append(note)
        if any(p.also_on for p in passages if p.chunk_id in {c.chunk_id for c in draft.citations}):
            draft.agent_notes.append("KB overlap O1: this answer appears word for word on more than one page.")
        if secret_found:
            draft.agent_notes.append("The customer pasted a credential (password, PIN, CVV or seed phrase). Remove it from the helpdesk copy of the ticket.")
        if window.history_truncated:
            draft.agent_notes.append("Earlier messages were cut to fit the context window.")

        # 6. route.
        route = decide_route(cls, draft, guard_failed, self.router_settings)
        res = Result(ticket.ticket_id, cls, draft, route, events, usage, retrieval_info, None, redaction_info, {}, message_key)
        res._redacted_text = text
        return res

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _redact(ticket: Ticket) -> tuple[Ticket, dict, bool]:
        counter: dict = {}
        totals: dict = {}
        secret = False
        msgs = []
        for m in ticket.messages:
            r: Redaction = redact(m.text, counter)
            for k, v in r.counts.items():
                totals[k] = totals.get(k, 0) + v
            secret = secret or (r.secret_found and m.role == "customer")
            msgs.append(Message(m.role, r.text, m.ts))
        subj = redact(ticket.subject, counter)
        for k, v in subj.counts.items():
            totals[k] = totals.get(k, 0) + v
        secret = secret or subj.secret_found
        return Ticket(ticket.ticket_id, "", subj.text, ticket.customer_id, msgs), totals, secret

    def _all_passages(self) -> list[Passage]:
        return [Passage(c.chunk_id, c.page_slug, c.page_title, c.url, c.section, c.text, 0.0, list(c.also_on))
                for c in self.kb.chunks if c.section != "Overview"]

    def _retrieve(self, text: str, cls: Classification, info: dict) -> tuple[list[Passage], bool]:
        question = PLACEHOLDER.sub(" ", text)     # "[CARD_1]" must not read as the topic "card"
        question = strip_advice_sentences(question) if FLAG_TRADING_ADVICE in cls.flags else question
        if not question.strip():
            info["skipped"] = True
            return [], False
        expanded = lx.expand_query(question)
        # English questions are judged on the customer's own words; other languages on the English concept terms
        # detected in them (the mock's stand-in for a multilingual embedding model).
        r = self.kb.search(expanded, top_k=self.settings.max_passages, prefer_page=CATEGORY_PAGE.get(cls.category),
                           howto=lx.is_howto(question), own_text=question if cls.language == "en" else expanded)
        passages = r.passages
        if FLAG_TRADING_ADVICE in cls.flags:
            passages = [p for p in passages if p.chunk_id not in ADVICE_ADJACENT_CHUNKS]
        # A question that names something the KB is known not to cover (a fee, a limit, a payment method) is
        # not answerable from the best-matching passage, however well the other words match.
        answerable = (bool(passages) and r.coverage >= self.settings.coverage_min
                      and r.top_score >= self.settings.top_score_min and not r.unmatched_out_of_kb)
        info.update(coverage=r.coverage, top_score=r.top_score, unmatched_terms=r.unmatched_terms,
                    unmatched_out_of_kb=r.unmatched_out_of_kb, retrieved=[p.chunk_id for p in passages], answerable=answerable)
        return passages, answerable

    def _unsupported_language(self, ticket: Ticket, cls: Classification, red_ticket: Ticket, events: list[str], usage: list[Usage],
                              redaction_info: dict, message_key: str, secret_found: bool, window) -> Result:
        """Fixed internal holding result: no KB retrieval, no draft call, empty draft.text (nothing copyable), no translation.
        The explanation lives only in agent_notes and guard_events.
        Specialist flags keep their queue (the router checks them first); everything else goes to agent_manual."""
        code = cls.language if re.fullmatch(r"[a-z]{2,3}", cls.language) else "unrecognised"
        note = "Language '%s' is not supported for Phase 1 drafting; route to a language-capable support agent." % code
        notes = [note]
        if secret_found:
            notes.append("The customer pasted a credential (password, PIN, CVV or seed phrase). Remove it from the helpdesk copy of the ticket.")
        if window.history_truncated:
            notes.append("Earlier messages were cut to fit the context window.")
        events.append(note)
        draft = Draft("", [], abstained=True, abstain_reason="unsupported_language", agent_notes=notes)
        route = decide_route(cls, draft, False, self.router_settings)
        res = Result(ticket.ticket_id, cls, draft, route, events, usage, {"skipped": True, "reason": "unsupported_language"}, None,
                     redaction_info, {}, message_key)
        res._redacted_text = red_ticket.full_text
        return res
    @staticmethod
    def _allowed_text(cls: Classification) -> str:
        """Fixed wording that is allowed to appear in any reply (no figures live in it)."""
        return " ".join(tr(cls.language if cls.language in T else "en").values())

    @staticmethod
    def _holding_draft(language: str, reason: str, notes: list[str]) -> Draft:
        t = tr(language if language in T else "en")
        text = "\n\n".join([t["greeting"], t["injection"], t["closing"]])
        return Draft(text, [], abstained=True, abstain_reason=reason, agent_notes=notes)

    def _safe_draft(self, cls: Classification, problems: list[str]) -> Draft:
        return self._holding_draft(cls.language, "output_guard_failed", ["The generated draft was discarded: " + "; ".join(problems)])

    def _fallback(self, red_ticket: Ticket, reason: str, attempts: int, flags: list[str], events: list[str],
                  usage: list[Usage], redaction_info: dict, message_key: str) -> Result:
        lang, _ = lx.detect_language(red_ticket.full_text)
        cls = Classification("other", "normal", lang, "neutral", [f for f in flags if f in RISK_FLAGS], 0.0, "fallback: " + reason)
        draft = self._holding_draft(lang, "fallback_" + reason,
                                    ["The co-pilot did not process this ticket (%s). Handle it as before." % reason])
        route = decide_route(cls, draft, guard_failed=True, settings=self.router_settings)
        route.reasons.append("co-pilot fallback: %s" % reason)
        events.append("fallback: %s" % reason)
        res = Result(red_ticket.ticket_id, cls, draft, route, events, usage, {"skipped": True}, {"reason": reason, "attempts": attempts},
                     redaction_info, {}, message_key)
        res._redacted_text = red_ticket.full_text
        return res
