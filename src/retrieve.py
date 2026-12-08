"""Search the vector store for the rule sections most relevant to a dispute.

Usage:
    python src/retrieve.py "cardholder says they never received the goods" --k 5 --network visa

No API key or paid API calls: the query is embedded with the same local model used by ingest.
"""

import os

# The model is already cached by ingest, so never call Hugging Face at query time.
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_VERBOSITY", "error")       # hide "Could not reach the Hub" notice
os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")

import argparse
import sys
import time
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ingest import CHROMA_PATH, COLLECTION, EMBED_MODEL  # noqa: E402  (single source of truth)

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


def search(query, k=5, network=None):
    """Return the k most relevant *distinct* rule sections for a query.

    Long sections are stored as several parts; only the best-scoring part of each section is kept,
    so k results always means k different sections.
    """
    if network is not None and network not in NETWORKS:
        raise ValueError(f"network must be one of {NETWORKS} or None, got {network!r}")
    model, col = _load()
    vec = model.encode([QUERY_PREFIX + query], normalize_embeddings=True).tolist()
    res = col.query(
        query_embeddings=vec,
        n_results=k * 4,  # over-fetch, since several parts of one section may rank together
        where={"doc": network} if network else None,
    )
    results, seen = [], set()
    for md, text, dist in zip(res["metadatas"][0], res["documents"][0], res["distances"][0]):
        if md["section_id"] in seen:
            continue
        seen.add(md["section_id"])
        results.append({
            "rank": len(results) + 1,
            "score": round(1 - dist, 4),  # cosine similarity
            "citation": md["citation"],
            "doc": md["doc"],
            "section_id": md["section_id"],
            "section_num": md["section_num"],
            "section_path": md["section_path"],
            "text": text,
        })
        if len(results) == k:
            break
    return results


def main():
    ap = argparse.ArgumentParser(description="Search the card network rulebooks.")
    ap.add_argument("query")
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--network", choices=NETWORKS)
    args = ap.parse_args()

    t0 = time.time()
    _load()
    t1 = time.time()
    results = search(args.query, args.k, args.network)
    t2 = time.time()
    for r in results:
        body = " ".join(r["text"].split("\n", 1)[-1].split())  # drop the path prefix line
        print(f"{r['rank']}. [{r['score']:.3f}] {r['citation']}\n   {body[:150]}...")
    print(f"\n(load {t1 - t0:.1f}s, search {t2 - t1:.2f}s)")


if __name__ == "__main__":
    main()
