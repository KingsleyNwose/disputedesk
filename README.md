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

Step 1: project skeleton only. No RAG code yet.

## Setup (Windows, Python 3.11+)

```powershell
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env   # then paste your Anthropic API key into .env
```

## Source documents (not included)

The rulebooks are third-party copyrighted documents, so this repo doesn't include them. Download the public versions yourself and put the PDFs in `data/raw/`:

- **Mastercard Chargeback Guide**: search "Mastercard Chargeback Guide Merchant Edition" on mastercard.com.
- **Visa Core Rules and Visa Product and Service Rules**: search for that title on visa.com.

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
