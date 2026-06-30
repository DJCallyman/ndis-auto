#!/usr/bin/env python3
"""Phase 5.1 — Submit a single real claim, persist the payment-request ID.

Launches a headed Chromium, navigates to myplace, logs in via the
manual-Bitwarden flow (`auth.login.wait_for_myplace`), then submits ONE
claim row and writes the outcome to `state/submissions.json`.

The bulk-run script (`scripts/bulk_run.py`) reuses `submit_one_in_session`
below to submit many rows in one session.

Usage:
    python scripts/submit_one.py --row INV11P-013404
    python scripts/submit_one.py --row INV-000367388/INV-000368333
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from playwright.sync_api import Page, sync_playwright, TimeoutError as PWTimeout

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from auth.login import wait_for_myplace, MYPLACE_URL  # noqa: E402
from auth.fill_form import (  # noqa: E402
    fill_form,
    click_next,
    check_declaration_and_submit,
    navigate_to_add_payment_request,
    return_to_add_payment_request,
)

STATE_PATH = PROJECT_ROOT / "state" / "submissions.json"
OUT_DIR = PROJECT_ROOT / "screenshots" / "phase5"
CLAIMS_CSV = PROJECT_ROOT / "output" / "claims_to_submit.csv"


# --- State persistence -------------------------------------------------------

def load_state() -> dict:
    if STATE_PATH.exists():
        with open(STATE_PATH) as f:
            return json.load(f)
    return {}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(STATE_PATH, "w") as f:
        # allow_nan=False: fail loudly instead of writing the invalid JSON
        # literal NaN (which json.load round-trips into a "nan" state key).
        json.dump(state, f, indent=2, sort_keys=True, allow_nan=False)


# --- Row lookup --------------------------------------------------------------

def find_row(invoice: str) -> dict:
    # dtype=str on abn: Playwright's fill() refuses ints.
    df = pd.read_csv(CLAIMS_CSV, dtype={"abn": str})
    matches = df[df["Invoice Number"].astype(str) == invoice]
    if matches.empty:
        raise SystemExit(f"ERROR: invoice {invoice!r} not in {CLAIMS_CSV}.")
    if len(matches) > 1:
        raise SystemExit(f"ERROR: invoice {invoice!r} matches {len(matches)} rows.")
    return matches.iloc[0].to_dict()


# --- Payment-request ID extraction -------------------------------------------

# Best-effort regex for "Payment Request ID: 1234567" / "Reference: ABC-123"
# etc. The 2026-06-10 recording did NOT show an ID on the confirmation page;
# this is a defensive fallback. The portal does not currently surface one.
PAYMENT_ID_RE = re.compile(
    r"(?:Payment\s*Request|Request\s*(?:ID|Number)|Reference)"
    r"(?:\s*(?:ID|Number))?\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-]{3,20})",
    re.IGNORECASE,
)


def capture_payment_id(page: Page) -> str:
    """Best-effort: pull a payment-request ID from the confirmation page.

    The portal does not currently display one (per 2026-06-10 recording).
    We try the body text first, then the URL, then fall back to "UNKNOWN".
    """
    try:
        body = page.inner_text("body", timeout=5_000)
        m = PAYMENT_ID_RE.search(body)
        if m:
            return m.group(1)
    except Exception:
        pass
    if "?" in page.url and "id=" in page.url:
        return page.url.split("id=", 1)[1].split("&", 1)[0]
    return "UNKNOWN"


# --- In-session submit (reusable by bulk_run.py) ----------------------------

def submit_one_in_session(page: Page, row: dict, *, require_return: bool = True) -> str:
    """Submit a single row using an already-authenticated `page`.

    Assumes the browser is currently on the my-account page (or any
    myplace sub-page). If we're not on the Add-claim tile page, navigates
    to it. After successful submit, ends back on the Add-claim tile page
    so the next call can submit the next row.

    Returns the captured payment-request ID (best-effort; may be "UNKNOWN").

    Raises:
        PWTimeout: if any selector fails. The caller should hard-stop.
    """
    invoice = row["Invoice Number"]
    safe_inv = str(invoice).replace("/", "_")

    # Take a "before" screenshot
    page.screenshot(path=str(OUT_DIR / f"before_{safe_inv}.png"), full_page=True)

    # Always start the next claim by walking the recorded DOM path.
    # `navigate_to_add_payment_request` is click-only, multi-strategy, and
    # safely no-ops when we're already on the Add form.
    navigate_to_add_payment_request(page)

    # Fill the form
    fill_form(page, row)
    print(f"  ✓ Form filled for {invoice}")
    page.screenshot(path=str(OUT_DIR / f"filled_{safe_inv}.png"), full_page=True)

    # Click Next twice (skip upload), declaration, Submit
    click_next(page, times=2)
    check_declaration_and_submit(page)
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(2_000)
    print(f"  ✓ Submitted {invoice}")
    page.screenshot(path=str(OUT_DIR / f"submitted_{safe_inv}.png"), full_page=True)

    # Capture payment-request ID
    pid = capture_payment_id(page)

    # Return to a fresh Add-claim form for the next row and verify readiness.
    # For single-submit runs this is optional; for batch/bulk it is required.
    try:
        return_to_add_payment_request(page)
        page.locator("[id='claim.supportStartDate-0']").first.wait_for(timeout=10_000)
        page.screenshot(path=str(OUT_DIR / f"ready_next_{safe_inv}.png"), full_page=True)
        print(f"  ✓ Returned to fresh Add-claim submission page")
    except PWTimeout as e:
        if require_return:
            raise
        print(f"  ! Submitted, but could not return to Add page: {e}")

    return pid


# --- State update ------------------------------------------------------------

def clean_original_row_ids(value) -> str:
    """Normalise original_row_ids to a plain string.

    pandas serialises empty cells as float NaN, which is truthy and
    str()s to "nan" — this previously poisoned state with a "nan" key.
    """
    s = "" if value is None else str(value).strip()
    if s.lower() in {"", "nan", "none"}:
        return ""
    return s


def record_submission(state: dict, row: dict, payment_id: str, confirmation_url: str) -> dict:
    """Append the row to state and (if merged) mark the originals too."""
    inv = row["Invoice Number"]
    state[inv] = {
        "submitted_at": datetime.now(timezone.utc).isoformat(),
        "service_date": row["Service Date"],
        "amount_aud": row["Amount (AUD)"],
        "description": f"{row['Service Type']} - {row['practitioner']}",
        "claim_type": row["claim_type"],
        "is_cancellation": bool(row["is_cancellation"]),
        "merged_pair": bool(row["merged_pair"]),
        "original_row_ids": clean_original_row_ids(row.get("original_row_ids")),
        "payment_request_id": payment_id,
        "confirmation_url": confirmation_url,
    }
    for orig in clean_original_row_ids(row.get("original_row_ids")).split(","):
        orig = orig.strip()
        if orig and orig not in state:
            state[orig] = state[inv]
    return state


# --- CLI ---------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--row", required=True, help="Invoice Number to submit.")
    return ap.parse_args()


def main() -> int:
    args = parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    row = find_row(args.row)
    print(f"[submit_one] {row['Invoice Number']} | {row['claim_type']} | "
          f"${row['Amount (AUD)']} | practitioner={row['practitioner']}")

    state = load_state()
    if row["Invoice Number"] in state:
        print(f"  Already in state: {state[row['Invoice Number']]}")
        print("  Use a different --row or delete from state/submissions.json.")
        return 1

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, slow_mo=150)
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 1000})
            page = context.new_page()
            page.goto(MYPLACE_URL, wait_until="domcontentloaded", timeout=20_000)
            wait_for_myplace(page)

            try:
                pid = submit_one_in_session(page, row, require_return=False)
            except PWTimeout as e:
                safe = str(row["Invoice Number"]).replace("/", "_")
                page.screenshot(path=str(OUT_DIR / f"ERROR_{safe}.png"), full_page=True)
                print(f"ERROR: {e}", file=sys.stderr)
                return 2

            state = record_submission(state, row, pid, page.url)
            save_state(state)
            print(f"  ✓ Payment-request ID: {pid}")
            print(f"  ✓ State written to: {STATE_PATH}")
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
