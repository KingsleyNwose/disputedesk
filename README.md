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

Steps 1–5 done: skeleton, ingest (4,187 chunks), local search, a 30-case human-approved test set, and the baseline retrieval eval. Next: first retrieval improvement, measured before/after.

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

## Run ingest (step 2)

```powershell
python src/ingest.py             # chunk both rulebooks, embed locally, store in chroma/
python src/ingest.py --no-embed  # chunk only, write data/processed/chunks.jsonl (for checking chunking)
```

Each chunk is one rule section (Visa: one `ID#` rule; Mastercard: one bookmarked section), split into parts of ≤280 words when long, so it fits the embedding model's 512-token limit. Every chunk carries a citation such as `Visa Rules §11.8.4.1, ID# 0030245 (24 October 2026, p.701)`. Rebuilds from scratch on every run. No API key needed.

## Search (step 3)

```powershell
python src/retrieve.py "Cardholder paid for merchandise that was never delivered" --k 5 --network visa
```

Returns the top k *distinct* rule sections (parts of the same section are merged), each with a similarity score and citation. `--network visa|mastercard` restricts results to one rulebook. Runs offline; about 0.05 s per search after a few seconds of loading. From Python: `from retrieve import search`.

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

## Retrieval eval (step 5)

```powershell
python evals/run_evals.py   # ~20 s, no API key; writes evals/results/retrieval_<date>_<chunker>.json and appends summary.csv
```

The query is each notice's text as written; we check the top 10 distinct sections. **Family** = right reason-code area found; **strict** = an exact section the merchant needs (response requirements / invalid-dispute grounds / second-presentment branch). **hit@k** = share of cases with a correct section in the top k; **MRR** rewards ranking it high (1st = 1, 2nd = ½ …).

### Baseline: chunker `v1-section`, 25 in-scope cases

| Network filter | Family hit@5 | Family MRR | Strict hit@5 | Strict MRR |
|---|---|---|---|---|
| none | 0.72 | 0.55 | 0.44 | 0.22 |
| detected from notice text (keyword, no LLM) | **0.80** | **0.61** | **0.52** | **0.29** |
| oracle (labelled network) | 0.80 | 0.61 | 0.52 | 0.29 |

| Slice (detected filter) | n | Family hit@5 | Strict hit@5 |
|---|---|---|---|
| Visa | 14 | 0.93 | 0.71 |
| Mastercard | 11 | 0.64 | 0.27 |
| Explicit notices | 15 | 0.93 | 0.67 |
| Described (plain-language) notices | 10 | 0.60 | 0.30 |

**What the baseline says:**
1. **A free keyword network filter is worth +8 points** and matches a perfect detector on this set, so no LLM is needed for network detection yet. (Caveat: these notices name the network fairly often; real ones may not.)
2. **Search finds the right reason code far more often than the exact merchant rule** (0.80 vs 0.52). Notices describe the cardholder's complaint, which matches the issuer-side text ("Dispute Reasons", "Issuer Chargeback") better than the merchant-side response rules. The response rules sit at a fixed place under each reason code, so they could be looked up from the structure once the reason code is found instead of hoping search ranks them.
3. **Mastercard is the weak spot** (strict 0.27). Three causes are visible in the misses: near-identical rules in other chapters (Single Message System, US-domestic, compliance) outrank the main chapter; sibling sub-types of 4853 get confused (Not Provided vs Not as Described); and some chunks start a few lines early because of the heading bug noted in step 4.
4. **Plain-language notices are much harder** (strict 0.30 vs 0.67), e.g. "paid in cash at the hotel" lands on the ATM *Non-Receipt of Cash* rule.
5. **Abstention preview:** the top-1 similarity of should-abstain notices (0.71–0.75) overlaps in-scope ones (0.72–0.88), so a score threshold alone can't produce "I don't know". Abstention needs explicit rules, e.g. an unsupported network or unknown reason code.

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
app.py               Streamlit UI (later)
```

## Test data

All test cases are synthetic. No real merchant, cardholder or employer data.
