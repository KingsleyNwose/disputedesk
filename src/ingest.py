"""Load rulebook PDFs, split them into rule-section chunks, embed them locally and store them in ChromaDB.

Usage:
    python src/ingest.py              # chunk + embed + store (first run downloads the embedding model)
    python src/ingest.py --no-embed   # chunk only, write data/processed/chunks.jsonl (fast)

No API key or paid API calls are used here.
"""

import argparse
import json
import os
import re
import statistics
import time
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
CHUNKS_PATH = ROOT / "data" / "processed" / "chunks.jsonl"
CHROMA_PATH = ROOT / "chroma"
COLLECTION = "rules"
EMBED_MODEL = "BAAI/bge-small-en-v1.5"
# v1-section: first version. v2-section: Mastercard headings never matched on list-item lines.
# v3-sentence: as v2, but long sections are split at sentence ends (candidate for v4; own store).
CHUNKER_VERSION = "v2-section"
CHUNKERS = {"v2": "v2-section", "v3": "v3-sentence"}
# Each chunker version has its own store, so building one never overwrites another.
STORES = {"v2": (CHUNKS_PATH, CHROMA_PATH),
          "v3": (ROOT / "data" / "processed" / "chunks_v3.jsonl", ROOT / "chroma_v3")}

# The embedding model reads at most 512 tokens. Dense rule text (tables, codes) runs up to
# ~1.65 tokens per word, so cap each whole chunk (path prefix + body) at 280 words.
MAX_WORDS = 280

DOCS = {
    "visa": {
        "file": "visa-core-rules-2026-10-24.pdf",
        "title": "Visa Core Rules and Visa Product and Service Rules",
        "edition": "24 October 2026",
        "start_page": 70,  # "Introduction"; earlier pages are contents, tables list, change summary
    },
    "mastercard": {
        "file": "mastercard-chargeback-guide-2025-05-13.pdf",
        "title": "Mastercard Chargeback Guide, Merchant Edition",
        "edition": "13 May 2025",
        "start_page": 24,  # "Chapter 1"; earlier pages are contents and change summary
    },
}

DOT_LEADER = re.compile(r"\.{5,}")  # table-of-contents lines


def clean(line):
    return line.replace("\xa0", " ").strip()


def shorten(s, n):
    """Cut s to at most n characters at a word boundary."""
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + "…"


def norm(s):
    """Lowercase letters and digits only, for fuzzy heading matching."""
    return re.sub(r"[^a-z0-9]", "", s.lower())


# ---------------------------------------------------------------- PDF reading

def read_outline(reader):
    """Flatten PDF bookmarks into a list of (depth, page_number, title)."""
    out = []

    def walk(items, depth):
        for it in items:
            if isinstance(it, list):
                walk(it, depth + 1)
            else:
                try:
                    out.append((depth, reader.get_destination_page_number(it) + 1, clean(it.title)))
                except Exception:
                    pass  # bookmark with no usable destination

    walk(reader.outline, 0)
    return out


VISA_FOOTER = re.compile(
    r"^(Visa Core Rules and Visa Product and Service Rules|Visa Core Rules|Visa Product and Service Rules"
    r"|\d{1,2} \w+ \d{4} Visa Public \d+|© \d{4}.\d{4} Visa\. All Rights Reserved\.)$"
)
def visa_pages(reader, start_page, chapter_names):
    """Yield (page_number, chapter, lines) with the footer removed.

    The footer block (part, chapter, document title, "<date> Visa Public <n>", copyright) sits in the
    last ~6 extracted lines, but its order varies by chapter, so match each line by pattern.
    The chapter must be a real top-level bookmark title, so footnotes like "2 This does not apply..."
    are never mistaken for a chapter.
    """
    for i in range(start_page - 1, len(reader.pages)):
        lines = [clean(l) for l in (reader.pages[i].extract_text() or "").splitlines()]
        lines = [l for l in lines if l]
        body, tail = lines[:-7], lines[-7:]
        chapter = next((l for l in tail if l in chapter_names), "")
        tail = [l for l in tail if not VISA_FOOTER.match(l) and l != chapter]
        yield i + 1, chapter, [l for l in body + tail if not DOT_LEADER.search(l)]


