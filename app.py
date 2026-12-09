"""DisputeDesk — local app.

Start (Windows, from the project folder):
    .venv\\Scripts\\python -m streamlit run app.py

Search tab: paste a dispute notice and see the retrieved rule sections (score, network, section, pages).
Review tab: browse every labelled test case, with each quoted citation's PDF page rendered and the quote
highlighted, and each expected section's first page shown.
No API key or API calls: search uses the local embedding model and keyword index.
"""

import json
import re
import sys
import time
from pathlib import Path

import pymupdf  # renders PDF pages and highlights text
import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evals"))

from check_citations import PDFS, QUOTE, cited_pages, docs_for, fields, norm, page_text  # noqa: E402
from check_test_cases import families, strict_targets  # noqa: E402

CASE_FILES = {"Holdout (92)": ROOT / "evals" / "test_cases_holdout.jsonl",
              "Dev (30)": ROOT / "evals" / "test_cases.jsonl"}
CHUNKS = ROOT / "data" / "processed" / "chunks.jsonl"

st.set_page_config(page_title="DisputeDesk", page_icon="⚖️", layout="wide")


# ----------------------------------------------------------------------------- data (cached)

@st.cache_resource(show_spinner="Loading the embedding model and search index (first time only)…")
def search_backend():
    import retrieve
    retrieve._load()
    retrieve._structure()
    from run_evals import detect_network
    return retrieve, detect_network


@st.cache_data
def load_cases(path):
    return [json.loads(l) for l in Path(path).open(encoding="utf-8") if l.strip()]


@st.cache_data
def section_index():
    """section_id -> (doc, first page, opening words of the section body)."""
    idx = {}
    for line in CHUNKS.open(encoding="utf-8"):
        c = json.loads(line)
        if c["section_id"] in idx:
            continue
        body = c["text"].split("\n", 1)[-1]
        idx[c["section_id"]] = (c["doc"], c["page_start"], " ".join(body.split()[:8]), c["citation"])
    return idx


@st.cache_data(show_spinner=False)
def render_page(doc, page, terms):
    """PNG of a PDF page with each term highlighted; returns (png bytes, terms found)."""
    pdf = pymupdf.open(str(PDFS[doc]))
    pg = pdf[page - 1]
    hit = []
    for term in terms:
        rects = find_rects(pg, term)
        if rects:
            hit.append(term)
            for r in rects:
                pg.add_highlight_annot(r)
    png = pg.get_pixmap(matrix=pymupdf.Matrix(1.6, 1.6), annots=True).tobytes("png")
    pdf.close()
    return png, hit


def find_rects(pg, term):
    """Highlight areas for a quote; long quotes that wrap oddly fall back to shorter leading runs of words."""
    words = term.split()
    for n in (len(words), 12, 8, 5):
        if n > len(words) or n < 3 and len(words) >= 3:
            continue
        rects = pg.search_for(" ".join(words[:n]))
        if rects:
            return rects
    return []


def page_for_quote(quote, docs, pages):
    """(doc, page) where the quote's text is found, else the first cited page."""
    q = norm(quote)
    for doc in docs:
        for p in pages:
            if q[:60] in page_text(doc, p):
                return doc, p, True
    return docs[0], pages[0], False


# ------------------------------------------------------------------------------------- search

