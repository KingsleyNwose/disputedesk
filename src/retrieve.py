"""Search the vector store for the rule sections most relevant to a dispute.

Usage:
    python src/retrieve.py "cardholder says they never received the goods" --k 5 --network visa
    python src/retrieve.py "..." --retriever hybrid     # v2: keyword + embedding search only
    python src/retrieve.py "..." --retriever dense      # v1: embedding search only

Default is twostep (v3): hybrid search (BM25 keyword + embedding, fused by reciprocal rank) finds the
likely reason codes; the merchant-response sections of the top 2 are then looked up from the
rulebook's structure and listed first, marked source=structure.
No API key or paid API calls: the query is embedded with the same local model used by ingest.
"""

import os

# The model is already cached by ingest, so never call Hugging Face at query time.
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_VERBOSITY", "error")       # hide "Could not reach the Hub" notice
os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")

import argparse
import json
import math
import re
import sys
import time
from collections import Counter
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ingest import COLLECTION, EMBED_MODEL, STORES  # noqa: E402  (single source of truth)

# bge models expect this prefix on queries (not on documents).
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
NETWORKS = ("visa", "mastercard")
FAMILY_RANKS = ("rrf", "rrf10")
# v4 defaults, adopted 2026-12-09 by the pre-committed holdout decision rule (see README).
# v3 behaviour = store="v2", family_rank="rrf", stated_code=False.
DEFAULT_STORE = "v3"  # chunker v3-sentence (build with: python src/ingest.py --chunker v3)
DEFAULT_FAMILY_RANK = "rrf10"
DEFAULT_STATED_CODE = True


@lru_cache(maxsize=1)
def _model():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(EMBED_MODEL)


@lru_cache(maxsize=None)
def _load(store=DEFAULT_STORE):
    """Load the embedding model (once) and the given store's Chroma collection (once per store)."""
    import chromadb
    from chromadb.config import Settings

    client = chromadb.PersistentClient(path=str(STORES[store][1]), settings=Settings(anonymized_telemetry=False))
    return _model(), client.get_collection(COLLECTION)


RETRIEVERS = ("hybrid", "dense", "twostep")
FUSION_DEPTH = 60  # sections taken from each retriever before fusing
RRF_K = 60         # standard reciprocal-rank-fusion constant


def _hit(meta, text, score):
    return {"score": score, "citation": meta["citation"], "doc": meta["doc"], "section_id": meta["section_id"],
            "section_num": meta["section_num"], "section_path": meta["section_path"], "text": text}


def _dense(query, network, depth, store=DEFAULT_STORE):
    """Embedding search: up to `depth` distinct sections, best-scoring part of each."""
    model, col = _load(store)
    vec = model.encode([QUERY_PREFIX + query], normalize_embeddings=True).tolist()
    res = col.query(query_embeddings=vec, n_results=depth * 4,  # over-fetch: parts of one section rank together
                    where={"doc": network} if network else None)
    out, seen = [], set()
    for md, text, dist in zip(res["metadatas"][0], res["documents"][0], res["distances"][0]):
        if md["section_id"] not in seen:
            seen.add(md["section_id"])
            out.append(_hit(md, text, round(1 - dist, 4)))  # cosine similarity
        if len(out) == depth:
            break
    return out


# ------------------------------------------------------------------ BM25 (keyword) search

TOKEN = re.compile(r"[a-z0-9]+")


@lru_cache(maxsize=None)
def _bm25_index(store=DEFAULT_STORE):
    """Build an in-memory BM25 index over the store's chunks file (same chunks as its vector store)."""
    chunks = [json.loads(l) for l in STORES[store][0].open(encoding="utf-8")]
    tfs = [Counter(TOKEN.findall(c["text"].lower())) for c in chunks]
    lengths = [sum(tf.values()) for tf in tfs]
    df = Counter(w for tf in tfs for w in tf)
    n = len(chunks)
    idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}
    return chunks, tfs, lengths, sum(lengths) / n, idf