def mastercard_pages(reader, start_page, chapter_names):
    """Yield (page_number, lines) with the footer removed.

    Mastercard footer: [chapter title], running section title, copyright, "Chargeback Guide ... <n>".
    """
    for i in range(start_page - 1, len(reader.pages)):
        lines = [clean(l) for l in (reader.pages[i].extract_text() or "").splitlines()]
        lines = [l for l in lines if l]
        for c in range(len(lines) - 1, max(len(lines) - 6, -1), -1):
            if lines[c].startswith("©") or "Mastercard. Proprietary" in lines[c]:
                cut = c - 1  # running section title (or chapter title)
                if cut - 1 >= 0 and lines[cut - 1] in chapter_names:
                    cut -= 1
                lines = lines[: max(cut, 0)]
                break
        yield i + 1, [l for l in lines if not DOT_LEADER.search(l)]


# ------------------------------------------------------------ section splitting

LIST_MARKER = re.compile(r"^\s*([•–▪\-]|\d+\.\s)")  # bullet or "1. " numbered list item
VISA_HEADING = re.compile(r"^(\d{1,2}(?:\.\d+)+)\s+(\S.*)$")
VISA_ID = re.compile(r"^ID#\s*(\d{7})")


def visa_sections(reader, cfg):
    """One section per Visa rule: text up to each 'ID# nnnnnnn' marker, under the latest numbered heading.

    Unnumbered parts (Appendix A, Glossary) have no headings; each block there is labelled by its
    first line, which is the glossary term or requirement name.
    """
    chapter_names = {t for d, _, t in read_outline(reader) if d == 0}
    sections = []
    heading_num, heading_title, chapter = "", "", ""
    buf, buf_start = [], None
    pending_wrap = False

    for page, page_chapter, lines in visa_pages(reader, cfg["start_page"], chapter_names):
        if page_chapter and page_chapter != chapter:
            chapter = page_chapter
            heading_num, heading_title = "", ""  # never carry a heading across chapters
        chap_num = chapter.split(" ")[0] if chapter[:1].isdigit() else ""
        for line in lines:
            if pending_wrap:
                pending_wrap = False
                # A short continuation line with no sentence ending is the rest of the heading.
                if len(line.split()) <= 4 and not line.endswith((".", ":")):
                    heading_title = f"{heading_title} {line}"
                    continue
            m = VISA_HEADING.match(line)
            if m and chap_num and m.group(1).startswith(chap_num + "."):
                heading_num, heading_title = m.group(1), m.group(2).strip()
                # Long headings wrap: "11.8.4.1 Dispute Condition 10.3: ... – Dispute" / "Reasons"
                pending_wrap = heading_title.endswith(("–", "—", "-")) or len(line) > 75
                continue
            m = VISA_ID.match(line)
            if m:
                if buf:
                    # Numbered chapters: latest heading. Appendix/Glossary: the block's first line (the term).
                    path = f"{heading_num} {heading_title}".strip() if chap_num \
                        else f"{chapter}: {shorten(buf[0], 60)}"
                    sections.append({
                        "doc": "visa", "chapter": chapter, "section_num": heading_num if chap_num else "",
                        "section_id": f"ID# {m.group(1)}",
                        "section_path": path,
                        "page_start": buf_start, "page_end": page, "lines": buf,
                    })
                buf, buf_start = [], None
                continue
            if buf_start is None:
                buf_start = page
            buf.append(line)
    return sections


