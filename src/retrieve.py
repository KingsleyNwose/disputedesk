"""Search the vector store for the rule sections most relevant to a dispute.

Usage:
    python src/retrieve.py "cardholder says they never received the goods" --k 5 --network visa
    python src/retrieve.py "..." --retriever dense      # embedding search only (v1 behaviour)

Default is hybrid: keyword (BM25) and embedding search fused by reciprocal rank.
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
from ingest import CHROMA_PATH, CHUNKS_PATH, COLLECTION, EMBED_MODEL  # noqa: E402  (single source of truth)

# bge models expect this prefix on queries (not on documents).
QUERY_PREFIX = "Represent this sentence for searching relevant passages: "
NETWORKS = ("visa", "mastercard")


@lru_cache(maxsize=1)
def _load():
    """Load the embedding model and Chroma collection once per process."""
    import chromadb
    from chromadb.config import Settings
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(EMBED_MODEL)
    client = chromadb.PersistentClient(path=str(CHROMA_PATH), settings=Settings(anonymized_telemetry=False))
    return model, client.get_collection(COLLECTION)


RETRIEVERS = ("hybrid", "dense")
FUSION_DEPTH = 60  # sections taken from each retriever before fusing
RRF_K = 60         # standard reciprocal-rank-fusion constant


def _hit(meta, text, score):
    return {"score": score, "citation": meta["citation"], "doc": meta["doc"], "section_id": meta["section_id"],
            "section_num": meta["section_num"], "section_path": meta["section_path"], "text": text}


def _dense(query, network, depth):
    """Embedding search: up to `depth` distinct sections, best-scoring part of each."""
    model, col = _load()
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


@lru_cache(maxsize=1)
def _bm25_index():
    """Build an in-memory BM25 index over chunks.jsonl (same chunks as the vector store)."""
    chunks = [json.loads(l) for l in CHUNKS_PATH.open(encoding="utf-8")]
    tfs = [Counter(TOKEN.findall(c["text"].lower())) for c in chunks]
    lengths = [sum(tf.values()) for tf in tfs]
    df = Counter(w for tf in tfs for w in tf)
    n = len(chunks)
    idf = {w: math.log(1 + (n - d + 0.5) / (d + 0.5)) for w, d in df.items()}
    return chunks, tfs, lengths, sum(lengths) / n, idf


def _bm25(query, network, depth, k1=1.2, b=0.75):
    """Keyword search with standard BM25 scoring: up to `depth` distinct sections."""
    chunks, tfs, lengths, avg_len, idf = _bm25_index()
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


def search(query, k=5, network=None, retriever="hybrid"):
    """Return the k most relevant *distinct* rule sections for a query.

    retriever="hybrid" (default) fuses keyword (BM25) and embedding search by reciprocal rank;
    retriever="dense" is embedding search only. Long sections are stored as several parts; only the
    best part of each section is kept, so k results always means k different sections.
    """
    if network is not None and network not in NETWORKS:
        raise ValueError(f"network must be one of {NETWORKS} or None, got {network!r}")
    if retriever not in RETRIEVERS:
        raise ValueError(f"retriever must be one of {RETRIEVERS}, got {retriever!r}")
    if retriever == "dense":
        hits = _dense(query, network, k)
    else:
        hits = _fuse(_dense(query, network, FUSION_DEPTH), _bm25(query, network, FUSION_DEPTH))[:k]
    return [{"rank": i, **h} for i, h in enumerate(hits, 1)]


def main():
    ap = argparse.ArgumentParser(description="Search the card network rulebooks.")
    ap.add_argument("query")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--network", choices=NETWORKS)
    ap.add_argument("--retriever", choices=RETRIEVERS, default="hybrid")
    args = ap.parse_args()

    t0 = time.time()
    _load()
    _bm25_index()
    t1 = time.time()
    results = search(args.query, args.k, args.network, args.retriever)
    t2 = time.time()
    for r in results:
        body = " ".join(r["text"].split("\n", 1)[-1].split())  # drop the path prefix line
        print(f"{r['rank']}. [{r['score']:.3f}] {r['citation']}\n   {body[:150]}...")
    print(f"\n(load {t1 - t0:.1f}s, search {t2 - t1:.2f}s)")


if __name__ == "__main__":
    main()