def _bm25(query, network, depth, k1=1.2, b=0.75, store=DEFAULT_STORE):
    """Keyword search with standard BM25 scoring: up to `depth` distinct sections."""
    chunks, tfs, lengths, avg_len, idf = _bm25_index(store)
    terms = set(TOKEN.findall(query.lower()))
    scored = []
    for c, tf, length in zip(chunks, tfs, lengths):
        if network and c["doc"] != network:
            continue
        s = sum(idf[w] * tf[w] * (k1 + 1) / (tf[w] + k1 * (1 - b + b * length / avg_len)) for w in terms if w in tf)
        if s > 0:
            scored.append((s, c))
    scored.sort(key=lambda x: -x[0])
    out, seen = [], set()
    for s, c in scored:
        if c["section_id"] not in seen:
            seen.add(c["section_id"])
            out.append(_hit(c, c["text"], round(s, 4)))
        if len(out) == depth:
            break
    return out


def _fuse(*ranked_lists):
    """Reciprocal rank fusion: each section scores sum(1 / (RRF_K + rank)) over the lists it appears in."""
    scores, best = {}, {}
    for lst in ranked_lists:
        for rank, hit in enumerate(lst, 1):
            sid = hit["section_id"]
            scores[sid] = scores.get(sid, 0) + 1 / (RRF_K + rank)
            best.setdefault(sid, hit)
    order = sorted(scores, key=lambda sid: -scores[sid])
    return [{**best[sid], "score": round(scores[sid], 5)} for sid in order]


# ------------------------------------------------------- rulebook structure (for two-step lookup)

VISA_CONDITION = re.compile(r"^(11\.\d+\.\d+)\.\d+ Dispute Condition [\d.]+:")
VISA_RESPONSE = re.compile(r"must provide the following documentation or certification for a "
                           r"(Dispute Response|pre-Arbitration attempt)", re.I)
VISA_INVALID = re.compile(r"Invalid Disputes|A Dispute is invalid under Dispute Condition", re.I)
SECOND_PRESENTMENT = " > Acquirer Second Presentment"


@lru_cache(maxsize=None)
def _structure(store=DEFAULT_STORE):
    """Map reason-code families to the sections a merchant needs, using only the rulebook's structure.

    A family is a Visa dispute condition (e.g. 11.11.2 = 13.1) or a Mastercard section that has an
    'Acquirer Second Presentment' child. Merchant sections are found by heading/text, not by number.
    """
    chunks = _bm25_index(store)[0]
    first = {}  # section_id -> first chunk of that section
    for c in chunks:
        first.setdefault(c["section_id"], c)

    visa, mc = {}, {}
    for sid, c in first.items():
        if c["doc"] == "visa":
            m = VISA_CONDITION.match(c["section_path"])
            if m:
                visa.setdefault(m.group(1), {"response": None, "invalid": None})
                body = c["text"].split("\n", 1)[-1]
                slots = visa[m.group(1)]
                # Keep the first match in document order: the merchant's own response step (.6),
                # not a later pre-arbitration stage that uses similar wording.
                if VISA_RESPONSE.search(body):
                    slots["response"] = slots["response"] or sid
                elif VISA_INVALID.search(c["section_path"]) or VISA_INVALID.search(body[:200]):
                    slots["invalid"] = slots["invalid"] or sid
        elif c["section_path"].endswith(SECOND_PRESENTMENT):
            fam = c["section_path"][: -len(SECOND_PRESENTMENT)]
            children = [s for s, x in first.items() if x["doc"] == "mastercard"
                        and x["section_path"].startswith(c["section_path"] + " > ")
                        and " > " not in x["section_path"][len(c["section_path"]) + 3:]]
            mc[fam] = {"second_presentment": sid, "children": children}
    return first, visa, mc


def family_of(hit, store=DEFAULT_STORE):
    """The reason-code family a search result belongs to, or None (e.g. general rules, glossary)."""
    _, visa, mc = _structure(store)
    if hit["doc"] == "visa":
        parts = hit["section_num"].split(".")
        fam = ".".join(parts[:3])
        return fam if len(parts) >= 4 and fam in visa else None
    path = hit["section_path"]
    return max((f for f in mc if path == f or path.startswith(f + " > ")), key=len, default=None)


