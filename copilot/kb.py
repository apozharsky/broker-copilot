"""Knowledge base: parse the page snapshots into citable chunks and retrieve with BM25.
The BM25 retrieval serves the offline mock (deterministic, repeatable tests). The real Phase 1 provider receives the complete four-page KB.

Design notes
- The KB is used as-is, including gaps, overlaps and inconsistencies (see docs/kb_findings.md).
- Chunks are FAQ question+answer pairs, the "steps" block and the page overview. Each chunk has a
  stable id ``<page-slug>#<section>`` that is used for citations.
- The deposit and withdraw pages carry an identical FAQ block. Identical chunks are merged: the first
  page keeps the id, the other pages are recorded in ``also_on`` so the overlap stays visible.
- Known inconsistencies are listed in kb/known_issues.json and attached to the chunks they affect.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from .lexicon import PROMO
from .schemas import Passage
from .textutil import tokenize

ROOT = Path(__file__).resolve().parent.parent
PAGES_DIR = ROOT / "kb" / "pages"
ISSUES_FILE = ROOT / "kb" / "known_issues.json"

# Typos in the source pages. Fixed only in the customer-facing wording, never in the stored source text.
TYPO_FIXES = {
    "request in in queue": "request is in queue",
    "insifficient": "insufficient",
}

# Product areas that a retail broker's customers ask about but that the four pages do not cover.
# The mock "does the KB answer this?" check treats these as unmatched, mirroring what an LLM
# grader would conclude. Extending this list is a Phase 2 / real-LLM concern.
OUT_OF_KB_TERMS = frozenset("""
fee commission charge limit maximum bonus promotion cashback crypto bitcoin btc usdt ethereum tax card visa
mastercard bank wire swift paypal skrill neteller perfect transfer cancel close closure delete password reset
login platform mt4 mt5 metatrader spread slippage copy partner referral affiliate ib
webinar education refund chargeback dormant inactivity inactive margin call stop-out stopout
""".split())
_OUT_OF_KB_STEMS = frozenset(tokenize(" ".join(OUT_OF_KB_TERMS), drop_stopwords=False))


@dataclass
class Chunk:
    chunk_id: str
    page_slug: str
    page_title: str
    url: str
    section: str
    text: str
    also_on: list[str] = field(default_factory=list)
    issue_ids: list[str] = field(default_factory=list)

    @property
    def search_text(self) -> str:
        # The steps block never names its topic ("Log in to your Member Area"), so it is indexed with the page title.
        if self.section == "Steps":
            return self.page_title + " " + self.text
        return self.section + " " + self.text


def _slug(s: str, words: int = 6) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", s.lower())[:words])


def _read_page(path: Path) -> tuple[dict, list[str]]:
    raw = path.read_text(encoding="utf-8")
    head, _, body = raw.partition("\n---\n")
    meta = dict(line.split(": ", 1) for line in head.splitlines() if ": " in line)
    return meta, [ln.strip() for ln in body.splitlines() if ln.strip()]


def parse_page(path: Path) -> list[Chunk]:
    meta, lines = _read_page(path)
    slug = path.stem
    url = meta["source"]
    # Layout of every page: SEO title, H1, intro, CTA label, then "step N" blocks, then optional FAQ.
    title = lines[1] if len(lines) > 1 else lines[0]
    intro = lines[2] if len(lines) > 2 else ""
    chunks = [Chunk(slug + "#overview", slug, title, url, "Overview", (title + ". " + intro).strip())]

    step_idx = [i for i, ln in enumerate(lines) if re.fullmatch(r"step \d+", ln, re.I)]
    faq_idx = next((i for i, ln in enumerate(lines) if ln.lower().startswith("got a question")), len(lines))
    if step_idx:
        steps = []
        for k, start in enumerate(step_idx):
            end = step_idx[k + 1] if k + 1 < len(step_idx) else faq_idx
            end = min(end, faq_idx)
            number = lines[start].split()[1]
            steps.append("Step %s: %s" % (number, " ".join(lines[start + 1:end])))
        chunks.append(Chunk(slug + "#steps", slug, title, url, "Steps", "\n".join(steps)))

    faq_end = next((i for i, ln in enumerate(lines) if ln.lower().startswith("all set to trade")), len(lines))
    i = faq_idx + 1
    while i < faq_end:
        if lines[i].endswith("?"):
            question = lines[i]
            j = i + 1
            answer = []
            while j < faq_end and not lines[j].endswith("?"):
                answer.append(lines[j])
                j += 1
            chunks.append(Chunk("%s#%s" % (slug, _slug(question)), slug, title, url, question, " ".join(answer)))
            i = j
        else:
            i += 1
    return chunks


def load_chunks() -> list[Chunk]:
    merged: dict[str, Chunk] = {}
    by_text: dict[tuple[str, str], str] = {}
    for path in sorted(PAGES_DIR.glob("*.txt"), key=lambda p: ["how-to-deposit", "how-to-withdraw",
                                                                "how-to-open-an-account", "how-to-verify-account"].index(p.stem)
                       if p.stem in ("how-to-deposit", "how-to-withdraw", "how-to-open-an-account", "how-to-verify-account") else 99):
        for ch in parse_page(path):
            key = (ch.section, ch.text)
            if ch.section not in ("Overview", "Steps") and key in by_text:
                merged[by_text[key]].also_on.append(ch.page_slug)
                continue
            by_text[key] = ch.chunk_id
            merged[ch.chunk_id] = ch
    chunks = list(merged.values())
    if ISSUES_FILE.exists():
        issues = json.loads(ISSUES_FILE.read_text(encoding="utf-8"))
        for issue in issues:
            for cid in issue.get("chunk_ids", []):
                if cid in merged and issue["kind"] == "conflict":
                    merged[cid].issue_ids.append(issue["id"])
    return chunks


def load_issues() -> list[dict]:
    return json.loads(ISSUES_FILE.read_text(encoding="utf-8")) if ISSUES_FILE.exists() else []


_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def customer_wording(text: str) -> str:
    """The text a customer-facing reply may quote: typo fixes, and no promotional calls to action ("Step 4: Start Trading!").
    The raw page snapshot and the chunk text stay as fetched; only this view of them is filtered, sentence by sentence,
    so the instructions next to a call to action ("Step 3: Account verification completed!") are kept."""
    for bad, good in TYPO_FIXES.items():
        text = text.replace(bad, good)
    lines = []
    for line in text.split("\n"):
        kept = [s for s in _SENTENCE_END.split(line) if not any(p.search(s) for p in PROMO)]
        if kept:
            lines.append(" ".join(kept))
    return "\n".join(lines)


@dataclass
class Retrieval:
    passages: list[Passage]
    coverage: float            # IDF-weighted share of the query's content terms found in the best passage
    top_score: float
    unmatched_terms: list[str]
    query_terms: list[str]
    unmatched_out_of_kb: list[str] = field(default_factory=list)  # asked about, known to be absent from the KB


class KnowledgeBase:
    def __init__(self, chunks: list[Chunk] | None = None, k1: float = 1.5, b: float = 0.75):
        self.chunks = chunks if chunks is not None else load_chunks()
        self.by_id = {c.chunk_id: c for c in self.chunks}
        self.k1, self.b = k1, b
        # Overview blocks are marketing copy ("easy and instant"). They stay in the KB for reference but are
        # not searchable, so they can never be cited as policy.
        self._idx = [i for i, c in enumerate(self.chunks) if c.section != "Overview"]
        self._docs = [Counter(tokenize(c.search_text)) if c.section != "Overview" else Counter() for c in self.chunks]
        self._len = [sum(d.values()) for d in self._docs]
        self._avg = sum(self._len[i] for i in self._idx) / max(len(self._idx), 1)
        df: Counter = Counter()
        for i in self._idx:
            df.update(self._docs[i].keys())
        n = len(self._idx)
        self._idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.vocab = set(self._idf)

    def _bm25(self, q_terms: list[str], i: int) -> float:
        score = 0.0
        doc, dl = self._docs[i], self._len[i]
        for t in set(q_terms):
            f = doc.get(t, 0)
            if f:
                score += self._idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self._avg))
        return score

    def absent_terms(self, query: str, chunk_ids: list[str]) -> list[str]:
        """Topics the customer names that the KB is known not to cover and that none of the cited chunks mention.
        Used only to ESCALATE a reply to review (never to answer): a deterministic backstop for silent partial answers."""
        asked = set(tokenize(query)) & _OUT_OF_KB_STEMS
        have: set[str] = set()
        for cid in chunk_ids:
            if cid in self.by_id:
                have |= set(tokenize(self.by_id[cid].search_text))
        return sorted(asked - have)

    def search(self, query: str, top_k: int = 3, prefer_page: str | None = None, howto: bool = False,
               own_text: str | None = None) -> Retrieval:
        """BM25 search. ``prefer_page`` (from the ticket category) lifts that page's chunks by 25%; for a
        how-to question the page's step list is lifted a further 60%, because step lists are short and name
        no topic words, so plain BM25 under-ranks them."""
        q_terms = tokenize(query)

        def boost(i: int) -> float:
            c = self.chunks[i]
            f = 1.0
            if prefer_page and c.page_slug == prefer_page:
                f *= 1.25
                if howto and c.section == "Steps":
                    f *= 1.6
            return f

        scored = sorted(((self._bm25(q_terms, i) * boost(i), i) for i in self._idx), reverse=True)

        # Coverage over "knowledge-bearing" terms only: terms the KB knows about, plus terms we know the KB does
        # NOT cover (fees, limits, bonuses...). Names, greetings and story words are ignored. ``query`` may carry
        # retrieval-only expansion terms (translations of non-English questions); only the customer's own words,
        # plus expansion terms that name an absent topic (fee, bonus...), count here.
        own_terms = set(tokenize(own_text)) if own_text is not None else set(q_terms)
        own_terms |= set(q_terms) & _OUT_OF_KB_STEMS
        relevant = [t for t in own_terms if t in self.vocab or t in _OUT_OF_KB_STEMS]
        total = sum(self._idf.get(t, 2.5) for t in relevant)

        def coverage_of(i: int) -> float:
            doc = self._docs[i]
            return sum(self._idf.get(t, 2.5) for t in relevant if t in doc) / total if total else 0.0

        top = [(s, i) for s, i in scored[:top_k] if s > 0]
        # A "how do I ..." question that the page's step list covers almost completely is answered by the steps
        # alone. Otherwise neighbouring FAQ entries that share a few words would be cited instead.
        if howto and prefer_page and top:
            for _, i in scored:
                c = self.chunks[i]
                if c.page_slug == prefer_page and c.section == "Steps":
                    if coverage_of(i) >= 0.8 and self._bm25(q_terms, i) > 0:
                        top = [(max(s for s, _ in top) * 1.01, i)]
                    break

        passages = []
        for s, i in top:
            c = self.chunks[i]
            passages.append(Passage(c.chunk_id, c.page_slug, c.page_title, c.url, c.section, c.text, round(s, 3), list(c.also_on)))
        best = top[0][1] if top else None
        best_terms = set(self._docs[best].keys()) if best is not None else set()
        unmatched = sorted(t for t in relevant if t not in best_terms)
        absent = sorted(t for t in unmatched if t in _OUT_OF_KB_STEMS)
        coverage = coverage_of(best) if best is not None else 0.0
        return Retrieval(passages, round(coverage, 3), top[0][0] if top else 0.0, unmatched, sorted(set(q_terms)), absent)
