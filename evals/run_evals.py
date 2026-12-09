"""Run the eval suite against evals/test_cases.jsonl and write results to evals/results/.

Usage:
    python evals/run_evals.py                              # retrieval eval, v3 two-step, expand 2 (default; no API key)
    python evals/run_evals.py --retriever twostep --expand 1
    python evals/run_evals.py --retriever hybrid           # v2, for comparison
    python evals/run_evals.py --retriever dense            # v1, for comparison
    python evals/run_evals.py --holdout ...                # held-out set: only when complete; never design from it

Retrieval eval: for each in-scope test case, search with the notice text and score whether a correct
section is returned, at two levels (family = right reason code area, strict = exact sections the
merchant needs), under three network-filter configurations (none / detected / oracle).
"""

import argparse
import collections
import csv
import json
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evals"))

from check_test_cases import families, in_any_family, is_scored, strict_targets  # noqa: E402  (same rules as the validator)
from ingest import EMBED_MODEL, STORES  # noqa: E402
from retrieve import search  # noqa: E402

CASES = ROOT / "evals" / "test_cases.jsonl"
CHUNKS = ROOT / "data" / "processed" / "chunks.jsonl"
RESULTS = ROOT / "evals" / "results"
SUMMARY = RESULTS / "summary.csv"
K = 10
KS = (1, 3, 5, 10)
CONFIGS = ("none", "detected", "oracle")


# ------------------------------------------------------------------ metrics

def hit_at(ranks, k):
    """Share of cases whose first correct result is at rank <= k (rank None = not found in top K)."""
    return sum(1 for r in ranks if r is not None and r <= k) / len(ranks) if ranks else 0.0


def mrr(ranks):
    """Mean reciprocal rank: 1/rank of the first correct result, 0 if not found."""
    return sum(1 / r for r in ranks if r is not None) / len(ranks) if ranks else 0.0


def first_rank(results, is_correct):
    return next((r["rank"] for r in results if is_correct(r)), None)


def score(ranks):
    return {**{f"hit@{k}": round(hit_at(ranks, k), 3) for k in KS}, "mrr": round(mrr(ranks), 3)}


# ----------------------------------------------------------------- network

def detect_network(text):
    """Network named in the notice text, or None if neither or both are named. No LLM."""
    visa = bool(re.search(r"\bvisa\b", text, re.I))
    mc = bool(re.search(r"\b(mastercard|maestro)\b", text, re.I))
    return "visa" if visa and not mc else "mastercard" if mc and not visa else None


def network_for(config, case):
    if config == "none":
        return None
    if config == "detected":
        return detect_network(case["notice"])
    return case["network"] if case["network"] in ("visa", "mastercard") else None  # oracle


# --------------------------------------------------------------- retrieval