# Second-presentment branches that exist under almost every reason code. They are rarely the merchant's
# real defence, and their generic wording would win any similarity contest, so prefer the specific ones.
GENERIC_BRANCHES = ("Refund previously issued", "Invalid chargeback")


def _best_child(query, children, store=DEFAULT_STORE):
    """The Mastercard second-presentment branch most similar to the query (embedding similarity),
    preferring reason-code-specific branches over the generic ones."""
    specific = [c for c in children if not c.endswith(tuple(" > " + g for g in GENERIC_BRANCHES))]
    children = specific or children
    if len(children) <= 1:
        return children[0] if children else None
    model, col = _load(store)
    vec = model.encode([QUERY_PREFIX + query], normalize_embeddings=True).tolist()
    res = col.query(query_embeddings=vec, n_results=1, where={"section_id": {"$in": children}})
    return res["metadatas"][0][0]["section_id"] if res["metadatas"][0] else children[0]


def merchant_sections(family, query, store=DEFAULT_STORE):
    """Section ids a merchant needs for this family: what to send, and the grounds to push back."""
    _, visa, mc = _structure(store)
    if family in visa:
        ids = [visa[family]["response"], visa[family]["invalid"]]
    else:
        ids = [mc[family]["second_presentment"], _best_child(query, mc[family]["children"], store)]
    return [i for i in ids if i]


@lru_cache(maxsize=None)
def _visa_codes(store=DEFAULT_STORE):
    """Visa dispute condition number (e.g. '13.1') -> family (e.g. '11.11.2'), read from section headings."""
    codes = {}
    for c in _structure(store)[0].values():
        m = re.match(r"(11\.\d+\.\d+)\.\d+ Dispute Condition ([\d.]+):", c["section_path"])
        if m:
            codes.setdefault(m.group(2), m.group(1))
    return codes


def stated_families(text, store=DEFAULT_STORE):
    """Families for reason codes the notice names outright: Visa conditions (10.1-13.9) or Mastercard 48xx."""
    _, _, mc = _structure(store)
    visa_codes = _visa_codes(store)
    fams = {visa_codes[c] for c in re.findall(r"(?<![\d.])(1[0-3]\.\d)(?!\d)", text) if c in visa_codes}
    for code in re.findall(r"(?<!\d)(48\d\d)(?!\d)", text):
        fams |= {f for f in mc if code in f}
    return fams


def _family_order(query, dense, bm, family_rank, stated_code, store):
    """Reason-code families in the order two-step should expand them.

    rrf (v3 default): order of first appearance in the fused section ranking (top 20).
    rrf10 (v4 candidate): each family scores sum over the two lists of 1/(10 + its best rank), so a #1 in one
    list counts far more than mid ranks in both.
    stated_code (v4 candidate): families of a reason code named in the notice go first.
    """
    if family_rank == "rrf10":
        score = {}
        for lst in (dense, bm):
            best = {}
            for rank, h in enumerate(lst, 1):
                f = family_of(h, store)
                if f and f not in best:
                    best[f] = rank
            for f, rank in best.items():
                score[f] = score.get(f, 0) + 1 / (10 + rank)
        families = sorted(score, key=lambda f: -score[f])
    else:
        families = []
        for h in _fuse(dense, bm)[:20]:
            f = family_of(h, store)
            if f and f not in families:
                families.append(f)
    if stated_code:
        named = stated_families(query, store)
        if named:
            families = ([f for f in families if f in named] + sorted(named - set(families))
                        + [f for f in families if f not in named])
    return families


