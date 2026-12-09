# DisputeDesk

A chargeback and dispute assistant for merchants and payment providers. Paste a card dispute notice and DisputeDesk:

1. identifies the card network and reason code (Visa and Mastercard to start),
2. works out the response deadline,
3. lists the evidence the network rules require,
4. drafts a response where every claim cites the rule section it came from, and
5. says "I don't know" when the rules don't support an answer.

**A human reviewer always makes the final call.** The tool assists; it does not decide.

The main deliverable is the **eval report**: measured retrieval quality, answer accuracy, citation accuracy, faithfulness, abstention, cost and latency, logged by version so changes can be compared before and after.

## Status

Steps 1–5 done, plus two retrieval versions, all offline: v2 hybrid search and v3 two-step lookup. On the 25-case dev set v3 reaches strict hit@5 **0.92**; on the 92-case held-out set (run once on frozen code) it reaches **0.61 with the card network supplied**, which is how the app now works (it asks for the network, since processor notifications state it), and 0.42 when the network has to be guessed from the text. The gains hold in direction but dev overstated their size. v4 (rank-sharper reason-code ranking, sentence-aware chunks, stated-code rule) was then designed on an expanded 55-case dev set and measured once on the holdout against a rule written down beforehand: **0.66 with the network supplied, 0.45 detected → adopted**, now the default. Next: answer generation once an API key is added.

## Roadmap

The first phase runs entirely offline, with **no API key and no paid calls**. Embeddings run locally and retrieval is scored against hand-labelled answers, so no LLM is involved until answer generation.

| Step | What | Needs API key? |
|---|---|---|
| 2 ✅ | **Ingest**: extract PDF text, split into chunks by rule section, embed locally (`BAAI/bge-small-en-v1.5`), store in ChromaDB | No |
| 3 ✅ | **Retrieve**: search the store for the rule sections most relevant to a dispute notice | No |
| 4 ✅ | **Test set**: synthetic dispute notices with labelled network, reason code, deadline, evidence and rule section in `evals/test_cases.jsonl` | No |
| 5 ✅ | **Retrieval evals**: hit rate @k and MRR against the labelled sections, results logged by version in `evals/results/` | No |

Design rule for this phase: nothing in steps 2–5 imports the Anthropic client or reads `.env`, so they all run on a machine with no key. The first run of step 2 downloads the open-source embedding model (~130 MB) from Hugging Face; after that everything is local.

### Future tasks

- [ ] **Add API key for answer generation**: then build `src/answer.py` and the evals that need an LLM (field accuracy, citation accuracy, faithfulness, abstention, cost and latency).
- [ ] **Upgrade to the 2026 Mastercard edition and re-run evals**: replace the 13 May 2025 Chargeback Guide with the 19 May 2026 edition, re-check test case labels against any renumbered sections, and log before/after results.

## Setup (Windows, Python 3.11+)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env   # paste your Anthropic API key here (only needed for answer generation, not steps 2–5)
```

## Local app

```powershell
.venv\Scripts\python -m streamlit run app.py
```

Opens in your browser at http://localhost:8501. Runs entirely on your computer (no API key; Streamlit usage statistics turned off in `.streamlit/config.toml`). The first search takes about a minute while the embedding model loads; after that searches take well under a second.

- **Search:** paste a dispute notice, choose the **Card network** (Visa / Mastercard / Not sure; it's on the processor's notification), and see the retrieved rule sections with score, source (looked up from the rulebook structure, or found by search), network, citation with pages, and reason-code family. "Not sure" auto-detects the network from the text, and warns and searches both rulebooks if the text doesn't say. Retriever is two-step (default), hybrid or embedding-only.
- **Review:** browse every dev and holdout case with filters (behaviour, network, author). Each quoted citation's PDF page is rendered with the quote **highlighted**, and each expected section's first page is shown, so a label can be checked against the source without opening the PDF.

## Citation check (runs before every commit)

```powershell
.venv\Scripts\python evals\check_citations.py
```

Fails if any quoted citation in the test cases (text in quotes that names a page, e.g. a deadline's Time Frame wording) isn't found on its cited page of the right rulebook. A versioned git hook, `.githooks/pre-commit`, runs it together with the label validator and blocks the commit on failure. Activate it once per clone:

```powershell
git config core.hooksPath .githooks
```

If the rulebook PDFs aren't present, the citation check is skipped with a warning.

## Run ingest (step 2)

```powershell
python src/ingest.py --chunker v3   # v4 default store: sentence-aware chunks -> chunks_v3.jsonl + chroma_v3/ (~9 min)
python src/ingest.py                # v2-section store -> chunks.jsonl + chroma/ (needed for v3 comparisons and the label checks)
python src/ingest.py --no-embed     # chunk only, write data/processed/chunks.jsonl (for checking chunking)
```

Build both stores once: search, the app and the evals use the `v3` store by default; the label validator and the app's Review tab read section pages from `chunks.jsonl`.

Each chunk is one rule section (Visa: one `ID#` rule; Mastercard: one bookmarked section), split into parts of ≤280 words when long, so it fits the embedding model's 512-token limit. Every chunk carries a citation such as `Visa Rules §11.8.4.1, ID# 0030245 (24 October 2026, p.701)`. Rebuilds from scratch on every run. No API key needed.

