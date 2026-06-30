#!/usr/bin/env python3
"""Phase 8.1+8.2 — Cross-check claims_to_submit.csv, submissions.json, and
the live "View Payment Requests" portal page. Write
`output/reconciliation_report.csv` and `output/final_claim_summary.md`.

Output columns:
    Invoice Number, Expected Amount, Submitted Amount, Portal Status, Match/Mismatch

Match logic per row:
    - If invoice (or its original_row_ids) is in state/submissions.json →
      submitted_amount = state[...]["amount_aud"], portal_status = "Submitted"
    - Else → "Not in state"
    - If the live "View Payment Requests" page also contains the invoice
      number, append "(visible in portal)" to the status.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pandas as pd
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from auth.login import wait_for_myplace  # noqa: E402

CLAIMS_CSV = PROJECT_ROOT / "output" / "claims_to_submit.csv"
STATE_PATH = PROJECT_ROOT / "state" / "submissions.json"
REPORT_CSV = PROJECT_ROOT / "output" / "reconciliation_report.csv"
SUMMARY_MD = PROJECT_ROOT / "output" / "final_claim_summary.md"
MYPLACE_URL = "https://myplace.ndis.gov.au/"


def load_state() -> dict:
    if not STATE_PATH.exists():
        return {}
    with open(STATE_PATH) as f:
        return json.load(f)


def live_portal_invoices(page) -> set[str]:
    """Open 'View Payment Requests', return set of invoice numbers visible."""
    page.get_by_role("link", name=re.compile(r"Payment Request")).first.click()
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(800)
    page.get_by_role(
        "link", name=re.compile(r"View\b.{1,60}Payment Request", re.IGNORECASE | re.DOTALL)
    ).first.click()
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(1_500)
    body = page.inner_text("body", timeout=5_000)
    # Match anything starting with INV- or INV11P- (and the merged composite)
    import re
    pattern = re.compile(r"(INV(?:\d+P)?-\d+(?:/INV(?:\d+P)?-\d+)?)")
    return set(pattern.findall(body))


def main() -> int:
    # dtype=str on abn: keeps it as a string everywhere downstream.
    df = pd.read_csv(CLAIMS_CSV, dtype={"abn": str})
    state = load_state()

    portal_visible: set[str] = set()
    use_live = "--no-portal" not in sys.argv
    if use_live:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=False, slow_mo=100)
            try:
                context = browser.new_context(viewport={"width": 1280, "height": 1000})
                page = context.new_page()
                page.goto(MYPLACE_URL, wait_until="domcontentloaded", timeout=20_000)
                wait_for_myplace(page)
                try:
                    portal_visible = live_portal_invoices(page)
                    print(f"[reconcile] Live portal shows {len(portal_visible)} invoice refs.")
                except PWTimeout as e:
                    print(f"WARN: live portal scan failed: {e}", file=sys.stderr)
            finally:
                browser.close()
    else:
        print("[reconcile] --no-portal: skipping live portal scan.")

    rows = []
    for _, r in df.iterrows():
        inv = r["Invoice Number"]
        expected_amt = r["Amount (AUD)"]
        merged = bool(r["merged_pair"])
        original_ids = [s.strip() for s in str(r.get("original_row_ids", "")).split(",") if s.strip()]

        # Is this row (or any of its originals) in state?
        submitted = None
        if inv in state:
            submitted = state[inv]
        else:
            for orig in original_ids:
                if orig in state:
                    submitted = state[orig]
                    break

        if submitted is None:
            portal_status = "Not in state"
            submitted_amt = ""
            match = "MISSING"
        else:
            submitted_amt = submitted.get("amount_aud", "")
            portal_status = "Submitted"
            in_portal = inv in portal_visible or any(o in portal_visible for o in original_ids)
            if in_portal:
                portal_status += " (visible in portal)"
            match = "MATCH" if str(submitted_amt) == str(expected_amt) else "AMOUNT_MISMATCH"

        rows.append({
            "Invoice Number": inv,
            "Service Date": r["Service Date"],
            "Service Type": r["Service Type"],
            "Provider": r["provider"],
            "Claim Type": r["claim_type"],
            "Is Cancellation": bool(r["is_cancellation"]),
            "Merged Pair": merged,
            "Expected Amount": expected_amt,
            "Submitted Amount": submitted_amt,
            "Payment Request ID": submitted.get("payment_request_id", "") if submitted else "",
            "Portal Status": portal_status,
            "Match": match,
        })

    rep = pd.DataFrame(rows)
    REPORT_CSV.parent.mkdir(parents=True, exist_ok=True)
    rep.to_csv(REPORT_CSV, index=False)

    # Markdown summary
    total = rep["Expected Amount"].astype(float).sum()
    submitted_total = pd.to_numeric(rep["Submitted Amount"], errors="coerce").fillna(0).sum()
    n_total = len(rep)
    n_match = (rep["Match"] == "MATCH").sum()
    n_missing = (rep["Match"] == "MISSING").sum()
    n_mismatch = (rep["Match"] == "AMOUNT_MISMATCH").sum()
    n_cancel = rep["Is Cancellation"].sum()
    n_merged = rep["Merged Pair"].sum()

    lines = [
        "# NDIS Claim Submission — Final Summary",
        "",
        f"- **Total claims**: {n_total}",
        f"- **Expected total**: ${total:,.2f}",
        f"- **Submitted total**: ${submitted_total:,.2f}",
        f"- **Matches**: {n_match}",
        f"- **Missing**: {n_missing}",
        f"- **Amount mismatches**: {n_mismatch}",
        f"- **Cancellation rows**: {n_cancel}",
        f"- **Merged pairs**: {n_merged}",
        "",
        "## Cancellations",
        "",
    ]
    for _, r in rep[rep["Is Cancellation"]].iterrows():
        lines.append(f"- {r['Invoice Number']} | {r['Service Date']} | "
                     f"${r['Expected Amount']} | payment_request_id: "
                     f"`{r['Payment Request ID']}`")
    lines += ["", "## Merged pair", ""]
    for _, r in rep[rep["Merged Pair"]].iterrows():
        lines.append(f"- {r['Invoice Number']} | {r['Service Date']} | "
                     f"${r['Expected Amount']} | payment_request_id: "
                     f"`{r['Payment Request ID']}`")
    lines += ["", "---", f"Generated: {pd.Timestamp.utcnow().isoformat()}",
              f"Source: `output/reconciliation_report.csv`"]

    SUMMARY_MD.write_text("\n".join(lines) + "\n")

    print(f"[reconcile] Report: {REPORT_CSV}")
    print(f"[reconcile] Summary: {SUMMARY_MD}")
    print(f"[reconcile] Matches: {n_match} | Missing: {n_missing} | "
          f"Mismatches: {n_mismatch}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
