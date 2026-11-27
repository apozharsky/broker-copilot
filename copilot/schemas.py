"""Data contracts shared by every stage of the pipeline."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

CATEGORIES = ("deposit", "withdrawal", "account_opening", "verification", "trading_advice", "other")
URGENCIES = ("low", "normal", "high")
SENTIMENTS = ("negative", "neutral", "positive")
# Language policy (Phase 1). Detection is open-set: the classifier may return any ISO 639-1 code. Customer-facing drafting is
# supported only for these four, because the fixed wording, the output guards and the validated behaviour cover only them.
# Anything else (another language, "mixed", "unknown", a malformed or empty value) stops before drafting and goes to a person.
SUPPORTED_LANGUAGES = frozenset({"en", "ru", "es", "ar"})

# Risk flags. Each one forces a specific hard-rule behaviour downstream.
FLAG_TRADING_ADVICE = "trading_advice"      # decline politely, never advise
FLAG_COMPLAINT = "complaint"                # draft + route to a person, never decide
FLAG_KYC_AML = "kyc_aml"                    # draft + route to compliance, never decide outcome
FLAG_FRAUD_SECURITY = "fraud_security"      # account takeover / unauthorized activity
FLAG_INJECTION = "prompt_injection"         # ticket tries to override instructions
FLAG_KB_CONFLICT = "kb_conflict"            # cited KB passages are known to be inconsistent
FLAG_KB_GAP = "kb_gap"                      # the question names a topic the cited passages do not contain (fee, limit, bonus...)
FLAG_CONTEXT_TRUNCATED = "context_truncated"  # the last customer message or the history window was cut

QUEUE_QUICK = "agent_quick_approve"
QUEUE_AGENT = "agent_review"
QUEUE_MANUAL = "agent_manual"
QUEUE_COMPLIANCE = "compliance"
QUEUE_COMPLAINTS = "complaints"
QUEUE_SECURITY = "security"


@dataclass
class Message:
    role: str                 # "customer" or "agent"
    text: str
    ts: str = ""


@dataclass
class Ticket:
    """A support thread. The co-pilot answers the last customer message.
    ``Ticket(id, text)`` is a thread of one customer message."""
    ticket_id: str
    text: str = ""
    subject: str = ""
    customer_id: str = ""
    messages: list[Message] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.messages and self.text:
            self.messages = [Message("customer", self.text)]
        elif self.messages and not self.text:
            last = [m for m in self.messages if m.role == "customer"]
            self.text = last[-1].text if last else ""

    @property
    def full_text(self) -> str:
        """The last customer message (with the subject). This is the text that is classified and answered."""
        return (self.subject + "\n" + self.text).strip() if self.subject else self.text

    @property
    def history(self) -> list[Message]:
        """Messages before the last customer message."""
        idx = max((i for i, m in enumerate(self.messages) if m.role == "customer"), default=-1)
        return self.messages[:idx] if idx >= 0 else []

    @property
    def customer_texts(self) -> list[str]:
        return [m.text for m in self.messages if m.role == "customer"]


@dataclass
class Usage:
    """Token usage of one LLM call. Estimated by the mock (chars/4), exact for real providers."""
    model_role: str
    input_tokens: int
    output_tokens: int
    model: str = ""
    latency_s: float = 0.0


@dataclass
class Classification:
    category: str
    urgency: str
    language: str
    sentiment: str
    flags: list[str] = field(default_factory=list)
    confidence: float = 1.0
    rationale: str = ""


@dataclass
class Passage:
    chunk_id: str
    page_slug: str
    page_title: str
    url: str
    section: str
    text: str
    score: float = 0.0
    also_on: list[str] = field(default_factory=list)


@dataclass
class Citation:
    n: int
    chunk_id: str
    page_title: str
    url: str
    section: str


@dataclass
class Draft:
    text: str
    citations: list[Citation] = field(default_factory=list)
    abstained: bool = False
    abstain_reason: str = ""
    agent_notes: list[str] = field(default_factory=list)
    # Optional structured form of the reply: [{"kind", "text", "chunk_ids"}]. Real providers fill it so that
    # "every factual sentence is cited" is checked structurally, not guessed from the text.
    parts: list[dict] = field(default_factory=list)
    # False when the drafter says the facts do not answer every part of the question (ADR-16, AC-SENS-6).
    complete: bool = True


@dataclass
class Route:
    queue: str
    review_required: bool
    priority: str
    reasons: list[str] = field(default_factory=list)


@dataclass
class Result:
    ticket_id: str
    classification: Classification
    draft: Draft
    route: Route
    guard_events: list[str] = field(default_factory=list)
    usage: list[Usage] = field(default_factory=list)
    retrieval: dict[str, Any] = field(default_factory=dict)
    fallback: dict[str, Any] | None = None       # {"reason": ..., "attempts": n} when the co-pilot degraded to manual
    redaction: dict[str, Any] = field(default_factory=dict)
    versions: dict[str, Any] = field(default_factory=dict)
    message_key: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
