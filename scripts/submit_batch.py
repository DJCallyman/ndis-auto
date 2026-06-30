#!/usr/bin/env python3
"""Phase 6.1 — Submit a small batch of 3 claims (≥ 1 cancellation).

Loads myplace once via `wait_for_myplace`, then iterates `--rows` in
order, filling + submitting + verifying each. 60-second delay between
submissions. Stops on first error.

After this gate, wait 24 hours, then proceed to bulk.

Usage:
    python scripts/submit_batch.py --rows INV11P-016036,INV11P-016921,INV11P-017300
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from pathlib import Path

import pandas as pd
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from auth.login import wait_for_myplace  # noqa: E402
from scripts.submit_one import find_row, load_state, save_state  # noqa: E402
from scripts.submit_one import clean_original_row_ids, submit_one_in_session  # noqa: E402

OUT_DIR = PROJECT_ROOT / "screenshots" / "phase5"
CLAIMS_CSV = PROJECT_ROOT / "output" / "claims_to_submit.csv"
MYPLACE_URL = "https://myplace.ndis.gov.au/"
DELAY_BETWEEN_SECONDS = 60


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rows", required=True,
                    help="Comma-separated list of invoice numbers (≥ 1 cancellation).")
    return ap.parse_args()


def main() -> int:
    args = parse_args()
    invoices = [s.strip() for s in args.rows.split(",") if s.strip()]
    if len(invoices) < 2:
        print("ERROR: batch should have ≥ 2 rows (plan says 3 with ≥ 1 cancellation).",
              file=sys.stderr)
        return 1

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    rows = []
    for inv in invoices:
        r = find_row(inv)
        rows.append(r)
    cancellations = [r for r in rows if r["claim_type"] == "Cancellation Charges"]
    if not cancellations:
        print("WARN: batch contains no cancellation rows. Plan requires ≥ 1.",
              file=sys.stderr)

    state = load_state()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, slow_mo=150)
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 1000})
            page = context.new_page()
            page.goto(MYPLACE_URL, wait_until="domcontentloaded", timeout=20_000)
            wait_for_myplace(page)

            for i, row in enumerate(rows):
                inv = row["Invoice Number"]
                if inv in state:
                    print(f"[batch] Skip {inv} — already in state.")
                    continue
                print(f"\n[batch] {i+1}/{len(rows)}: {inv} | {row['claim_type']} | "
                      f"${row['Amount (AUD)']}")
                try:
                    pid = submit_one_in_session(page, row)
                except PWTimeout as e:
                    safe = inv.replace("/", "_")
                    page.screenshot(path=str(OUT_DIR / f"ERROR_{safe}.png"), full_page=True)
                    print(f"ERROR submitting {inv}: {e}", file=sys.stderr)
                    return 2

                safe = inv.replace("/", "_")
                page.screenshot(path=str(OUT_DIR / f"batch_{safe}.png"), full_page=True)

                from datetime import datetime, timezone
                state[inv] = {
                    "submitted_at": datetime.now(timezone.utc).isoformat(),
                    "service_date": row["Service Date"],
                    "amount_aud": row["Amount (AUD)"],
                    "description": f"{row['Service Type']} - {row['practitioner']}",
                    "claim_type": row["claim_type"],
                    "is_cancellation": bool(row["is_cancellation"]),
                    "merged_pair": bool(row["merged_pair"]),
                    "original_row_ids": clean_original_row_ids(row.get("original_row_ids")),
                    "payment_request_id": pid,
                    "confirmation_url": page.url,
                }
                for orig in clean_original_row_ids(row.get("original_row_ids")).split(","):
                    orig = orig.strip()
                    if orig and orig not in state:
                        state[orig] = state[inv]
                save_state(state)

                # Delay (skip after the last submission)
                if i < len(rows) - 1:
                    print(f"[batch] Sleeping {DELAY_BETWEEN_SECONDS}s before next row...")
                    time.sleep(DELAY_BETWEEN_SECONDS)
        finally:
            browser.close()
    print("\n[batch] Done. State written.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