def run_retrieval(retriever, expand=2, store="v3", family_rank="rrf10", stated_code=True, aggregate_only=False):
    """aggregate_only: save totals and slices only, never per-case rows (used for every holdout run)."""
    label = (f"twostep-{expand}" if retriever == "twostep" else retriever) \
        + ("+rrf10" if family_rank == "rrf10" else "") + ("+code" if stated_code else "")
    opts = {"store": store, "family_rank": family_rank, "stated_code": stated_code}
    cases = [json.loads(l) for l in CASES.open(encoding="utf-8") if l.strip()]
    in_scope = [c for c in cases if is_scored(c) and c["review"] in ("approved", "corrected")]
    unscored = [c["id"] for c in cases if c["in_scope"] and not is_scored(c)]
    # Only plain "refuse" cases can be judged before an answer is written; clarify / partial_refuse /
    # safety_refuse need a generated answer, so they are counted but kept for the answer-stage evals.
    abstain = [c for c in cases if not c["in_scope"] and c.get("expected_behaviour", "refuse") == "refuse"]
    answer_stage_only = collections.Counter(c["expected_behaviour"] for c in cases
                                            if c.get("expected_behaviour") in ("clarify", "partial_refuse", "safety_refuse"))
    chunker_version = json.loads(STORES[store][0].open(encoding="utf-8").readline())["chunker_version"]
    t0 = time.time()

    per_case, metrics = [], {}
    for config in CONFIGS:
        fam_ranks, strict_ranks, rows = [], [], []
        for case in in_scope:
            net = network_for(config, case)
            results = search(case["notice"], k=K, network=net, retriever=retriever, expand=expand, **opts)
            targets = strict_targets(case)
            fam = first_rank(results, lambda r: in_any_family(r, case))  # in_family is rulebook-aware
            strict = first_rank(results, lambda r: r["section_id"] in targets)
            # Reason code @1: is the first reason-code family in the results an acceptable one?
            first_family = next((r["family"] for r in results if r["family"]), None)
            fam_ranks.append(fam)
            strict_ranks.append(strict)
            rows.append({"config": config, "id": case["id"], "network": case["network"], "style": case["style"],
                         "author": "owner" if case["id"][0] in "KN" else "claude",
                         "network_named": "named" if detect_network(case["notice"]) else "not named",
                         "filter": net, "family_rank": fam, "strict_rank": strict,
                         "reason_code_top1": first_family in families(case),
                         "top1_score": results[0]["score"] if results else None,
                         "top5": [f"[{r['source']}] {r['citation']}" for r in results[:5]]})
        metrics[config] = {"n": len(in_scope), "family": score(fam_ranks), "strict": score(strict_ranks),
                           "reason_code@1": round(sum(r["reason_code_top1"] for r in rows) / len(rows), 3),
                           "breakdown": breakdown(rows)}
        per_case += rows

    # Abstention preview: how confident is search on cases that should get "I don't know"?
    # Always uses dense cosine similarity, which is comparable across runs (fused scores are not).
    top1_in = [search(c["notice"], k=1, retriever="dense", store=store)[0]["score"] for c in in_scope]
    top1_out = [search(c["notice"], k=1, retriever="dense", store=store)[0]["score"] for c in abstain]
    abstain_preview = {"in_scope_top1": summary_stats(top1_in), "abstain_top1": summary_stats(top1_out)}
    if not aggregate_only:
        abstain_preview["abstain_cases"] = {c["id"]: s for c, s in zip(abstain, top1_out)}

    run = {"eval": "retrieval", "case_file": CASES.name,
           "date": datetime.now().isoformat(timespec="seconds"), "commit": git_commit(),
           "chunker_version": chunker_version, "retriever": label, "embed_model": EMBED_MODEL, "k": K,
           "n_in_scope": len(in_scope), "unscored_in_scope": unscored,
           "n_refuse_checked": len(abstain), "answer_stage_only": dict(answer_stage_only),
           "seconds": round(time.time() - t0, 1),
           "options": opts, "aggregate_only": aggregate_only,
           "metrics": metrics, "abstain_preview": abstain_preview}
    if not aggregate_only:
        run["per_case"] = per_case
    save(run)
    report(run)


def breakdown(rows):
    out = {}
    for key in ("network", "style", "author", "network_named"):
        for val in sorted({r[key] for r in rows}, key=str):  # network can be None (cross-network cases)
            sub = [r for r in rows if r[key] == val]
            out[f"{key}={val}"] = {"n": len(sub),
                                   "family_hit@5": round(hit_at([r["family_rank"] for r in sub], 5), 3),
                                   "strict_hit@5": round(hit_at([r["strict_rank"] for r in sub], 5), 3),
                                   "strict_mrr": round(mrr([r["strict_rank"] for r in sub]), 3)}
    return out


def summary_stats(xs):
    return {"min": round(min(xs), 3), "median": round(statistics.median(xs), 3), "max": round(max(xs), 3)} if xs else {}


def git_commit():
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                              text=True, check=True).stdout.strip()
    except Exception:
        return "unknown"


# ------------------------------------------------------------------ output

