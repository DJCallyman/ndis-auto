#!/usr/bin/env python3
"""Phase 5.1 — Verify a single submission appears in the portal.

Loads `state/submissions.json`, navigates to "View Payment Requests" on
the myplace portal, and for the most recent (or `--invoice`) entry,
confirms the row is visible with matching amount, date, and description.

Reports PASS / FAIL and saves a screenshot.

Usage:
    python scripts/verify_submission.py
    python scripts/verify_submission.py --invoice <INVOICE_NUMBER>
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from auth.login import wait_for_myplace  # noqa: E402

STATE_PATH = PROJECT_ROOT / "state" / "submissions.json"
OUT_DIR = PROJECT_ROOT / "screenshots" / "phase5"
MYPLACE_URL = "https://myplace.ndis.gov.au/"


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser()
    ap.add_argument("--invoice", help="Specific invoice to verify; default = most recent.")
    return ap.parse_args()


def load_state() -> dict:
    if not STATE_PATH.exists():
        raise SystemExit(f"ERROR: {STATE_PATH} does not exist. Run submit_one first.")
    with open(STATE_PATH) as f:
        return json.load(f)


def find_invoice(state: dict, invoice: str | None) -> dict:
    if invoice is None:
        # Most recent
        if not state:
            raise SystemExit("ERROR: state is empty.")
        invoice = max(state, key=lambda k: state[k].get("submitted_at", ""))
    if invoice not in state:
        raise SystemExit(f"ERROR: invoice {invoice!r} not in state.")
    return state[invoice]


def main() -> int:
    args = parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    state = load_state()
    entry = find_invoice(state, args.invoice)
    invoice = entry["invoice"]
    amount = entry["amount_aud"]
    date_au = entry["service_date"]  # dd/mm/yyyy
    description = entry["description"]
    print(f"[verify] Looking for: {invoice} | {date_au} | ${amount} | {description!r}")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, slow_mo=150)
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 1000})
            page = context.new_page()
            page.goto(MYPLACE_URL, wait_until="domcontentloaded", timeout=20_000)
            wait_for_myplace(page)

            # Navigate: Payment Request link → View Payment Requests
            import re
            page.get_by_role("link", name=re.compile(r"Payment Request")).first.click()
            page.wait_for_load_state("domcontentloaded")
            page.wait_for_timeout(800)
            page.get_by_role("link", name="View Payment Requests").first.click()
            page.wait_for_load_state("domcontentloaded")
            page.wait_for_timeout(1_500)

            page.screenshot(path=str(OUT_DIR / f"view_payment_requests_{invoice.replace('/', '_')}.png"),
                            full_page=True)

            # Search the page for the invoice number / amount / description.
            # Portal HTML is a black box; we do a best-effort text match.
            body = page.inner_text("body", timeout=5_000)
            hits = {
                "invoice": invoice in body,
                "amount": f"${float(amount):.2f}" in body or amount in body,
                "date": date_au in body,
                "description": description in body,
            }
            print(f"[verify] Hits: {hits}")

            if all(hits.values()):
                print("[verify] PASS — row visible in portal with all expected fields.")
                page.screenshot(path=str(OUT_DIR / f"PASS_{invoice.replace('/', '_')}.png"),
                                full_page=True)
                return 0

            print("[verify] FAIL — at least one expected field missing. "
                  "Inspect the screenshot.", file=sys.stderr)
            return 1
        except PWTimeout as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 2
        finally:
            browser.close()


if __name__ == "__main__":
    sys.exit(main())