def mastercard_sections(reader, cfg):
    """One section per bookmark: text from its heading line to the next bookmark's heading line."""
    outline = [b for b in read_outline(reader) if b[1] >= cfg["start_page"]]
    chapters = {re.sub(r"^Chapter \d+\W*", "", t) for d, _, t in outline if d == 0}

    stream = []  # (page, line) for the whole document
    page_first_idx = {}
    for page, lines in mastercard_pages(reader, cfg["start_page"], chapters):
        page_first_idx[page] = len(stream)
        stream.extend((page, l) for l in lines)

    def find_heading(title, page, from_idx):
        """Index of the line where this bookmark's heading starts, or None."""
        nt = norm(title)
        start = max(from_idx, page_first_idx.get(page, from_idx))
        end = page_first_idx.get(page + 2, len(stream))
        for j in range(start, min(end, len(stream))):
            if LIST_MARKER.match(stream[j][1]):
                continue  # a bullet that repeats the next heading's words is not the heading (v2 fix)
            cand = norm(stream[j][1])
            if not cand:
                continue
            if cand == nt or cand.startswith(nt):
                return j
            if len(cand) >= 10 and nt.startswith(cand) and j + 1 < len(stream):
                if norm(stream[j][1] + stream[j + 1][1]).startswith(nt):
                    return j
        return None

    cuts, stack, fallbacks = [], [], 0
    pos = 0
    for depth, page, title in outline:
        stack = stack[:depth] + [title]
        j = find_heading(title, page, pos)
        if j is None:
            fallbacks += 1
            j = max(pos, page_first_idx.get(page, pos))
        cuts.append((j, " > ".join(stack), stack[0]))
        pos = j

    sections, seen = [], {}
    for n, (j, path, chapter) in enumerate(cuts):
        end = cuts[n + 1][0] if n + 1 < len(cuts) else len(stream)
        body = stream[j + 1:end]  # skip the heading line itself (it's in the path)
        if not body:
            continue
        seen[path] = seen.get(path, 0) + 1
        sid = path if seen[path] == 1 else f"{path} #{seen[path]}"
        sections.append({
            "doc": "mastercard", "chapter": chapter, "section_num": "",
            "section_id": sid, "section_path": path,
            "page_start": body[0][0], "page_end": body[-1][0],
            "lines": [l for _, l in body],
        })
    print(f"  mastercard: {fallbacks} of {len(outline)} bookmark headings not found in text (cut at page start)")
    return sections


# ------------------------------------------------------------------ chunking

def split_lines(lines, max_words):
    """Group lines into parts of at most max_words words, breaking only between lines."""
    parts, cur, n = [], [], 0
    for line in lines:
        w = len(line.split())
        if cur and n + w > max_words:
            parts.append(cur)
            cur, n = [], 0
        cur.append(line)
        n += w
    if cur:
        parts.append(cur)
    return parts


SENTENCE_END = re.compile(r"[.;:?!)][\"”’)]?$")


def split_sentences(lines, max_words):
    """Like split_lines, but when a part is full, cut at the last line that ends a sentence, provided that
    keeps at least 40% of the word budget in the part (otherwise cut where split_lines would).
    Avoids parts that start mid-sentence (v2: 925 of 1,529 continuation chunks did)."""
    parts, cur, n = [], [], 0
    for line in lines:
        w = len(line.split())
        if cur and n + w > max_words:
            ends = [i for i, l in enumerate(cur) if SENTENCE_END.search(l.rstrip())]
            cut = ends[-1] if ends else None
            if cut is not None and sum(len(x.split()) for x in cur[:cut + 1]) >= 0.4 * max_words:
                parts.append(cur[:cut + 1])
                cur = cur[cut + 1:]
                n = sum(len(x.split()) for x in cur)
            else:
                parts.append(cur)
                cur, n = [], 0
            if cur and n + w > max_words:  # carried-over text plus this line would still overflow
                parts.append(cur)
                cur, n = [], 0
        cur.append(line)
        n += w
    if cur:
        parts.append(cur)
    return parts


def build_chunks(chunker="v2"):
    splitter = split_sentences if chunker == "v3" else split_lines
    version = CHUNKERS[chunker]
    chunks = []
    for doc, cfg in DOCS.items():
        reader = PdfReader(str(RAW / cfg["file"]))
        sections = visa_sections(reader, cfg) if doc == "visa" else mastercard_sections(reader, cfg)
        for s in sections:
            prefix = f"[{cfg['title']} | {s['section_path']}]"
            # The cap covers the whole chunk, prefix included (long Mastercard paths are 50+ words).
            parts = splitter(s.pop("lines"), max(MAX_WORDS - len(prefix.split()), 100))
            for p_i, part in enumerate(parts, 1):
                body = "\n".join(part)
                chunks.append({
                    "id": f"{doc}-{len(chunks):05d}",
                    **s,
                    "doc_title": cfg["title"], "edition": cfg["edition"],
                    "part": p_i, "parts": len(parts),
                    # Prefix the section path so a part still makes sense on its own.
                    "text": f"{prefix}\n{body}",
                    "chunker_version": version,
                })
    return [c for c in chunks if len(c["text"].split()) > 15]  # drop near-empty fragments