def save(run):
    RESULTS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    tag = "_holdout" if "holdout" in run["case_file"] else ""
    path = RESULTS / f"retrieval{tag}_{stamp}_{run['chunker_version']}_{run['retriever']}.json"
    path.write_text(json.dumps(run, indent=2, ensure_ascii=False), encoding="utf-8")

    cols = ["date", "commit", "chunker_version", "retriever", "config", "n"] + \
           [f"fam_hit@{k}" for k in KS] + ["fam_mrr"] + [f"strict_hit@{k}" for k in KS] + ["strict_mrr"] + \
           ["reason_code@1"]
    migrate_summary(cols)
    new = not SUMMARY.exists()
    with SUMMARY.open("a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(cols)
        for config, m in run["metrics"].items():
            w.writerow([run["date"], run["commit"], run["chunker_version"], run["retriever"], config, m["n"]]
                       + [m["family"][f"hit@{k}"] for k in KS] + [m["family"]["mrr"]]
                       + [m["strict"][f"hit@{k}"] for k in KS] + [m["strict"]["mrr"]] + [m["reason_code@1"]])
    print(f"wrote {path.relative_to(ROOT)} and appended to {SUMMARY.relative_to(ROOT)}")


def migrate_summary(cols):
    """Bring an older summary.csv up to the current columns, in place.

    Runs logged before the 'retriever' column existed were all dense. Columns added later
    (e.g. reason_code@1) are left blank for older runs rather than guessed.
    """
    if not SUMMARY.exists():
        return
    rows = list(csv.DictReader(SUMMARY.open(encoding="utf-8")))
    if rows and list(rows[0].keys()) == cols:
        return
    with SUMMARY.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c) or ("dense" if c == "retriever" else "") for c in cols})


def report(run):
    print(f"\nRetrieval eval | {run['n_in_scope']} cases | chunker {run['chunker_version']} | "
          f"retriever {run['retriever']} | commit {run['commit']} "
          f"| {run['seconds']}s\n")
    head = f"{'config':<9} {'level':<7}" + "".join(f"{'hit@' + str(k):>8}" for k in KS) + f"{'MRR':>8}"
    print(head + "\n" + "-" * len(head))
    for config, m in run["metrics"].items():
        for level in ("family", "strict"):
            s = m[level]
            print(f"{config:<9} {level:<7}" + "".join(f"{s[f'hit@{k}']:>8.2f}" for k in KS) + f"{s['mrr']:>8.2f}")
    print("\nReason code @1 (first reason-code family found is the labelled one): "
          + ", ".join(f"{c} {m['reason_code@1']:.2f}" for c, m in run["metrics"].items()))
    print("\nBreakdown (config = detected):")
    for k, v in run["metrics"]["detected"]["breakdown"].items():
        print(f"  {k:<20} n={v['n']:<3} family_hit@5={v['family_hit@5']:.2f}  strict_hit@5={v['strict_hit@5']:.2f}"
              f"  strict_MRR={v['strict_mrr']:.2f}")
    a = run["abstain_preview"]
    print(f"\nAbstention preview, top-1 similarity: in-scope {a['in_scope_top1']} | should-abstain {a['abstain_top1']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--retrieval", action="store_true", help="run the retrieval eval (default)")
    ap.add_argument("--retriever", choices=("twostep", "hybrid", "dense"), default="twostep")
    ap.add_argument("--expand", type=int, default=2, help="twostep only: reason-code families to expand")
    ap.add_argument("--holdout", action="store_true",
                    help="evaluate the held-out set (aggregate-only output; never use results for design)")
    # Defaults are v4. For v3: --store v2 --family-rank rrf --no-stated-code
    ap.add_argument("--store", choices=("v2", "v3"), default="v3", help="v3 = sentence-aware chunks (v4 default)")
    ap.add_argument("--family-rank", choices=("rrf", "rrf10"), default="rrf10", help="rrf10 = v4 default")
    ap.add_argument("--stated-code", action=argparse.BooleanOptionalAction, default=True,
                    help="rank families of a code named in the notice first (v4 default)")
    args = ap.parse_args()
    if args.holdout:
        use_holdout()
    # Holdout runs never write per-case rows, so individual holdout cases can't be inspected.
    run_retrieval(args.retriever, args.expand, args.store, args.family_rank, args.stated_code,
                  aggregate_only=args.holdout)


def use_holdout():
    """Point the eval at the held-out set, with results kept apart from dev results.

    Rules for this set: run it only once its cases are complete and reviewed, and never use its
    results to design changes. It exists to compare versions fairly after the fact.
    """
    global CASES, RESULTS, SUMMARY
    CASES = ROOT / "evals" / "test_cases_holdout.jsonl"
    RESULTS = ROOT / "evals" / "results" / "holdout"
    SUMMARY = RESULTS / "summary_holdout.csv"
    print("HOLDOUT RUN: results go to evals/results/holdout/ and must not be used to design changes.")


if __name__ == "__main__":
    main()
