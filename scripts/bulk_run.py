#!/usr/bin/env python3
"""Phase 7.1 — Bulk submit all remaining rows with safety rails.

Reads `state/submissions.json` for idempotency, then iterates
`output/claims_to_submit.csv` in date order. Per row:
  - Skip if invoice (or any of its original_row_ids) is already in state.
  - Navigate to Add my payment request.
  - fill_form + Next + Next + declaration + Submit.
  - Capture payment-request ID.
  - Append to state.
  - Sleep DELAY_BETWEEN_SECONDS (default 45).
  - Take a screenshot.

After every `--checkpoint-every` rows (default 10), prompt
`Continue? (yes/no/quit)` via terminal input.

Daily cap = `--daily-cap` (default 50).

Hard stop on any error (no automatic retry).

Usage:
    python scripts/bulk_run.py --dry-run                # fill + screenshot, no submit
    python scripts/bulk_run.py --dry-run --limit 5      # just 5 rows
    python scripts/bulk_run.py                          # real submit
    python scripts/bulk_run.py --delay 30 --limit 20    # override delay + cap rows this run
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from auth.login import wait_for_myplace  # noqa: E402
from auth.fill_form import fill_form, navigate_to_add_payment_request  # noqa: E402
from scripts.submit_one import (  # noqa: E402
    clean_original_row_ids,
    load_state,
    save_state,
    submit_one_in_session,
)
from auth.fill_form import return_to_add_payment_request as nav_back_to_add  # noqa: E402

OUT_DIR = PROJECT_ROOT / "screenshots" / "bulk_run"
CLAIMS_CSV = PROJECT_ROOT / "output" / "claims_to_submit.csv"
MYPLACE_URL = "https://myplace.ndis.gov.au/"

# Target gap between submissions (seconds). The adaptive loop below extends
# this dynamically when a previous cycle took longer than the target — i.e.
# the portal was slow — so the next row still gets at least the requested
# breathing room.
DEFAULT_GAP_SECONDS = 5
MAX_GAP_SECONDS = 30


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="Fill + screenshot but never click Submit.")
    ap.add_argument("--delay", type=int, default=5,
                    help="Seconds to wait between submissions (default 5).")
    ap.add_argument("--max-delay", type=int, default=30,
                    help="Upper bound for adaptive slow-page delay in seconds (default 30).")
    ap.add_argument("--checkpoint-every", type=int, default=10,
                    help="Pause and prompt Continue? every N rows (default 10).")
    ap.add_argument("--daily-cap", type=int, default=50,
                    help="Maximum submissions per run (default 50).")
    ap.add_argument("--limit", type=int, default=None,
                    help="Override the daily cap and run at most N rows.")
    return ap.parse_args()


def filter_remaining(df: pd.DataFrame, state: dict) -> pd.DataFrame:
    """Drop rows whose invoice OR any of original_row_ids is already in state."""
    def is_done(row):
        if row["Invoice Number"] in state:
            return True
        for orig in clean_original_row_ids(row.get("original_row_ids")).split(","):
            orig = orig.strip()
            if orig and orig in state:
                return True
        return False
    return df[~df.apply(is_done, axis=1)].reset_index(drop=True)


def main() -> int:
    args = parse_args()
    # dtype=str on abn: Playwright's fill() refuses ints.
    df = pd.read_csv(CLAIMS_CSV, dtype={"abn": str})
    state = load_state()
    remaining = filter_remaining(df, state)
    cap = args.limit if args.limit is not None else args.daily_cap
    if len(remaining) > cap:
        print(f"[bulk] {len(remaining)} rows remaining; capping at {cap} (--daily-cap).")
        remaining = remaining.iloc[:cap].reset_index(drop=True)

    print(f"[bulk] Already submitted: {len(state)}")
    print(f"[bulk] Will process: {len(remaining)}  (dry-run={args.dry_run})")
    if remaining.empty:
        print("[bulk] Nothing to do.")
        return 0

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, slow_mo=150)
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 1000})
            page = context.new_page()
            page.goto(MYPLACE_URL, wait_until="domcontentloaded", timeout=20_000)
            wait_for_myplace(page)

            # Initialise before the loop so the first cycle has a valid start.
            cycle_started = time.monotonic()
            for i, (_, row) in enumerate(remaining.iterrows()):
                inv = row["Invoice Number"]
                print(f"\n[bulk] {i+1}/{len(remaining)}: {inv} | {row['claim_type']} | "
                      f"${row['Amount (AUD)']}")
                safe = inv.replace("/", "_")
                try:
                    if args.dry_run:
                        # Fill, screenshot, exit without submit
                        navigate_to_add_payment_request(page)
                        fill_form(page, row, screenshot_path=OUT_DIR / f"{safe}.png")
                        print(f"  [dry-run] screenshot: {OUT_DIR / f'{safe}.png'}")
                        # After fill, the form is still on the Add-claim page.
                        # For the next row, we don't need to navigate anywhere
                        # (filling a fresh form on the same page). Just a
                        # small settle wait so the form re-renders cleanly.
                        page.wait_for_timeout(800)
                    else:
                        cycle_started = time.monotonic()
                        pid = submit_one_in_session(page, row.to_dict())
                        page.screenshot(path=str(OUT_DIR / f"{safe}.png"), full_page=True)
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
                        print(f"  ✓ payment_request_id: {pid}")
                except PWTimeout as e:
                    page.screenshot(path=str(OUT_DIR / f"ERROR_{safe}.png"), full_page=True)
                    print(f"ERROR: {e}", file=sys.stderr)
                    return 2

                # Checkpoint prompt
                if (i + 1) % args.checkpoint_every == 0 and (i + 1) < len(remaining):
                    ans = input(f"  Continue? (yes/no/quit) [{i+1}/{len(remaining)} done]: ").strip().lower()
                    if ans in {"no", "n", "quit", "q"}:
                        print("[bulk] User requested stop. State preserved.")
                        return 0
                    if ans not in {"yes", "y", ""}:
                        print(f"  Unrecognized answer {ans!r} — continuing.")

                # Adaptive delay between submissions.
                # If the previous cycle (submit + return) already took longer
                # than the requested gap, we don't add anything — the portal
                # is naturally pacing us. Otherwise we sleep the difference,
                # capped at --max-delay so a single slow page never blocks
                # the queue for too long.
                if (i + 1) < len(remaining) and not args.dry_run:
                    target = args.delay
                    cap = args.max_delay
                    cycle = time.monotonic() - cycle_started
                    if cycle >= target:
                        print(f"  Cycle took {cycle:.1f}s (>= target {target}s); no extra wait.")
                    else:
                        sleep_for = min(target - cycle, cap)
                        print(f"  Cycle took {cycle:.1f}s; sleeping {sleep_for:.1f}s "
                              f"(target {target}s, cap {cap}s) before next row...")
                        time.sleep(sleep_for)
        finally:
            browser.close()

    print(f"\n[bulk] Done. Submitted: {len(state)}. "
          f"Run `python scripts/verify_submission.py` to spot-check.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
