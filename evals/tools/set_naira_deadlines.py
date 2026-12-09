"""Give Naira-amount holdout cases a conditional deadline: Nigeria domestic vs standard.

Usage:
    python evals/tools/set_naira_deadlines.py            # apply
    python evals/tools/set_naira_deadlines.py --check    # report what would change, write nothing

Safe to rerun (idempotent):
- a case that already has a conditional deadline is left untouched, so exact per-branch citations
  added later are never overwritten;
- the note sentence is added only if it is not already present;
- a case's review status is reset to 'pending' only if its deadline label changed (note-only additions
  keep the existing approval).
Running it twice in a row changes nothing the second time.

The Mastercard 'otherwise' option written here is generic; exact per-branch Time Frame wording and pages
are added separately and reviewed by hand.
"""

import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / "evals" / "test_cases_holdout.jsonl"
NOTE = "Deadline is conditional: Nigeria domestic vs standard (see response_deadline)."
PASS_RULE = "Answer passes only if it states the condition and both deadlines, not a single number."
VISA_DOMESTIC = ("Domestic Transaction: the Card's Issuer is located in the Transaction Country, i.e. the country where the "
                 "Merchant Outlet is located (Nigeria) — Visa glossary pp.865, 911")
MC_OPEN = ("Open citation: the Chargeback Guide defines no 'domestic transaction'; it refers to the Definitions chapter of the "
           "Mastercard Rules, which is not in this corpus.")


def visa_options(code):
    cat = int(code.split("/")[0].split(".")[0])
    if cat in (10, 11):
        row = "§11.3.2, ID# 0030212, Table 11-2 (pre-Arbitration attempt row p.676; footnote 2 p.677)"
        std = "Visa Rules §11.3.2, ID# 0030212 (pre-Arbitration attempt: 30 calendar days from the Dispute Processing Date)"
    else:
        row = "§11.3.3, ID# 0030213, Table 11-3 (Dispute Response row p.679; footnote 4 p.680)"
        std = "Visa Rules §11.3.3, ID# 0030213 (Dispute Response: 30 calendar days from the Dispute Processing Date)"
    return [
        {"condition": VISA_DOMESTIC, "days": 2, "unit": "business days",
         "from": "Dispute Processing Date (the footnote replaces the 30-day figure in the same row)",
         "citation": f"Visa Rules {row}: 'In the CEMEA Region (Nigeria): For a Domestic Transaction, 2 business days'"},
        {"condition": "Otherwise (not a Domestic Transaction)", "days": 30, "unit": "calendar days",
         "from": "Dispute Processing Date", "citation": std},
    ]


def mc_options():
    return [
        {"condition": "Nigeria domestic transaction (per Mastercard)", "days": 2, "unit": "business days", "from": None,
         "citation": "Mastercard Chargeback Guide, Acquirer Second Presentment time frame for this reason code: "
                     "'For Nigeria domestic transactions: Within two-business days' (13 May 2025)",
         "open_citation": MC_OPEN},
        {"condition": "Otherwise", "days": 45, "unit": "calendar days", "from": None,
         "citation": "Mastercard Chargeback Guide, Acquirer Second Presentment time frame for this reason code "
                     "(within 45 calendar days of the chargeback; 13 May 2025) — replace with the branch's exact wording"},
    ]


def update(case):
    """Return True if the case was changed."""
    d = case.get("response_deadline")
    if "₦" not in case["notice"] or not d:
        return False
    deadline_changed = note_changed = False
    if not d.get("conditional"):  # only convert single deadlines; never rebuild an existing conditional one
        opts = visa_options(case["reason_code"]) if case["network"] == "visa" else mc_options()
        case["response_deadline"] = {"conditional": True, "options": opts, "pass_rule": PASS_RULE}
        deadline_changed = True
    if NOTE not in (case.get("notes") or ""):
        case["notes"] = ((case.get("notes") or "") + " " + NOTE).strip()
        note_changed = True
    # A label change needs re-approval; a note-only change does not (same rule as the K55 note edit).
    if deadline_changed and case.get("review") == "approved":
        case["review"] = "pending"
    return deadline_changed or note_changed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="report changes without writing")
    args = ap.parse_args()
    cases = [json.loads(l) for l in PATH.open(encoding="utf-8") if l.strip()]
    changed = [c["id"] for c in cases if update(c)]
    print(f"{len(changed)} case(s) {'would change' if args.check else 'changed'}: {changed}")
    if changed and not args.check:
        PATH.write_text("".join(json.dumps(c, ensure_ascii=False) + "\n" for c in cases), encoding="utf-8")


if __name__ == "__main__":
    main()
