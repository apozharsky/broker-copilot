from copilot.kb import customer_wording, load_chunks


def test_pages_are_parsed_into_expected_chunks(kb):
    ids = set(kb.by_id)
    assert "how-to-deposit#what-is-the-minimum-deposit-amount" in ids
    assert "how-to-open-an-account#do-i-need-to-provide-any" in ids
    assert "how-to-verify-account#steps" in ids
    assert "how-to-withdraw#steps" in ids


def test_duplicate_faq_block_is_merged_and_overlap_is_recorded(kb):
    chunk = kb.by_id["how-to-deposit#why-was-my-withdrawal-request-rejected"]
    assert chunk.also_on == ["how-to-withdraw"]
    assert not any(c.chunk_id.startswith("how-to-withdraw#why") for c in kb.chunks)


def test_overview_is_never_retrievable(kb):
    r = kb.search("simple secure funding methods easy instant", top_k=10)
    assert all(p.section != "Overview" for p in r.passages)


def test_source_text_keeps_typos_and_customer_wording_fixes_them():
    raw = {c.chunk_id: c.text for c in load_chunks()}
    pending = raw["how-to-deposit#what-is-my-withdrawal-request-status"]
    assert "in in queue" in pending
    assert "is in queue" in customer_wording(pending)


def test_known_conflicts_are_attached_to_chunks(kb):
    assert kb.by_id["how-to-deposit#how-long-does-it-take-for"].issue_ids == ["C1"]
    assert "C3" in kb.by_id["how-to-withdraw#steps"].issue_ids


def test_search_finds_minimum_deposit_and_reports_absent_topics(kb):
    r = kb.search("what is the minimum deposit")
    assert r.passages[0].chunk_id == "how-to-deposit#what-is-the-minimum-deposit-amount"
    assert r.coverage > 0.9 and not r.unmatched_out_of_kb
    fee = kb.search("what is the withdrawal fee")
    assert "fee" in fee.unmatched_out_of_kb


def test_absent_terms_only_reports_known_gaps_missing_from_the_cited_chunks(kb):
    cur = ["how-to-deposit#what-currencies-can-i-use-to"]
    assert kb.absent_terms("is there a fee for converting EUR to USD", cur) == ["fee"]
    assert kb.absent_terms("what currencies can I use", cur) == []
    assert kb.absent_terms("what is the bonus", ["how-to-deposit#how-can-i-deposit-funds-into"]) == ["bonu"]   # stemmed term


def test_customer_wording_drops_the_call_to_action_but_keeps_the_instructions(kb):
    raw = kb.by_id["how-to-deposit#steps"].text
    assert "Start Trading!" in raw                                   # the chunk (and kb/pages) stay as fetched
    said = customer_wording(raw)
    assert "Start Trading" not in said and "Step 4" not in said
    for kept in ("Step 1: Log in to your Member Area", "Step 2: Select your preferred payment channel", "Step 3: Enter your account details and amount to deposit"):
        assert kept in said
    verify = customer_wording(kb.by_id["how-to-verify-account#steps"].text)
    assert "Step 3: Account verification completed!" in verify and "all set" not in verify.lower()
    opening = customer_wording(kb.by_id["how-to-open-an-account#steps"].text)
    assert "ready to make your first deposit" in opening and "start trading with us" not in opening


def test_no_customer_facing_passage_contains_a_promotional_call_to_action(kb):
    from copilot.lexicon import PROMO
    for c in kb.chunks:
        assert not any(p.search(customer_wording(c.text)) for p in PROMO), c.chunk_id
