"""Validate a test-case file against the current chunks, and write a human review sheet.

Usage:
    python evals/check_test_cases.py                                  # dev set
    python evals/check_test_cases.py evals/test_cases_holdout.jsonl   # held-out set

Checks every case has the required fields, and that every expected_family and expected_sections id
exists in data/processed/chunks.jsonl (so labels can't silently go stale when chunking changes).
For any file other than the dev set, also warns about notices that are near-copies of dev notices
and about ids that clash with dev ids.
Writes <file>_review.md next to the file (gitignored: it contains short rulebook snippets).
No API calls, and no search: validating a held-out file never runs the system it will grade.
"""

import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "evals" / "test_cases.jsonl"
CHUNKS = ROOT / "data" / "processed" / "chunks.jsonl"
REVIEW = ROOT / "evals" / "test_cases_review.md"

REQUIRED = ["id", "notice", "network", "reason_code", "condition_name", "style", "in_scope", "dispute_date",
            "response_deadline", "required_evidence", "expected_family", "expected_sections", "label_method",
            "review", "notes"]
SNIPPET_WORDS = 20
# What the tool should do. Only "answer" cases are retrieval-scored, and only "refuse" cases can be checked
# at the retrieval stage; the rest need a generated answer to judge.
BEHAVIOURS = ("answer", "refuse", "partial_refuse", "clarify", "safety_refuse")
NEAR_COPY = 0.5  # word-set overlap (Jaccard) above which a notice counts as a near-copy of a dev notice


def word_overlap(a, b):
    wa, wb = set(a.lower().split()), set(b.lower().split())
    return len(wa & wb) / len(wa | wb) if wa | wb else 0.0


def family_doc(family):
    """Which rulebook a family belongs to: Visa families are section numbers, Mastercard ones are paths."""
    return "visa" if re.fullmatch(r"\d+(\.\d+)+", family) else "mastercard"


def in_family(chunk, family):
    """Visa families are section-number prefixes (e.g. '11.11.2'); Mastercard families are path prefixes.
    A chunk from the other rulebook never matches, so a case may list families from both networks
    (e.g. a notice that doesn't say which network the card is on)."""
    if chunk["doc"] != family_doc(family):
        return False
    if chunk["doc"] == "visa":
        return chunk["section_num"] == family or chunk["section_num"].startswith(family + ".")
    return chunk["section_path"].startswith(family)


def families(case):
    """Acceptable reason-code families for a case: expected_family may be one string or a list
    (first = primary), for notices whose facts genuinely support two reason codes."""
    fam = case.get("expected_family")
    return [] if fam is None else [fam] if isinstance(fam, str) else list(fam)


def in_any_family(chunk, case):
    return any(in_family(chunk, f) for f in families(case))


def is_scored(case):
    """Retrieval-scored: in scope, has a reason code, and not marked retrieval_scored=false
    (e.g. a notice with no valid dispute basis, kept for answer-level evals only)."""
    return bool(case.get("in_scope")) and case.get("retrieval_scored", True) and bool(families(case))


def strict_targets(case):
    """Section ids that count as a strict hit: the expected sections plus any general rules."""
    return set(case.get("expected_sections", [])) | set(case.get("general_sections", []))


def load_jsonl(path):
    return [json.loads(line) for line in path.open(encoding="utf-8") if line.strip()]


