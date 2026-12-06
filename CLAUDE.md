# DisputeDesk — chargeback and dispute assistant

## What this is
A B2B tool for merchants and payment providers. A user pastes or uploads a card dispute notice. The tool:
1. Identifies the card network and reason code (Visa, Mastercard to start).
2. Works out the response deadline.
3. Lists the evidence the network rules require for that reason code.
4. Drafts a response, with every claim citing the exact rule section it came from.
5. Says "I don't know" when the rules don't support an answer, rather than guessing.

A human reviewer always makes the final call. The tool assists, it does not decide.

## Why it exists
Portfolio project for Kingsley Nwose (Senior Product Manager, fintech). It must show, clearly and with numbers:
- **RAG**: retrieval over real, public card network rulebooks, with citations.
- **Evals**: a test set with known right answers, measured retrieval and answer quality, and product decisions made from those numbers.

The eval report is the main deliverable, not the UI.

## How to work with me
- I'm a product manager learning to build as I go. Explain your choices in plain language, briefly, and why you picked one option over another.
- Use plan mode for any step that touches more than one file. Wait for my approval before writing code.
- Keep things simple. Prefer fewer files, fewer dependencies and plain Python over frameworks, unless there's a clear reason.
- After each working step, run it, show me it works, then commit with a clear message and push to GitHub.
- When something fails, tell me what went wrong in one or two sentences before fixing it.

## Tech stack
- Python 3.11+, run on Windows. Use a virtual environment (`.venv`).
- LLM: Anthropic API, model `claude-haiku-5-5` for both the app and the eval grader (cheap). Only try a stronger model as a deliberate comparison in the evals.
- Embeddings: free, local, open source (`sentence-transformers`, e.g. `BAAI/bge-small-en-v1.5`). No paid embedding API.
- Vector store: ChromaDB (local, file-based).
- UI: Streamlit, added only after the RAG pipeline and evals work from the command line.
- Evals: plain Python scripts plus a results CSV/JSON. No eval framework unless we agree to add one.

## Data
- **Source documents**: public rulebooks and guides only, e.g. the Mastercard Chargeback Guide, Visa Core Rules and Visa Product and Service Rules, and public processor dispute docs. Store in `data/raw/`.
- **Do not commit the rulebook PDFs to GitHub.** They are third-party copyrighted documents. `data/raw/` stays in `.gitignore`; the README explains where to download them.
- **Test cases**: synthetic dispute notices written by me, with labelled correct answers (network, reason code, deadline, required evidence, rule section). Stored in `evals/test_cases.jsonl`. No real merchant, customer or former-employer data, ever.

## Evals to build (in this order)
1. **Retrieval**: does search return the right rule section? (hit rate @k, MRR)
2. **Field accuracy**: correct network, reason code and deadline vs labels.
3. **Citation accuracy**: does every cited section exist and actually support the claim?
4. **Faithfulness**: no claims beyond what the retrieved rules say (LLM grader, checked against my own labels on a sample).
5. **Abstention**: on out-of-scope or unsupported cases, does it say it doesn't know?
6. **Cost and latency**: cost per dispute and seconds per dispute.

Every change to chunking, retrieval or prompts is re-run against the full eval set, and results are logged by version so we can show before/after.

## Rules
- Never commit secrets. API key lives in `.env`, and `.env` is in `.gitignore` before the first commit.
- Never print or log the API key.
- Keep quoted rule text in outputs short; cite section numbers rather than reproducing long passages.

## Project layout (target)
```
data/raw/          # rulebook PDFs (gitignored)
data/processed/    # chunks
src/ingest.py      # load + chunk + embed
src/retrieve.py    # search
src/answer.py      # build prompt, call model, format cited answer
evals/test_cases.jsonl
evals/run_evals.py
evals/results/     # one file per run, versioned
app.py             # Streamlit UI (later)
README.md
```