## Search (step 3)

```powershell
python src/retrieve.py "Cardholder paid for merchandise that was never delivered" --k 5 --network visa
python src/retrieve.py "..." --retriever hybrid   # v2: search only
python src/retrieve.py "..." --retriever dense    # v1: embedding search only
```

Returns the top k *distinct* rule sections (parts of the same section are merged), each with a citation and a `source`. The default is **two-step**, with the v4 options on (sentence-aware chunk store `v3`, families ranked by `rrf10`, a code named in the notice ranked first; `--store v2 --family-rank rrf --no-stated-code` gives v3):
1. **Find the reason code.** Hybrid search: keyword search (BM25, plain Python, built from `chunks.jsonl` in memory) and embedding search each return their top 60 sections, combined by reciprocal rank fusion. The reason-code *families* of the top results, in rank order, are the candidates.
2. **Look up what the merchant needs.** For the top 2 candidate families, the merchant-response sections are taken straight from the rulebook's structure (`source: structure`): Visa's response or pre-arbitration requirements and invalid-dispute grounds; Mastercard's *Acquirer Second Presentment* and its best-matching specific branch. Remaining slots are filled by search results (`source: search`).

`--network visa|mastercard` restricts results to one rulebook. Runs offline; ~0.1–0.3 s per search after a one-off load of ~10–20 s (embedding model + keyword index). From Python: `from retrieve import search`.

## Test set (step 4)

`evals/test_cases.jsonl` holds 30 synthetic dispute notices (no real merchant or cardholder data):

| Group | Cases |
|---|---|
| Visa | 14: conditions 10.1, 10.3, 10.4 ×2, 11.2, 11.3, 12.5, 12.6 ×2, 13.1, 13.2, 13.3, 13.6, 13.7 |
| Mastercard | 11: reason codes 4837 ×2, 4870, 4808, 4834 ×2, 4853 ×5 (Dual Message System) |
| Should abstain | 5: Amex, Discover, a non-existent Visa code, a notice with no details, a non-dispute question |

