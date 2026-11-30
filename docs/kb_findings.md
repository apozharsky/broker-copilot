# Knowledge base findings

The KB is the four Valetax help pages, used as they are (snapshots in `kb/pages/`, fetched by `scripts/fetch_kb.py`).
It is small: about 6.7k characters after removing the jurisdiction notice. The co-pilot parses it into 24 chunks, 20 of them
searchable and citable (FAQ pairs and step lists; the 4 overview paragraphs are excluded). Machine-readable version: `kb/known_issues.json`.

## Conflicts (the co-pilot quotes verbatim and tells the agent; it never picks a side)

| ID | Where | Problem |
|---|---|---|
| C1 | deposit FAQ "How long does it take..." | One answer says "Deposits are instant!" and "within 60 minutes". |
| C2 | open-account page | "Opening a live account allows you to begin trading immediately" vs identity + address documents required vs "opening and document verification within 48 hours". The 3-step list mentions no documents (the page says "3 quick steps" and then lists 4). |
| C3 | withdraw page | Steps are copied from the deposit page: "amount to deposit", "Start Trading!". The page has no withdrawal-specific content. |
| C4 | deposit/verify/open pages | Unclear whether verification is required before depositing, trading or withdrawing. Withdrawals can be rejected for an unverified account; trading is "immediate"; the verify page does not say. |

## Overlap

| ID | Problem |
|---|---|
| O1 | The 9-entry FAQ block is identical on the deposit and withdraw pages. Mixed deposit and withdrawal questions are answered by one block. The co-pilot merges the copies, cites the deposit page and notes the withdraw page for the agent. |

## Gaps (the co-pilot abstains on these)

- Fees of any kind, withdrawal limits and maximum amounts, processing times (only "contact support after 24 hours").
- Supported payment methods and currencies other than "any currency into the USD account".
- Verification: no document list on the verify page, no review time, no rejection reasons, no next step after rejection.
- Account types and the minimum deposit per type: only "from 8 USD" and links that are not in the KB.
- Everything outside the four topics: login and password, closing an account, bonuses, taxes, platform issues, the complaints procedure, AML and source of funds.

## Things found outside the four pages (not part of the KB, recorded on purpose)

- **Payment channels are images.** The deposit page shows a "Payment Channels" block and footer logos with no alt text (seven files; their names suggest FPX, GrabPay, Touch'n Go, Boost, Neteller, Perfect Money and Tether; the images were not opened). The step screenshots are images too. A text KB sees none of this (G5).
- **The details are on `https://valetax.com/payment-methods/`**: for Malaysia and Indonesia online banking and for USDT, minimum deposit, commission and processing time (for example USDT: 50 USDT minimum, 1.5 USDT commission, 10 minutes to 4 hours). That page is not one of the four pages, so the co-pilot must not use it, and must not use model memory either. "What is the USDT deposit fee?" is an abstention under this KB (ADR-14). Expanding the KB with that page is the first Phase 2 step.
- **Cross-page conflict X1.** That page's FAQ says the minimum deposit is "USD1"; the deposit page and the home page say "from 8 USD". This is the kind of conflict a KB linter must catch at ingest.
- **The site is a group domain.** The footer names Valetax (Mauritius), regulated by the FSC, and Valetax Processing LTD (Cyprus) as payment agent, and says the applicable legal entity depends on onboarding. Policy can differ by entity, so Phase 2 chunks need jurisdiction metadata.
- **The site has 13 language versions** (en, ru, es, ar, fr, pt, id, ms, sw, th, vi, zh, ku). Phase 1 drafts in four of them (en, ru, es, ar); the website list informs future expansion and the red-team coverage, which tests safe degradation in the other nine.

## Smaller issues

- Typos in the source: "request in in queue", "insifficient margin", "no swap is credited". They are corrected only in customer wording (`kb.TYPO_FIXES`); stored text stays verbatim.
- The overview paragraphs are marketing ("easy and instant"). They are excluded from retrieval so they can never be cited as policy.
- "Click here" and "view account types here" links were lost in the text extraction, and their targets are not in the KB.

## Why this matters for the three hard rules

- "Never invent timelines": the only timelines in the KB are 60 minutes (deposit), 24 hours (withdrawal follow-up) and 48 hours (account opening). The output guard rejects any figure or time phrase that is not in a cited passage; a figure typed by the customer is not evidence (AC-GRD-2).
- "Never decide KYC": the KB cannot answer a KYC outcome question at all (C4, gap list), so those tickets get a handover reply with no KB claims.
- "Never give trading advice": the leverage and account-type FAQ entries say "depends on your strategy". They are excluded whenever a ticket also asks for advice, so a reply cannot read as a leverage suggestion.

## Company context (public pages read on 2026-11-26)
What was read from public pages on 2026-11-26, and what is inference. Nothing here is a claim about the broker's internal data.

| Fact (source) | Implication |
|---|---|
| 15 regions, 300k+ clients, support 24/7 (home page) | Multi-language, round-the-clock queue. 10k tickets a month is about 3% of clients a month (arithmetic, not given). |
| 13 site languages: en, ru, es, ar, fr, pt, id, ms, sw, th, vi, zh, ku (language menu of the deposit page) | Multi-language demand is real. Phase 1 drafts in en, ru, es, ar only; the other languages go to a person without a draft (AC-LANG-3 to AC-LANG-5) and are a candidate for later expansion. |
| Account types: Standard, ECN, Booster (rebates), Bonus, PRO; leverage up to 1:2000; "start from 8 USD" (home page) | Bonus, rebate and leverage questions are likely; the KB cannot answer them; leverage advice is the sharpest hard-rule risk. |
| Payment methods are local per country, logos on the deposit page, details on `/payment-methods/` (not in the KB) | See `docs/kb_findings.md` G5, X1 and ADR-14. |
| Group domain; Valetax (Mauritius, FSC) and Valetax Processing LTD (Cyprus); entity depends on onboarding (page footer) | Policy can differ by entity. Phase 2 needs jurisdiction metadata. |
| Pages built from CMS post types with modification dates (sitemap) | KB ingestion from the CMS is possible (not verified that an API is open). |
| Access notice "reverse solicitation" on every page | Replies must not promote trading or deposits beyond a cited answer (AC-GRD-6). Compliance question, not a technical one. |

Inference, not confirmed: the likely strongest customer regions (South-East Asia, Africa, MENA, Latin America, India) from the language list and the expo list, and the mix of ticket topics.
