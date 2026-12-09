"""Fail if any quoted citation in the test cases is not found on its cited PDF page(s).

Usage:
    python evals/check_citations.py                    # dev + holdout files
    python evals/check_citations.py path/to/cases.jsonl [...]

What counts as a quoted citation: text in "..." or '...' (8+ characters) inside a deadline citation,
evidence line or note that also names a page (p.780, pp.779-780). The quote must appear on one of the
cited pages of the right rulebook (Visa or Mastercard, read from the field), or run across two
consecutive cited pages. Case, whitespace, quote/dash styles and bullet glyphs are ignored; quotes
containing an ellipsis are checked piece by piece. Exit 1 lists every miss.
No API calls; reads only the cited pages.
"""

import json
import re
import sys
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RAW = ROOT / "data" / "raw"
DEFAULT_FILES = [ROOT / "evals" / "test_cases.jsonl", ROOT / "evals" / "test_cases_holdout.jsonl"]
PDFS = {"visa": RAW / "visa-core-rules-2026-10-24.pdf",
        "mastercard": RAW / "mastercard-chargeback-guide-2025-05-13.pdf"}

# Double quotes, or single quotes at word boundaries. An apostrophe between letters (don't, merchant's)
# is not a quote mark, so it can neither open nor close a single-quoted span.
QUOTE = re.compile(r"\"([^\"]{8,}?)\"|(?<![A-Za-z])'((?:[^']|(?<=[A-Za-z])'(?=[A-Za-z])){8,}?)'(?![A-Za-z])")
PAGES = re.compile(r"pp?\.\s?(\d+)(?:\s?[-–]\s?(\d+))?")


def norm(s):
    s = s.lower()
    s = re.sub(r"[’‘`´]", "'", s)
    s = re.sub(r"[“”]", '"', s)
    s = re.sub(r"[–—−‐]", "-", s)
    s = re.sub(r"[•▪·•▪]", " ", s)
    s = s.replace("\xa0", " ").replace("­", "")
    s = re.sub(r"\s*-\s*", "-", s)          # "two- business" / "two -business" -> "two-business"
    return re.sub(r"\s+", " ", s).strip()


@lru_cache(maxsize=None)
def _reader(doc):
    from pypdf import PdfReader
    return PdfReader(str(PDFS[doc]))


@lru_cache(maxsize=None)
def page_text(doc, page):
    reader = _reader(doc)
    if not 1 <= page <= len(reader.pages):
        return ""
    return norm(reader.pages[page - 1].extract_text() or "")


def cited_pages(text):
    pages = []
    for a, b in PAGES.findall(text):
        a = int(a)
        pages += list(range(a, int(b) + 1)) if b and int(b) >= a and int(b) - a < 10 else [a]
    return sorted(set(pages))


def docs_for(text):
    t = text.lower()
    docs = [d for d, key in (("visa", "visa"), ("mastercard", "mastercard")) if key in t]
    return docs or ["visa", "mastercard"]


def fields(case):
    """(field name, text) pairs that may hold quoted citations."""
    d = case.get("response_deadline") or {}
    opts = d.get("options") or ([d] if d.get("citation") else [])
    for i, o in enumerate(opts):
        yield f"response_deadline[{i}]", o.get("citation", "")
    for i, e in enumerate(case.get("required_evidence") or []):
        yield f"required_evidence[{i}]", e
    yield "notes", case.get("notes") or ""


def found(quote, docs, pages):
    """True if every piece of the quote is on a cited page (or spans two consecutive cited pages)."""
    pieces = [p.strip(" .") for p in re.split(r"…|\.\.\.", norm(quote)) if len(p.strip(" .")) >= 6]
    for doc in docs:
        texts = {p: page_text(doc, p) for p in pages}
        joined = [texts[p] + " " + texts[p + 1] for p in pages if p + 1 in texts]
        if all(any(piece in t for t in list(texts.values()) + joined) for piece in pieces):
            return True
    return False


def closest(quote, docs, pages):
    q = norm(quote)
    best = (0.0, "")
    for doc in docs:
        for p in pages:
            t = page_text(doc, p)
            for i in range(0, max(1, len(t) - len(q)), 40):
                r = SequenceMatcher(None, q, t[i:i + len(q)]).ratio()
                if r > best[0]:
                    best = (r, f"{doc} p.{p}: …{t[i:i + len(q)]}…")
    return best


def check(paths):
    missing_pdfs = [str(p) for p in PDFS.values() if not p.exists()]
    if missing_pdfs:
        print(f"SKIPPED: rulebook PDFs not found ({', '.join(missing_pdfs)}). See README 'Source documents'.")
        return 0, 0, []
    total, misses = 0, []
    for path in paths:
        for line in Path(path).open(encoding="utf-8"):
            if not line.strip():
                continue
            case = json.loads(line)
            for name, text in fields(case):
                pages = cited_pages(text)
                if not pages:
                    continue
                for m in QUOTE.finditer(text):
                    quote = m.group(1) or m.group(2)
                    total += 1
                    docs = docs_for(text)
                    if not found(quote, docs, pages):
                        score, near = closest(quote, docs, pages)
                        misses.append((Path(path).name, case["id"], name, quote, pages, score, near))
    return total, len(misses), misses


def main():
    paths = [Path(p) for p in sys.argv[1:]] or [p for p in DEFAULT_FILES if p.exists()]
    total, n_bad, misses = check(paths)
    for f, cid, name, quote, pages, score, near in misses:
        print(f"MISSING  {f} {cid} {name}\n   quote: \"{quote}\"\n   pages searched: {pages}\n"
              f"   closest ({score:.0%}): {near[:220]}")
    if total or not misses:
        print(f"{total - n_bad}/{total} quoted citations found on their cited pages")
    sys.exit(1 if misses else 0)


if __name__ == "__main__":
    main()