def format_citation(chunk):
    """Turn a chunk's metadata into the short citation string a dispute analyst sees.

    Visa:       "Visa Rules §11.8.4.1, ID# 0030245 (24 October 2026, p.701)"
    Mastercard: "Mastercard Chargeback Guide: No Cardholder Authorization (Message Reason Code 4837/37)
                 > Acquirer Second Presentment > Invalid chargeback (13 May 2025, pp.434-441)"
    """
    pages = f"p.{chunk['page_start']}" if chunk["page_start"] == chunk["page_end"] \
        else f"pp.{chunk['page_start']}-{chunk['page_end']}"
    if chunk["doc"] == "visa":
        ref = f"§{chunk['section_num']}, {chunk['section_id']}" if chunk["section_num"] \
            else f"{chunk['section_path']}, {chunk['section_id']}"  # e.g. "Glossary: Acquiring Identifier"
        return f"Visa Rules {ref} ({chunk['edition']}, {pages})"
    levels = chunk["section_path"].split(" > ")[1:]  # drop the chapter name
    # Keep the level that names the reason code (if any), plus the last two levels.
    code = next((l for l in reversed(levels) if "Reason Code" in l), None)  # most specific one
    tail = levels[-2:]
    shown = ([code] if code and code not in tail else []) + tail
    return f"Mastercard Chargeback Guide: {' > '.join(shown)} ({chunk['edition']}, {pages})"


def summarize(chunks):
    for doc in DOCS:
        cs = [c for c in chunks if c["doc"] == doc]
        if not cs:
            continue
        words = [len(c["text"].split()) for c in cs]
        sections = {c["section_id"] for c in cs}
        split = {c["section_id"] for c in cs if c["parts"] > 1}
        print(f"  {doc}: {len(sections)} sections -> {len(cs)} chunks | words min/median/max "
              f"{min(words)}/{int(statistics.median(words))}/{max(words)} | {len(split)} sections split")


# ----------------------------------------------------------------- embedding

def count_over_limit(model, texts):
    """Indexes (as strings) of texts longer than the model reads, measured with its own tokenizer."""
    limit = model.max_seq_length
    return [str(i) for i, t in enumerate(texts)
            if len(model.tokenizer(t, add_special_tokens=True)["input_ids"]) > limit]


def embed_and_store(chunks, chroma_path=CHROMA_PATH):
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    import chromadb
    from chromadb.config import Settings
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(EMBED_MODEL)
    over = count_over_limit(model, [c["text"] for c in chunks])
    print(f"  {len(over)} chunks exceed the model's {model.max_seq_length}-token limit (their tail is ignored)"
          + (f": {', '.join(over[:5])}" if over else ""))
    t0 = time.time()
    vectors = model.encode([c["text"] for c in chunks], batch_size=32,
                           normalize_embeddings=True, show_progress_bar=True)
    print(f"  embedded {len(chunks)} chunks in {time.time() - t0:.0f}s")

    client = chromadb.PersistentClient(path=str(chroma_path), settings=Settings(anonymized_telemetry=False))
    try:
        client.delete_collection(COLLECTION)  # rebuild from scratch each run
    except Exception:
        pass
    col = client.create_collection(COLLECTION, metadata={"hnsw:space": "cosine"})

    keys = ["doc", "chapter", "section_num", "section_id", "section_path", "page_start",
            "page_end", "part", "parts", "edition", "citation", "chunker_version"]
    for i in range(0, len(chunks), 1000):
        batch = chunks[i:i + 1000]
        col.add(
            ids=[c["id"] for c in batch],
            embeddings=vectors[i:i + 1000].tolist(),
            documents=[c["text"] for c in batch],
            metadatas=[{k: c[k] if c[k] is not None else "" for k in keys} for c in batch],
        )
    print(f"  stored {col.count()} chunks in {Path(chroma_path).name}/ collection '{COLLECTION}'")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-embed", action="store_true", help="only write the chunks file")
    ap.add_argument("--chunker", choices=list(CHUNKERS), default="v2",
                    help="v2 (default, current) or v3 (sentence-aware candidate); each writes to its own store")
    args = ap.parse_args()
    chunks_path, chroma_path = STORES[args.chunker]

    t0 = time.time()
    print(f"Chunking ({CHUNKERS[args.chunker]})...")
    chunks = build_chunks(args.chunker)
    for c in chunks:
        c["citation"] = format_citation(c)
    chunks_path.parent.mkdir(parents=True, exist_ok=True)
    with chunks_path.open("w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    summarize(chunks)
    print(f"  wrote {chunks_path.relative_to(ROOT)} in {time.time() - t0:.0f}s")

    if not args.no_embed:
        print("Embedding...")
        embed_and_store(chunks, chroma_path)


if __name__ == "__main__":
    main()