def _twostep(query, network, k, expand, store=DEFAULT_STORE, family_rank=DEFAULT_FAMILY_RANK,
             stated_code=DEFAULT_STATED_CODE):
    """Step 1: hybrid search identifies the likely reason-code families.
    Step 2: put each family's merchant sections first (looked up from structure), then search results."""
    first = _structure(store)[0]
    dense, bm = _dense(query, network, FUSION_DEPTH, store), _bm25(query, network, FUSION_DEPTH, store=store)
    base = _fuse(dense, bm)[:20]
    families = _family_order(query, dense, bm, family_rank, stated_code, store)
    out, seen = [], set()
    for fam in families[:expand]:
        for sid in merchant_sections(fam, query, store):
            if sid not in seen:
                seen.add(sid)
                c = first[sid]
                out.append({**_hit(c, c["text"], None), "source": "structure"})
    for h in base:
        if h["section_id"] not in seen:
            seen.add(h["section_id"])
            out.append({**h, "source": "search"})
    return out[:k]


def search(query, k=5, network=None, retriever="twostep", expand=2, store=DEFAULT_STORE,
           family_rank=DEFAULT_FAMILY_RANK, stated_code=DEFAULT_STATED_CODE):
    """Return the k most relevant *distinct* rule sections for a query.

    retriever="twostep" (default) uses hybrid search to find the likely reason codes, then puts the
    merchant-response sections of the top `expand` of them first;
    retriever="hybrid" fuses keyword (BM25) and embedding search by reciprocal rank;
    retriever="dense" is embedding search only.
    Defaults are v4: store="v3" (sentence-aware chunks), family_rank="rrf10" (families ranked by
    1/(10 + best rank)), stated_code=True (a code named in the notice goes first). For v3 behaviour pass
    store="v2", family_rank="rrf", stated_code=False.
    Long sections are stored as several parts; only the best part of each section is kept, so k
    results always means k different sections. Each result carries its reason-code `family`.
    """
    if network is not None and network not in NETWORKS:
        raise ValueError(f"network must be one of {NETWORKS} or None, got {network!r}")
    if retriever not in RETRIEVERS:
        raise ValueError(f"retriever must be one of {RETRIEVERS}, got {retriever!r}")
    if store not in STORES or family_rank not in FAMILY_RANKS:
        raise ValueError(f"store must be one of {tuple(STORES)}, family_rank one of {FAMILY_RANKS}")
    if retriever == "dense":
        hits = _dense(query, network, k, store)
    elif retriever == "hybrid":
        hits = _fuse(_dense(query, network, FUSION_DEPTH, store), _bm25(query, network, FUSION_DEPTH, store=store))[:k]
    else:
        hits = _twostep(query, network, k, expand, store, family_rank, stated_code)
    return [{"rank": i, "source": "search", **h, "family": family_of(h, store)} for i, h in enumerate(hits, 1)]


def main():
    ap = argparse.ArgumentParser(description="Search the card network rulebooks.")
    ap.add_argument("query")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--network", choices=NETWORKS)
    ap.add_argument("--retriever", choices=RETRIEVERS, default="twostep")
    ap.add_argument("--expand", type=int, default=2, help="twostep only: reason-code families to expand")
    ap.add_argument("--store", choices=tuple(STORES), default=DEFAULT_STORE)
    ap.add_argument("--family-rank", choices=FAMILY_RANKS, default=DEFAULT_FAMILY_RANK)
    ap.add_argument("--stated-code", action=argparse.BooleanOptionalAction, default=DEFAULT_STATED_CODE)
    args = ap.parse_args()

    t0 = time.time()
    _load(args.store)
    _structure(args.store)
    t1 = time.time()
    results = search(args.query, args.k, args.network, args.retriever, args.expand, args.store, args.family_rank,
                     args.stated_code)
    t2 = time.time()
    for r in results:
        body = " ".join(r["text"].split("\n", 1)[-1].split())  # drop the path prefix line
        score = "  rule " if r["score"] is None else f"{r['score']:.3f}"
        print(f"{r['rank']}. [{score}] [{r['source']}] {r['citation']}\n   {body[:150]}...")
    print(f"\n(load {t1 - t0:.1f}s, search {t2 - t1:.2f}s)")


if __name__ == "__main__":
    main()