def search_tab():
    st.subheader("Search the rulebooks")
    st.caption("Paste a dispute notice. Runs locally: no API key, no data leaves this computer.")
    notice = st.text_area("Dispute notice", height=140, key="notice", placeholder="e.g. Visa dispute 13.1 — cardholder says the order never arrived…")
    # The processor's dispute notification states the card scheme, so ask for it rather than guess.
    # Holdout: strict hit@5 0.61 with the network supplied vs 0.42 when it has to be detected from the text.
    net_choice = st.segmented_control(
        "Card network", ["Visa", "Mastercard", "Not sure"], default="Not sure", key="card_network",
        help="Shown on the processor's dispute notification, e.g. 'Visa' or 'Mastercard'. "
             "Choose 'Not sure' only if it isn't stated; results are less reliable then.")
    c2, c3 = st.columns([4, 1])
    retriever = c2.selectbox("Retriever", ["twostep", "hybrid", "dense"],
                             help="twostep (v3, default): search finds the reason code, then its merchant-response rules "
                                  "are looked up from the rulebook structure. hybrid (v2): keyword + embedding search. "
                                  "dense (v1): embedding search only.")
    k = c3.number_input("Results", 3, 15, 5)
    if not st.button("Search", type="primary", key="search") or not notice.strip():
        return
    retrieve, detect_network = search_backend()
    if net_choice in ("Visa", "Mastercard"):
        network = net_choice.lower()
    else:  # "Not sure", or the control was cleared: fall back to detecting the network from the text
        network = detect_network(notice)
        if network:
            st.info(f"Network detected from the notice text: **{network.title()}**. "
                    "Pick it above if the processor notification confirms it.", title="Network not chosen")
        else:
            st.warning("The notice doesn't name the network, so both rulebooks are searched. Results are less "
                       "reliable; check the processor notification for the scheme and pick it above.",
                       title="Network not stated: searching both")
    t0 = time.time()
    results = retrieve.search(notice, k=int(k), network=network, retriever=retriever)
    st.caption(f"{len(results)} sections in {time.time() - t0:.2f}s · retriever `{retriever}`")

    rows = [{"Rank": r["rank"],
             "Score": None if r["score"] is None else round(r["score"], 4),  # blank = looked up (see Source)
             "Source": r["source"], "Network": r["doc"].title(),
             "Section / citation": r["citation"],
             "Reason-code family": (r["family"] or "—").split(" > ")[-1]} for r in results]
    st.dataframe(rows, hide_index=True, width="stretch",
                 alt=f"{len(rows)} rule sections ranked for this notice; top result: {rows[0]['Section / citation'] if rows else 'none'}",
                 column_config={"Score": st.column_config.NumberColumn(
                     "Score", format="%.4f", help="Blank for rules looked up from the rulebook structure (see Source)")})
    for r in results:
        with st.expander(f"{r['rank']}. {r['citation']}"):
            st.caption(r["section_path"])
            st.write(r["text"].split("\n", 1)[-1])


# ------------------------------------------------------------------------------------- review

def label_line(c):
    return f"{c['id']} · {c.get('network') or 'no network'} · {c.get('reason_code') or '—'} · {c.get('expected_behaviour', 'answer' if c.get('in_scope') else 'refuse')}"


