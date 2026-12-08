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

Steps 1–3 done: skeleton, ingest (4,187 chunks) and local search. Next: the labelled test set.

## Roadmap

The first phase runs entirely offline, with **no API key and no paid calls**. Embeddings run locally and retrieval is scored against hand-labelled answers, so no LLM is involved until answer generation.

| Step | What | Needs API key? |
|---|---|---|
| 2 ✅ | **Ingest**: extract PDF text, split into chunks by rule section, embed locally (`BAAI/bge-small-en-v1.5`), store in ChromaDB | No |
| 3 ✅ | **Retrieve**: search the store for the rule sections most relevant to a dispute notice | No |
| 4 | **Test set**: synthetic dispute notices with labelled network, reason code, deadline, evidence and rule section in `evals/test_cases.jsonl` | No |
| 5 | **Retrieval evals**: hit rate @k and MRR against the labelled sections, results logged by version in `evals/results/` | No |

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