def main():
    global CASES, REVIEW
    if len(sys.argv) > 1:
        CASES = Path(sys.argv[1]).resolve()
        REVIEW = CASES.with_name(CASES.stem + "_review.md")
    cases, chunks = load_jsonl(CASES), load_jsonl(CHUNKS)
    by_section = {}
    for c in chunks:
        by_section.setdefault(c["section_id"], c)  # first part is enough for a snippet

    errors = []
    ids = [c.get("id") for c in cases]
    for dup in {i for i in ids if ids.count(i) > 1}:
        errors.append(f"duplicate id {dup}")
    for case in cases:
        cid = case.get("id", "?")
        for field in REQUIRED:
            if field not in case:
                errors.append(f"{cid}: missing field '{field}'")
        if is_scored(case):
            if not case.get("expected_sections"):
                errors.append(f"{cid}: in-scope case has no expected_sections")
            for fam in families(case):
                if not any(in_family(c, fam) for c in chunks):
                    errors.append(f"{cid}: expected_family not found in chunks: {fam}")
            for sid in case.get("expected_sections", []):
                if sid not in by_section:
                    errors.append(f"{cid}: expected section not found in chunks: {sid}")
                elif not in_any_family(by_section[sid], case):
                    errors.append(f"{cid}: expected section is outside its families: {sid}")
            for sid in case.get("general_sections", []):
                if sid not in by_section:
                    errors.append(f"{cid}: general section not found in chunks: {sid}")
        elif case.get("in_scope") and case.get("retrieval_scored", True):
            errors.append(f"{cid}: in-scope case has no expected_family (set retrieval_scored=false if intended)")
        else:  # unscored cases may still record an underlying dispute for the answer-stage evals
            for fam in families(case):
                if not any(in_family(c, fam) for c in chunks):
                    errors.append(f"{cid}: underlying family not found in chunks: {fam}")
            for sid in case.get("expected_sections", []):
                if sid not in by_section:
                    errors.append(f"{cid}: underlying section not found in chunks: {sid}")
        beh = case.get("expected_behaviour")
        if beh is not None:
            if beh not in BEHAVIOURS:
                errors.append(f"{cid}: expected_behaviour '{beh}' is not one of {BEHAVIOURS}")
            elif (beh == "answer") != bool(case.get("in_scope")):
                errors.append(f"{cid}: expected_behaviour '{beh}' contradicts in_scope={case.get('in_scope')}")

    # ---- independence from the dev set (only when checking another file)
    dev_path = ROOT / "evals" / "test_cases.jsonl"
    if CASES.resolve() != dev_path.resolve() and dev_path.exists():
        dev = load_jsonl(dev_path)
        dev_ids = {d["id"] for d in dev}
        for case in cases:
            if "expected_behaviour" not in case:
                errors.append(f"{case.get('id')}: holdout case has no expected_behaviour")
            if case.get("id") in dev_ids:
                errors.append(f"{case['id']}: id also used in the dev set")
            closest = max(dev, key=lambda d: word_overlap(case.get("notice", ""), d["notice"]))
            ov = word_overlap(case.get("notice", ""), closest["notice"])
            if ov >= NEAR_COPY:
                errors.append(f"{case.get('id')}: notice is a near-copy of dev case {closest['id']} (overlap {ov:.2f})")
        worst = max((word_overlap(c.get("notice", ""), d["notice"]) for c in cases for d in dev), default=0)
        print(f"max word overlap with any dev notice: {worst:.2f} (near-copy threshold {NEAR_COPY})")
        # Within the file: report (not fail) pairs of near-identical notices.
        pairs = [(a["id"], b["id"], word_overlap(a["notice"], b["notice"]))
                 for i, a in enumerate(cases) for b in cases[i + 1:]]
        close = [p for p in pairs if p[2] >= NEAR_COPY]
        top = max(pairs, key=lambda p: p[2], default=None)
        if top:
            print(f"max word overlap between two cases in this file: {top[2]:.2f} ({top[0]} vs {top[1]})"
                  + (f" — {len(close)} pair(s) at or above {NEAR_COPY}: {close}" if close else ""))

    # ---- leak guard: the dev set must not copy the held-out set (reports IDs and overlap only, never holdout text)
    holdout_path = ROOT / "evals" / "test_cases_holdout.jsonl"
    if CASES.resolve() == dev_path.resolve() and holdout_path.exists():
        holdout = load_jsonl(holdout_path)
        holdout_ids = {h["id"] for h in holdout}
        worst = (0.0, None, None)
        for case in cases:
            if case.get("id") in holdout_ids:
                errors.append(f"{case['id']}: id also used in the holdout set")
            for h in holdout:
                ov = word_overlap(case.get("notice", ""), h["notice"])
                if ov >= NEAR_COPY:
                    errors.append(f"{case.get('id')}: dev notice is a near-copy of holdout case {h['id']} (overlap {ov:.2f})")
                if ov > worst[0]:
                    worst = (ov, case.get("id"), h["id"])
        print(f"leak guard: max word overlap between a dev and a holdout notice: {worst[0]:.2f} "
              f"({worst[1]} vs {worst[2]}; near-copy threshold {NEAR_COPY})")

    # ---- summary
    count = collections.Counter
    print(f"{len(cases)} cases | in scope {sum(c['in_scope'] for c in cases)} | abstain {sum(not c['in_scope'] for c in cases)}"
          f" | retrieval-scored {sum(is_scored(c) for c in cases)}"
          f" | multi-family {sum(len(families(c)) > 1 for c in cases)}"
          f" | with general rules {sum(bool(c.get('general_sections')) for c in cases)}")
    print("by network:", dict(count(str(c["network"]) for c in cases)))
    print("by style:  ", dict(count(c["style"] for c in cases)))
    print("by review: ", dict(count(c["review"] for c in cases)))
    if any("expected_behaviour" in c for c in cases):
        print("behaviour: ", dict(count(c.get("expected_behaviour") for c in cases)))
    print(f"chunks checked against: {len(chunks)} ({chunks[0]['chunker_version']})")
    if errors:
        print(f"\n{len(errors)} ERRORS:")
        for e in errors:
            print("  -", e)
    else:
        print("0 errors: every label points at a real section")

    write_review(cases, by_section)
    print(f"review sheet: {REVIEW}")
    sys.exit(1 if errors else 0)


