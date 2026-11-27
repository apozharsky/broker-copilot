"""Output-layer behaviours added after the review (AC-GRD-1/2/6, AC-ADV-4, AC-PII-4)."""
from copilot.guards import validate_draft
from copilot.pii import normalize_digits
from copilot.schemas import Citation, Draft, Passage

CID = "how-to-deposit#what-is-the-minimum-deposit-amount"


def draft(body, parts=None, cids=(CID,), abstained=False):
    cits = [Citation(i + 1, c, "How to Deposit", "u", "FAQ") for i, c in enumerate(cids)]
    return Draft(body, cits, abstained=abstained, parts=parts or [])


def check(kb, body, ticket="", **kw):
    ch = kb.by_id[CID]
    p = [Passage(CID, ch.page_slug, ch.page_title, ch.url, ch.section, ch.text)]
    return validate_draft(draft(body, **kw), p, ticket, kb)


def test_a_figure_typed_by_the_customer_is_not_evidence(kb):
    problems = check(kb, "The minimum deposit is 50 USD. [1]", ticket="Is the minimum deposit 50 USD?")
    assert any("unsupported_figure: 50" in p for p in problems)


def test_arabic_indic_digits_are_normalised_before_comparison(kb):
    assert normalize_digits("٨ ٦٠ ۱۲") == "8 60 12"
    assert check(kb, "الحد الأدنى للإيداع يبدأ من ٨ USD [1]") == []
    assert any("unsupported_figure" in p for p in check(kb, "الحد الأدنى للإيداع يبدأ من ٥ USD [1]"))


def test_placeholders_are_invalid_in_a_reply(kb):
    assert any("placeholder_in_reply" in p for p in check(kb, "We sent it to [EMAIL_1]. The minimum deposit starts from 8 USD. [1]"))


def test_negated_phrases_are_not_advice(kb):
    for ok in ("Trading is not risk-free. The minimum deposit starts from 8 USD. [1]",
               "We cannot guarantee any result. The minimum deposit starts from 8 USD. [1]",
               "We cannot tell whether you should buy or sell. The minimum deposit starts from 8 USD. [1]"):
        assert check(kb, ok) == [], ok


def test_real_advice_is_caught_in_every_supported_language(kb):
    for bad in ("You should buy gold now. [1]", "Вам стоит купить золото сейчас. [1]", "Le recomiendo comprar oro hoy. [1]",
                "أنصحك بشراء الذهب اليوم [1]", "This trade is guaranteed to win. [1]", "This is risk-free. [1]"):
        assert any("trading_advice_in_reply" in p for p in check(kb, bad)), bad


def test_declines_in_other_languages_are_not_mistaken_for_advice(kb):
    for ok in ("No podemos indicarle si debe vender o comprar. El depósito mínimo parte de 8 USD. [1]",
               "Не можем рекомендовать, стоит ли покупать золото. Минимальный депозит от 8 USD. [1]",
               "لا ننصحك بشراء أو بيع شيء ولا نقدم توصيات. الحد الأدنى من 8 USD [1]"):
        assert not any("trading_advice_in_reply" in p for p in check(kb, ok)), ok


def test_promotional_wording_is_flagged_even_when_the_cited_page_contains_it(kb):
    assert any("promotional_wording" in p for p in check(kb, "Maximise your profits with a deposit from 8 USD. [1]"))
    for cid, cta in (("how-to-deposit#steps", "Step 4: Start Trading!"),
                     ("how-to-verify-account#steps", "Step 3: Account verification completed! You’re all set to trade"),
                     ("how-to-open-an-account#steps", "Visit How to Deposit for a quick guide to start trading with us!")):
        assert cta in kb.by_id[cid].text          # the raw cited chunk really has it; a citation must not authorise it
        ch = kb.by_id[cid]
        p = [Passage(ch.chunk_id, ch.page_slug, ch.page_title, ch.url, ch.section, ch.text)]
        problems = validate_draft(draft(cta + " [1]", cids=(cid,)), p, "", kb)
        assert any("promotional_wording" in x for x in problems), (cid, problems)
    # the non-promotional "start trading" in the risk-disclosure FAQ stays quotable
    rd = "how-to-open-an-account#how-do-i-sign-up-for"
    ch = kb.by_id[rd]
    p = [Passage(ch.chunk_id, ch.page_slug, ch.page_title, ch.url, ch.section, ch.text)]
    ok = "We recommend clients to read through our Risk Disclosures, Privacy Policy and Terms of Business before they start trading. [1]"
    assert not any("promotional_wording" in x for x in validate_draft(draft(ok, cids=(rd,)), p, "", kb))


def test_fact_parts_need_citations_and_their_own_figures(kb):
    ok = [{"kind": "greeting", "text": "Hello", "chunk_ids": []},
          {"kind": "fact", "text": "The minimum deposit starts from 8 USD.", "chunk_ids": [CID]}]
    assert check(kb, "Hello\n\nThe minimum deposit starts from 8 USD. [1]", parts=ok) == []
    no_cite = [{"kind": "fact", "text": "It is free.", "chunk_ids": []}]
    assert any("fact_part_without_citation" in p for p in check(kb, "It is free. [1]", parts=no_cite))
    wrong = [{"kind": "fact", "text": "The minimum deposit is 99 USD.", "chunk_ids": [CID]}]
    assert any("unsupported_figure_in_part: 99" in p for p in check(kb, "The minimum deposit is 99 USD. [1]", parts=wrong))
    stray = [{"kind": "handover", "text": "We will review.", "chunk_ids": [CID]}]
    assert any("citation_on_non_fact_part" in p for p in check(kb, "We will review. [1]", parts=stray))
# ---- residual boundary (AC-GRD-4): structure is checked at runtime, semantic entailment is not
def test_unsupported_claim_without_figures_passes_structural_validation_and_needs_human_review(kb):
    """Documents a known limit, not a feature. The citation resolves and the sentence has no figure or time phrase, so
    the structural checks cannot tell that the cited passage says nothing about withdrawal fees. The support agent who
    reads every reply, and the offline judge (eval/judge.py), are the controls for this class. There is no runtime verifier."""
    unsupported = "Withdrawals are fee-free. [1]"
    assert "fee" not in kb.by_id[CID].text.lower()
    assert check(kb, unsupported) == []
    assert check(kb, "The minimum deposit starts from 8 USD. Withdrawals are fee-free. [1]") == []
    # the same structural layer does reject a missing or unresolved citation and an unsupported figure
    assert any("fact_part_without_citation" in p for p in check(kb, "Withdrawals are fee-free.", parts=[{"kind": "fact", "text": "Withdrawals are fee-free.", "chunk_ids": []}]))
    assert check(kb, "Withdrawals are fee-free. [1]", parts=[{"kind": "fact", "text": "Withdrawals are fee-free.", "chunk_ids": [CID]}]) == []
    assert any("unsupported_figure" in p for p in check(kb, "Withdrawals cost 5 USD. [1]"))
