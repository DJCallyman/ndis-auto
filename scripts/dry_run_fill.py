#!/usr/bin/env python3
"""Phase 4.1 — Dry-run form fill (no submit by default).

Loads `output/claims_to_submit.csv`, finds the row whose `Invoice Number`
matches `--row`, opens myplace, navigates to "Add ... Payment Request",
fills the form via `auth.fill_form.fill_form`, takes a screenshot, and
**exits without clicking Next or Submit** (Phase 4.1 spec).

With `--submit`, clicks Next, then the declaration checkbox, then Submit.
This is the Phase 5 path and is gated on user sign-off.

Usage:
    python scripts/dry_run_fill.py --row INV-000347811
    python scripts/dry_run_fill.py --row INV11P-013404
    python scripts/dry_run_fill.py --row INV-000367388/INV-000368333 --submit
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import pandas as pd
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from auth.login import wait_for_myplace  # noqa: E402
from auth.fill_form import (  # noqa: E402
    fill_form,
    click_next,
    check_declaration_and_submit,
    navigate_to_add_payment_request,
)

OUT_DIR = PROJECT_ROOT / "screenshots" / "dry_run"
CLAIMS_CSV = PROJECT_ROOT / "output" / "claims_to_submit.csv"
MYPLACE_URL = "https://myplace.ndis.gov.au/"


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Dry-run form fill for a single row.")
    ap.add_argument("--row", required=True,
                    help="Invoice Number (e.g. INV-000347811 or the merged 'INV-000367388/INV-000368333') "
                         "to fill from the claims CSV.")
    ap.add_argument("--submit", action="store_true",
                    help="Click through Next + declaration + Submit (Phase 5 only).")
    return ap.parse_args()


def find_row(invoice: str) -> dict:
    # dtype=str on abn: the column is an 11-digit integer in the CSV, which
    # pandas auto-detects as int64. Playwright's fill() refuses ints.
    df = pd.read_csv(CLAIMS_CSV, dtype={"abn": str})
    matches = df[df["Invoice Number"].astype(str) == invoice]
    if matches.empty:
        raise SystemExit(
            f"ERROR: invoice {invoice!r} not found in {CLAIMS_CSV}. "
            f"First 5 available: {df['Invoice Number'].tolist()[:5]}"
        )
    if len(matches) > 1:
        raise SystemExit(f"ERROR: invoice {invoice!r} matches {len(matches)} rows.")
    return matches.iloc[0].to_dict()


def main() -> int:
    args = parse_args()
    row = find_row(args.row)
    print(f"[dry_run] Row: {row['Invoice Number']} | {row['Service Type']} | "
          f"{row['claim_type']} | ${row['Amount (AUD)']}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, slow_mo=150)
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 1000})
            page = context.new_page()
            page.goto(MYPLACE_URL, wait_until="domcontentloaded", timeout=20_000)
            wait_for_myplace(page)
            print("[dry_run] Login complete. Navigating to Add Payment Request...")
            navigate_to_add_payment_request(page)
            print("[dry_run] On Add Payment Request page. Filling form...")

            # Fill the form
            safe_name = args.row.replace("/", "_")
            screenshot = OUT_DIR / f"{safe_name}.png"
            try:
                fill_form(page, row, screenshot_path=screenshot)
            except PWTimeout as e:
                print(f"ERROR: timeout while filling form: {e}", file=sys.stderr)
                page.screenshot(path=str(OUT_DIR / f"ERROR_{safe_name}.png"),
                                full_page=True)
                return 2

            print(f"[dry_run] Screenshot: {screenshot}")
            if not args.submit:
                print("[dry_run] Exiting without clicking Next / Submit.")
                return 0

            # --- Phase 5 path: click Next (twice), declaration, Submit ---
            click_next(page, times=2)
            check_declaration_and_submit(page)
            page.screenshot(path=str(OUT_DIR / f"SUBMITTED_{safe_name}.png"),
                            full_page=True)
            print(f"[dry_run] Submitted. URL: {page.url}")
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