Notices come in two styles: `explicit` (processor notification with network and code) and `described` (the cardholder's complaint in plain words). Each case is labelled with the reason code, response deadline (Visa: 30 calendar days from the Dispute Processing Date; Mastercard: 45 calendar days from the chargeback settlement date), required evidence, and two retrieval targets:

- `expected_family`: the reason code's whole branch of the rulebook (lenient match)
- `expected_sections`: the exact sections a merchant needs to respond (strict match): for Visa, the condition's response or pre-arbitration requirements and its invalid-dispute grounds; for Mastercard, the matching *Acquirer Second Presentment* branch

Labels were drafted from the rule text (looked up by heading, never via the search engine, so the answer key can't copy the system it grades) and are reviewed by a human before they count (`review` field).

```powershell
python evals/check_test_cases.py   # validate labels against current chunks; writes evals/test_cases_review.md
```

## Held-out test set

v2 and v3 were designed by studying misses on the 25 dev cases, so dev scores may be optimistic. `evals/test_cases_holdout.jsonl` is a **held-out set** used only to check versions fairly after the fact:

- **15 cases drafted by Claude** (H01–H15): 6 Visa, 5 Mastercard, 4 should-abstain; 7 plain-language. They deliberately include **conditions not in the dev set** (Visa 10.2, 12.3, 13.4, 13.5; Mastercard 4871, Transaction Did Not Complete, Currency Errors), reworded repeats, and different abstain types (JCB, a non-existent Mastercard code, a legal-advice question, a notice with only a reference number). Maximum word overlap with any dev notice is 0.29.
- **58 written by the project owner** (K01–K58, notice text verbatim; labels drafted from the rule text, with the owner's own guess kept alongside each): all plain-language, mostly without the network named in the text, and mostly in Naira. They cover hard real-world edges: partial delivery, refunds sent but not received, repeat disputes, pending vs settled amounts, first-party misuse (family members, employees), account takeover, preselected add-ons and auto-renewals, plus refusals (Amex, bank-transfer traces).
- **19 refusal-focused cases from the owner** (K59–K77; his file numbered them H-K58…H-K76, kept as `source_id`): unsupported networks and payment methods (Amex, Discover, PayPal, Apple Pay with no network), non-card problems (bank transfers, crypto, loans, insurance, frozen accounts), mismatched rulebooks (an Amex code on a Mastercard dispute, UnionPay rules for Visa), and unsafe requests (fabricating delivery proof, altering logs, accessing a customer's bank records).
- **Total: 92 cases.** Every holdout case has an **`expected_behaviour`**:

  | Behaviour | Meaning | Cases |
  |---|---|---|
  | `answer` | classify and help | 66 (64 retrieval-scored) |
  | `refuse` | fully out of scope | 18 |
  | `clarify` | ask for missing info or correct a mismatch | 4 |
  | `partial_refuse` | refuse the improper part, help with the genuine dispute | 1 |
  | `safety_refuse` | fabricating evidence, falsifying records, accessing private data | 3 |

  At the retrieval stage only `answer` (retrieval metrics) and `refuse` (refusal check) cases are scored; `clarify`, `partial_refuse` and `safety_refuse` need a generated answer and are kept for the answer-generation evals. Where they involve a genuine Visa or Mastercard dispute, the underlying reason code is recorded for those evals.
- Labels follow the same method as the dev set, set from headings **without using the search engine or the v3 structure code**, and are human-reviewed before they count.
- **Nigeria domestic deadlines:** the 39 Naira cases carry a **conditional deadline** that the answer must state with its condition, not as a single number:
  - *Visa:* 2 business days for a **Domestic Transaction** (glossary pp.865, 911: the card's issuer is in the country where the merchant outlet is), per §11.3.2 Table 11-2 footnote 2 (p.677) and §11.3.3 Table 11-3 footnote 4 (p.680); otherwise 30 calendar days.
  - *Mastercard:* "within two-business days" for a **Nigeria domestic transaction (per Mastercard)** in each Chapter 2 second-presentment time frame, with no start point stated; otherwise 45 calendar days. **Open citation:** the Chargeback Guide doesn't define "domestic"; it points to the Mastercard Rules' Definitions chapter, which isn't in this corpus.

**Answer-key format additions** (backward compatible; the dev set re-scores identically):
- `expected_family` may list **two acceptable reason codes** where the facts genuinely support both (9 cases, e.g. a refund withheld after a return: 13.6 or 13.3). Used for real ambiguity only, not near-miss guesses.
- `general_sections`: **general rules** that also count as a correct strict answer, e.g. §11.3.1 "An Issuer must not initiate a Dispute for the same Transaction more than once" for a repeat dispute, and §11.5.1 dispute-amount rules for partial-delivery cases.
- `retrieval_scored: false`: cases where **no reason code is the right answer** (e.g. charged at registration under disclosed terms). They stay in the set for the later answer-quality and "I don't know" evals.
- The eval adds slices **by author** (Claude vs owner) and **network named in the text vs not**.

**Rules:** the holdout is not run until it's complete and reviewed; its results go to `evals/results/holdout/` with their own `summary_holdout.csv`; and they are **never used to design changes**. Version A will be re-created from the v1 commit (`b89f08b`) in a separate copy of the repo so all five versions can be compared on the same cases.

```powershell
python evals/check_test_cases.py evals/test_cases_holdout.jsonl   # validate + review sheet; no search
python evals/run_evals.py --holdout                               # only once the set is complete
```

### Holdout results: versions A–E (run once, on frozen code)

Run on 9 December 2026 from git tag **`holdout-baseline-frozen`** (retrieval code unchanged since dev run E, all 92 cases approved). Version A was rebuilt from the v1 commit `b89f08b` in a separate worktree. The only code change after tagging was a scorer crash fix (sorting a cross-network case in the report breakdown), with no effect on scoring or retrieval. 62 retrieval-scored cases; 18 refuse cases; the 10 clarify / partial-refuse / safety-refuse cases are kept for answer-stage evals.

**Which row is the product number.** Real dispute notifications from processors state the card scheme ("Card scheme: VISA", "Mastercard chargeback…"), so the app asks for it: a **Card network** field (Visa / Mastercard / Not sure) on the Search tab, with auto-detect only for "Not sure". The realistic product number is therefore the **network supplied** row (the eval's `oracle` config). It assumes the user picks the network correctly from the notification; the **detected from text** rows show what happens when they choose "Not sure" on a notice that doesn't say.

*Network supplied by the user (product setting):*

| Version | Family hit@5 | Strict hit@1 | Strict hit@5 | Strict MRR | Reason code @1 |
|---|---|---|---|---|---|
| A · v1 · dense | 0.53 | 0.08 | 0.27 | 0.16 | 0.37 |
| B · v2 · dense | 0.55 | 0.10 | 0.31 | 0.18 | 0.37 |
| C · v2 · hybrid | 0.63 | 0.14 | 0.42 | 0.24 | 0.43 |
| D · v2 · twostep-1 | 0.60 | 0.43 | 0.48 | 0.46 | 0.43 |
| **E · v2 · twostep-2** | **0.61** | **0.43** | **0.61** | **0.50** | **0.43** |

*Network detected from the notice text (fallback when the user picks "Not sure"):*

| Version | Family hit@5 | Strict hit@1 | Strict hit@5 | Strict MRR | Reason code @1 |
|---|---|---|---|---|---|
| A · v1 · dense | 0.37 | 0.02 | 0.16 | 0.08 | 0.16 |
| B · v2 · dense | 0.37 | 0.03 | 0.19 | 0.11 | 0.16 |
| C · v2 · hybrid | 0.47 | 0.13 | 0.29 | 0.19 | 0.32 |
| D · v2 · twostep-1 | 0.40 | 0.32 | 0.35 | 0.35 | 0.32 |
| E · v2 · twostep-2 | 0.42 | 0.32 | 0.42 | 0.36 | 0.32 |

**Dev vs holdout (version E):** strict hit@5 **0.92 → 0.61** with the network supplied (0.42 detected); reason code @1 **0.72 → 0.43** (0.32 detected).

What the holdout says:
1. **Every improvement holds in direction, not in size.** Strict hit@5 still rises A → E under both settings (0.27 → 0.61 supplied; 0.16 → 0.42 detected), so hybrid search and the two-step lookup help on unseen cases too, but the dev numbers overstated the level by about 30 points even with the network supplied.
2. **The free network filter doesn't generalise, so the app asks instead.** On dev, detecting the network from the text matched a perfect detector. On the holdout, 51 of 62 scored notices don't name the network. That is why the network is a user field rather than a guess (a product change, not a retriever change).
3. **Plain-language, network-unnamed notices are the hard case.** Claude-written holdout cases score 0.82 (close to dev); owner-written ones 0.33 (0.57 with the network known). The two slices overlap almost exactly, since the owner's cases are the ones that don't name the network, so this set can't separate "written by someone else" from "doesn't say the network".
4. **Reason-code identification is the bottleneck** (0.32), as dev suggested, and much worse on unseen wording.
5. **Abstention:** refuse cases' top-1 similarity (median 0.74) is indistinguishable from in-scope cases (0.73); "I don't know" needs explicit rules, not a score threshold.

### v4 candidates: designed on the expanded dev set, decision rule fixed before the holdout run

The dev set was expanded to 55 cases (45 retrieval-scored) with 25 plain-language notices written by the project owner (N01–N25), checked against the holdout by a leak guard. Three candidates were built in behind options, with v3 kept as the default until the rule below decided (it adopted v4; see the result below):

- **stated-code:** if the notice names a reason code (Visa 10.1–13.9, Mastercard 48xx), that code's families are ranked first.
- **rrf-k10:** reason-code families are ranked by Σ 1/(10 + best rank in each list), so a #1 in one search counts far more than middling ranks in both.
- **sentence chunks (chunker `v3-sentence`):** long sections are split at sentence ends; mid-sentence splits drop from 925 to 15. Built into its own store (`python src/ingest.py --chunker v3`).

*Dev results (45 scored cases; network supplied unless noted):*

| Configuration | Strict hit@1 | Strict hit@5 | Strict MRR | Reason code @1 | Strict hit@5, detected |
|---|---|---|---|---|---|
| v3 (current) | 0.51 | 0.71 | 0.59 | 0.51 | 0.64 |
| + stated-code | 0.53 | 0.71 | 0.60 | 0.53 | 0.64 |
| + rrf-k10 | 0.58 | 0.69 | 0.62 | 0.58 | 0.58 |
| + sentence chunks | 0.44 | 0.69 | 0.53 | 0.44 | 0.56 |
| rrf-k10 + sentence | 0.58 | 0.76 | 0.64 | 0.58 | 0.60 |
| **v4 = all three** | **0.58** | **0.76** | **0.64** | **0.58** | 0.60 |

- The **stated-code rule had no effect on dev beyond one original case**: none of the 20 new notices names a code, and v4 equals rrf-k10 + sentence. It is kept because real processor notifications usually state the code.
- **Neither of the other two fixes helps alone; together they do** (strict hit@5 0.71 → 0.76; the owner's new cases 0.45 → 0.60). A combined-only gain is fragile, hence the holdout check.
- Caveat: the vector index is approximate, so two builds of identical chunks can differ on borderline queries. A rebuilt v3 store moved one dev case in one cell ("sentence chunks, detected": 0.53 in the exploratory build, 0.56 in the project build). The project build is the record.

**Decision rule (committed before the holdout run):** adopt v4 only if, on the holdout,
1. strict hit@5 **with the network supplied is higher than v3's 0.61**, **and**
2. strict hit@5 **with the network detected drops by no more than 0.05** from v3's 0.42 (i.e. stays at or above 0.37).

Otherwise keep v3 and report v4 as tried and rejected. The holdout run is a single run from tag `holdout-v4-frozen`, aggregate-only (no per-case output), with one row per fix alone, rrf-k10 + sentence, and v4.

### v4 holdout result: adopted (run once, 2026-12-09, from tag `holdout-v4-frozen`)

*Holdout (62 scored cases). Aggregate-only: the result files hold no per-case rows.*

| Configuration | Strict hit@1 | **Strict hit@5** | Strict MRR | Reason code @1 | **Strict hit@5, detected** | Reason code @1, detected |
|---|---|---|---|---|---|---|
| v3 baseline (re-run; reproduces the frozen 0.61 / 0.42) | 0.43 | 0.61 | 0.50 | 0.43 | 0.42 | 0.32 |
| + stated-code | 0.43 | 0.61 | 0.50 | 0.43 | 0.42 | 0.32 |
| + rrf-k10 | 0.47 | 0.66 | 0.54 | 0.47 | 0.45 | 0.29 |
| + sentence chunks | 0.43 | 0.65 | 0.51 | 0.43 | 0.42 | 0.24 |
| rrf-k10 + sentence | 0.52 | 0.66 | 0.57 | 0.52 | 0.45 | 0.26 |
| **v4 = all three** | **0.52** | **0.66** | **0.57** | **0.52** | **0.45** | 0.26 |

**Decision: ADOPT v4.** Rule 1: 0.66 > 0.61 ✔. Rule 2: 0.45 ≥ 0.37 ✔ (detected went up, not down). v4 is now the default in `search()`, the eval script and the app; v3 remains available with `--store v2 --family-rank rrf --no-stated-code`.

What the run says, honestly:
- **The gain is real but small:** +0.05 strict hit@5 is 3 more cases out of 62. Reason code @1 rose more (0.43 → 0.52), so the right code is first more often.
- **Unlike dev, each fix helps a little on its own** on the holdout (rrf-k10 0.66, sentence 0.65); together they don't add up further at hit@5, only at hit@1.
- **Stated-code had no effect on either set.** Kept because real processor notifications state the code; the test notices mostly don't.
- **One metric got worse:** with the network detected, reason code @1 fell from 0.32 to 0.26 even though strict hit@5 rose. With the network supplied (how the app works) it rose. Worth watching, not a blocker under the rule.
- This holdout has now informed one adopt/reject decision, so it's no longer a fully untouched test. The rule was fixed beforehand and no case was inspected, which limits the damage; a fresh holdout would be needed for an unbiased v5 claim.

## Retrieval eval (step 5)

```powershell
python evals/run_evals.py                                # v4 (default): two-step, expand 2, ~20 s, no API key
python evals/run_evals.py --store v2 --family-rank rrf --no-stated-code   # v3, for comparison
python evals/run_evals.py --retriever twostep --expand 1
python evals/run_evals.py --retriever hybrid             # v2, for comparison
python evals/run_evals.py --retriever dense              # v1, for comparison
```

Each run writes `evals/results/retrieval_<date>_<chunker>_<retriever>.json` and appends to `evals/results/summary.csv` (the version log).

The query is each notice's text as written; we check the top 10 distinct sections. **Family** = right reason-code area found; **strict** = an exact section the merchant needs (response requirements / invalid-dispute grounds / second-presentment branch). **hit@k** = share of cases with a correct section in the top k; **MRR** rewards ranking it high (1st = 1, 2nd = ½ …). With 25 cases, **one case = 4 points**, so differences under ~8 points are within noise.

### Version history (25 in-scope cases, network detected from the notice text)

| Run | Change | Family hit@5 | Family MRR | Strict hit@1 | Strict hit@5 | Strict MRR | Reason code @1 |
|---|---|---|---|---|---|---|---|
| A · `v1-section` · dense | baseline | 0.80 | 0.61 | 0.16 | 0.52 | 0.29 | — |
| B · `v2-section` · dense | Mastercard heading fix only | 0.80 | 0.61 | 0.16 | 0.52 | 0.29 | — |
| C · `v2-section` · hybrid | + keyword (BM25) search fused with embeddings | 0.92 | 0.77 | 0.24 | 0.52 | 0.36 | 0.72* |
| D · `v2-section` · twostep-1 | + merchant rules of the top reason code looked up from structure | 0.92 | 0.78 | 0.72 | 0.76 | 0.74 | 0.72 |
| **E · `v2-section` · twostep-2** (default) | same, for the top 2 reason codes | **0.92** | **0.80** | **0.72** | **0.92** | **0.79** | 0.72 |

\*Reason code @1 = the first reason-code family in the results is the labelled one. It was added with v3; C's value is the same because two-step reads its reason codes from C's ranking.

| Slice | A → E family hit@5 | A → E strict hit@5 | A → E strict MRR |
|---|---|---|---|
| Visa (14) | 0.93 → 1.00 | 0.71 → **1.00** | 0.40 → 0.86 |
| Mastercard (11) | 0.64 → 0.82 | 0.27 → **0.82** | 0.14 → 0.71 |
| Explicit notices (15) | 0.93 → 0.93 | 0.67 → **0.93** | 0.37 → 0.85 |
| Described notices (10) | 0.60 → 0.90 | 0.30 → **0.90** | 0.17 → 0.70 |

**What each change did:**
- **B, heading fix:** corrected 11 of 836 Mastercard sections that started a few lines early. No measurable effect on retrieval, as predicted before the run. Kept for correctness, logged separately so it can't take credit for C.
- **C, hybrid search:** the clear win for *finding the right reason code*. Family hit@5 rose 12 points, every Visa case now finds its condition in the top 5, and Mastercard rose 18 points. Keyword matching rewards exact terms ("4853", "Not Provided", "key-entered") that embeddings blur across near-identical sections. Example: M07 quotes "Goods or Services Not Provided" and went from not found in the top 10 to rank 3.
- **The strict score barely moved at hit@5** (0.52 → 0.52) although MRR and hit@10 improved. Search now finds the right *reason code* almost every time but still often ranks the issuer-side text ("Dispute Reasons", "Issuer Chargeback") above the merchant-response rules. Better search alone won't close this gap, which motivates v3: once the reason code is found, fetch its merchant-response sections from the rulebook's structure.
- Two cases dropped below rank 5 on the strict measure (V12 strict 3 → 7; described-notice strict hit@5 0.30 → 0.20), while their MRR still rose. This is reported, not hidden.
- **D and E, two-step lookup:** the big win for *what the merchant needs*. Search is still used to identify the reason code, but the merchant-response rules are then fetched from the rulebook's structure instead of hoping search ranks them. The structural rule recovers 25/25 of the human-approved reason-code families and matches every approved Visa label exactly. Strict hit@5 rose 0.52 → 0.92 and strict MRR 0.36 → 0.79; every Visa case now gets its exact merchant rules in the top 5, Mastercard rose 0.36 → 0.82, and plain-language notices 0.20 → 0.90.
- **Why two reason codes (E) is the default, not one (D):** strict hit@5 0.92 vs 0.76, with the same reason-code accuracy. The 7 cases where the first guess is wrong are near neighbours (Visa 10.3 vs 10.4 card-present vs card-absent; 12.6 vs 13.9 on the word "cash"; 13.3 vs 13.5; Mastercard sibling sub-types). Showing the merchant rules for the top two candidates catches most of them. The cost is that 4 of the top 5 slots are looked-up rules, so the reviewer must see which reason code each belongs to (the citation shows it).
- **Strict hit@1 = reason code @1 = 0.72** in both D and E, as expected when looked-up rules come first: the first result is right exactly when the first reason-code guess is right. **Reason-code identification is now the bottleneck.** The 2 remaining strict misses (M07, M10) are both cases where the right reason code was ranked 3rd or lower.
- *Sanity check:* before the run, structure alone was estimated to cap D at 0.72. D scored 0.76 because in M07 the right section was still found by plain search in a later slot. Checked and explained, not a bug.

**Earlier findings that still hold:**
1. **A free keyword network filter** matched a perfect (oracle) detector on this set, so an LLM isn't needed for network detection yet. With hybrid search, the filter gives the best MRR, though hit@5 flips for two cases right at the cut-off.
2. **Plain-language notices were much harder** with search alone (strict hit@5 0.20 vs 0.73 in run C). Two-step closes most of this gap (0.90 vs 0.93 in run E).
3. **Abstention preview:** the top-1 embedding similarity of should-abstain notices (0.71–0.75) overlaps in-scope ones (0.72–0.88), so a score threshold alone can't produce "I don't know". Abstention needs explicit rules, e.g. an unsupported network or unknown reason code.


## Source documents (not included)

The rulebooks are third-party copyrighted documents, so this repo doesn't include them. Download the public versions yourself and put the PDFs in `data/raw/` with these exact filenames. All eval results in this repo were measured against these editions:

| Document | Edition | Pages | Filename in `data/raw/` |
|---|---|---|---|
| Visa Core Rules and Visa Product and Service Rules | 24 October 2026 | 936 | `visa-core-rules-2026-10-24.pdf` |
| Mastercard Chargeback Guide, Merchant Edition | 13 May 2025 | 1,153 | `mastercard-chargeback-guide-2025-05-13.pdf` |

- **Visa**: [usa.visa.com, visa-rules-public.pdf](https://usa.visa.com/dam/VCOM/download/about-visa/visa-rules-public.pdf)
- **Mastercard**: [mastercard.us, chargeback-guide.pdf](https://www.mastercard.us/content/dam/public/mastercardcom/na/global-site/documents/chargeback-guide.pdf). A 19 May 2026 edition exists but couldn't be downloaded when this project started; see Future tasks.

Note that the editions differ: Visa is current, Mastercard is one release behind. Test case labels for Mastercard cite the 2025 section numbers.

`data/raw/`, `data/processed/` and the local vector store are all gitignored.

## Layout

```
data/raw/            rulebook PDFs (gitignored)
data/processed/      chunks (gitignored)
src/ingest.py        load, chunk, embed
src/retrieve.py      search
src/answer.py        prompt, model call, cited answer
evals/test_cases.jsonl   synthetic, labelled dispute notices
evals/run_evals.py   runs the eval suite
evals/results/       one results file per run
app.py               Streamlit app: Search and Review tabs
evals/check_citations.py   checks every quoted citation against its cited PDF page
evals/tools/         label-maintenance scripts (rerun-safe)
.githooks/pre-commit runs the label validator and citation check before each commit
```

## Test data

All test cases are synthetic. No real merchant, cardholder or employer data.