def review_tab():
    st.subheader("Review labels against the PDFs")
    which = st.radio("Test set", list(CASE_FILES), horizontal=True)
    cases = load_cases(str(CASE_FILES[which]))
    f1, f2, f3, f4 = st.columns(4)
    behaviours = sorted({c.get("expected_behaviour", "answer" if c["in_scope"] else "refuse") for c in cases})
    beh = f1.multiselect("Behaviour", behaviours, default=behaviours)
    nets = sorted({str(c.get("network")) for c in cases})
    net = f2.multiselect("Network", nets, default=nets)
    author = f3.selectbox("Author", ["All", "Claude (H / dev)", "Kingsley (K)"])
    only_quotes = f4.checkbox("Only cases with quoted citations")
    shown = [c for c in cases
             if c.get("expected_behaviour", "answer" if c["in_scope"] else "refuse") in beh
             and str(c.get("network")) in net
             and (author == "All" or (author.startswith("Kingsley") == c["id"].startswith("K")))
             and (not only_quotes or any(QUOTE.search(t) and cited_pages(t) for _, t in fields(c)))]
    if not shown:
        st.info("No cases match these filters.")
        return
    by_label = {label_line(c): c for c in shown}
    case = by_label[st.selectbox(f"Case ({len(shown)} shown)", list(by_label), key="case_select")]

    left, right = st.columns([1, 1])
    with left:
        st.markdown(f"**Notice** · review: `{case.get('review')}`" + (f" · from {case['source_id']}" if case.get("source_id") else ""))
        st.info(case["notice"])
        st.markdown(f"**Expected behaviour:** `{case.get('expected_behaviour', 'answer' if case['in_scope'] else 'refuse')}`")
        if case.get("owner_guess"):
            st.markdown(f"**Kingsley's guess:** {case['owner_guess']}")
        st.markdown(f"**Label:** {case.get('reason_code') or 'no reason code'} — {case.get('condition_name') or '—'}")
        fams = families(case)
        if fams:
            st.markdown("**Reason-code family" + ("ies (any of)" if len(fams) > 1 else "") + ":** " +
                        " · ".join(f"`{f.split(' > ')[-1]}`" for f in fams))
        d = case.get("response_deadline")
        if d:
            st.markdown("**Response deadline:**")
            for o in d.get("options") or [d]:
                start = f"from {o['from']}" if o.get("from") else "(start point as worded)"
                date = f" → **{o['date']}**" if o.get("date") else ""
                st.markdown(f"- **{o.get('condition', 'Deadline')}:** {o['days']} {o.get('unit', 'calendar days')} {start}{date}  \n"
                            f"  <small>{o['citation']}</small>", unsafe_allow_html=True)
                if o.get("open_citation"):
                    st.warning(o["open_citation"])
            if d.get("pass_rule"):
                st.caption(f"Pass rule: {d['pass_rule']}")
        if case.get("required_evidence"):
            st.markdown("**Required evidence (any one, unless stated):**")
            for e in case["required_evidence"]:
                st.markdown(f"- {e}")
        if case.get("notes"):
            st.markdown(f"**Notes:** {case['notes']}")

    with right:
        quotes = []
        for name, text in fields(case):
            pages = cited_pages(text)
            if pages:
                for m in QUOTE.finditer(text):
                    quotes.append((name, m.group(1) or m.group(2), docs_for(text), pages))
        st.markdown(f"**Quoted citations ({len(quotes)})**")
        if not quotes:
            st.caption("This case has no quoted citations.")
        for name, quote, docs, pages in quotes:
            doc, page, ok = page_for_quote(quote, docs, pages)
            png, hit = render_page(doc, page, (quote,))
            label = f"{doc.title()} p.{page} · {name}"
            if ok and hit:
                st.success(f"{label} — quote found and highlighted")
            elif ok:
                st.warning(f"{label} — quote found in the page text but the highlighter couldn't place it")
            else:
                st.error(f"{label} — quote NOT found on cited page(s) {pages}")
            with st.expander(f"“{quote[:90]}{'…' if len(quote) > 90 else ''}”", expanded=len(quotes) <= 2):
                st.image(png, width="stretch",
                         alt=f"{doc.title()} rulebook page {page} with the quoted text highlighted: {quote[:120]}")

        idx = section_index()
        targets = [s for s in strict_targets(case)]
        if targets:
            st.markdown(f"**Expected sections ({len(targets)})**")
        for sid in targets:
            if sid not in idx:
                st.error(f"Section not found in chunks: {sid}")
                continue
            doc, page, opening, citation = idx[sid]
            with st.expander(citation):
                png, hit = render_page(doc, page, (opening,))
                st.caption(f"{doc.title()} p.{page} — opening line " + ("highlighted" if hit else "(not highlighted)"))
                st.image(png, width="stretch",
                         alt=f"{doc.title()} rulebook page {page}, start of expected section {citation}")


# --------------------------------------------------------------------------------------- main

st.title("DisputeDesk")
st.caption("Chargeback and dispute assistant · Visa Core Rules (24 Oct 2026) · Mastercard Chargeback Guide (13 May 2025) · "
           "a human reviewer always makes the final call")
missing = [str(p.name) for p in PDFS.values() if not p.exists()]
if missing:
    st.error(f"Rulebook PDFs not found in data/raw/: {', '.join(missing)}. See README 'Source documents'.")
    st.stop()
tab_search, tab_review = st.tabs(["🔎 Search", "📋 Review"])
with tab_search:
    search_tab()
with tab_review:
    review_tab()