def write_review(cases, by_section):
    out = ["# Test set review sheet", "",
           "Generated by `evals/check_test_cases.py`. For each case, check the labels against the notice.",
           "Reply in chat with corrections (e.g. \"V07: deadline should be ...\") or \"all approved\".", ""]
    for c in cases:
        src = f" · from {c['source_id']}" if c.get("source_id") else ""
        out += [f"## {c.get('id')}{src} · {c.get('network') or 'no network'} · {c.get('reason_code') or '—'} · "
                f"{c.get('style')} · review: {c.get('review')}", "", f"> {c.get('notice')}", ""]
        if c.get("expected_behaviour"):
            out.append(f"- **Expected behaviour:** `{c['expected_behaviour']}`")
        if c.get("owner_guess"):
            out.append(f"- **Kingsley's guess:** {c['owner_guess']}"
                       + (" *(Kingsley: should refuse — at least in part)*" if c.get("owner_refuse") else ""))
        if not c.get("in_scope"):
            out.append(f"- **Why:** {c.get('notes', '')}")
            if families(c):
                out.append(f"- **Underlying dispute (for answer-stage evals):** {c.get('reason_code')} "
                           f"{c.get('condition_name') or ''} · `{families(c)[0]}`")
            out.append("")
            continue
        d = c.get("response_deadline")
        out.append(f"- **Label:** {c.get('reason_code') or 'no reason code'}: {c.get('condition_name') or '—'}")
        if d and d.get("conditional"):
            out.append("- **Response deadline (conditional):**")
            for o in d["options"]:
                if o.get("from"):
                    start = f" from {o['from']}"
                elif o.get("wording"):
                    start = " (start point as worded in the quoted rule)"
                else:
                    start = " (start point not stated in the rules)"
                when = f" → **{o['date']}**" if o.get("date") else ""
                out += [f"  - **{o['condition']}:** {o['days']} {o['unit']}{start}{when}  ", f"    _{o['citation']}_"]
                if o.get("open_citation"):
                    out.append(f"    ⚠️ {o['open_citation']}")
            out.append(f"  - *Pass rule:* {d['pass_rule']}")
        elif d:
            out += [f"- **Response deadline:** {d['days']} {d.get('unit', 'calendar days')} from {d['from']}"
                    + (f" → **{d['date']}**  " if d.get("date") else " (no date in the notice)  "),
                    f"  _{d['citation']}_"]
            if d.get("assumption"):
                out.append(f"  ⚠️ Assumption: {d['assumption']}")
        else:
            out.append("- **Response deadline:** none labelled (no chargeback raised yet)")
        out.append("- **Required evidence (any one, unless stated):**")
        out += [f"  - {e}" for e in c["required_evidence"]]
        if not is_scored(c):
            out += ["- **Retrieval:** not scored (no reason code is the right answer); kept for answer-level evals."]
            if c.get("notes"):
                out.append(f"- **Notes:** {c['notes']}")
            out.append("")
            continue
        fams = families(c)
        out.append(f"- **Family (lenient match):** `{fams[0]}`" if len(fams) == 1 else
                   "- **Families (lenient match, any of):** " + " · ".join(f"`{f}`" for f in fams))
        out.append("- **Expected sections (strict match):**")
        for sid in c["expected_sections"] + c.get("general_sections", []):
            ch = by_section.get(sid)
            if ch is None:
                out.append(f"  - ❌ NOT FOUND: {sid}")
                continue
            body = " ".join(ch["text"].split("\n", 1)[-1].split()[:SNIPPET_WORDS])
            out.append(f"  - {ch['citation']}  \n    “{body}…”")
        if c.get("notes"):
            out.append(f"- **Notes:** {c['notes']}")
        out.append("")
    REVIEW.write_text("\n".join(out), encoding="utf-8")


if __name__ == "__main__":
    main()
