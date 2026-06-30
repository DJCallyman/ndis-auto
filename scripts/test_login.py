#!/usr/bin/env python3
"""Phase 3.1 — Manual login + navigation test.

Launches headed Chromium, navigates to myplace, calls
`auth.login.wait_for_myplace(page)`, then clicks "My Payment Request" and
confirms "Add my payment request" is visible. Saves 4 screenshots into
`screenshots/phase3/`. **Exits without clicking "Add my payment request".**

Screenshots:
    01_login_or_mygov.png     — what we see before login (or myplace if already authed)
    02_mygov_or_myservices.png — myGov sign-in if redirected
    03_myplace_home.png       — myplace home after successful manual login
    04_payment_request_menu.png — "My Payment Request" page (Add button visible)
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from auth.login import wait_for_myplace  # noqa: E402

# The "Payment Request" link in myplace's left nav is personalised to the
# person you're acting as, e.g. "My Payment Request" or "<participant>'s
# Payment Request". Match the stable suffix only.
PAYMENT_REQUEST_LINK = re.compile(r"Payment Request")
# The "Add ... Payment Request" tile on the sub-menu is also personalised,
# e.g. "Add <participant>'s Payment Request" or "Add my payment request".
# Match "Add" + anything + "Payment Request" so we hit the right tile (not
# the "View ... Payment Request" tile).
ADD_PAYMENT_REQUEST = re.compile(r"Add\b.{1,60}Payment Request", re.IGNORECASE | re.DOTALL)

OUT_DIR = PROJECT_ROOT / "screenshots" / "phase3"
MYPLACE_URL = "https://myplace.ndis.gov.au/"


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, slow_mo=150)
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 900})
            page = context.new_page()

            # 1. Navigate to myplace (will probably redirect to myGov)
            print(f"[test_login] Navigating to {MYPLACE_URL}")
            try:
                page.goto(MYPLACE_URL, wait_until="domcontentloaded", timeout=20_000)
            except PWTimeout as e:
                print(f"  WARN: {e}", file=sys.stderr)
            page.wait_for_timeout(1_000)
            page.screenshot(path=str(OUT_DIR / "01_login_or_mygov.png"), full_page=True)
            print(f"  saved: 01_login_or_mygov.png")

            # 2. (Optional) myGov interstitial
            if "myplace.ndis.gov.au" not in page.url:
                page.screenshot(path=str(OUT_DIR / "02_mygov_or_myservices.png"), full_page=True)
                print(f"  saved: 02_mygov_or_myservices.png")

            # 3. Manual login wait
            print("[test_login] Waiting for manual login (press Enter in the browser window)...")
            wait_for_myplace(page)
            page.wait_for_timeout(1_000)
            page.screenshot(path=str(OUT_DIR / "03_myplace_home.png"), full_page=True)
            print(f"  saved: 03_myplace_home.png  (URL: {page.url})")

            # 4. Click the "Payment Request" link (label is personalised —
            # e.g. "My Payment Request" or "<participant>'s Payment Request")
            print('[test_login] Clicking "Payment Request" link...')
            try:
                page.get_by_role("link", name=PAYMENT_REQUEST_LINK).first.click(timeout=10_000)
            except PWTimeout:
                # Fallback: find by text
                page.locator("text=/Payment Request/").first.click(timeout=10_000)
            page.wait_for_load_state("domcontentloaded")
            page.wait_for_timeout(1_500)
            page.screenshot(path=str(OUT_DIR / "04_payment_request_menu.png"), full_page=True)
            print(f"  saved: 04_payment_request_menu.png")

            # 5. Verify the "Add <Name>'s Payment Request" tile is visible
            print("[test_login] Looking for the Add-payment-request tile...")
            add_btn = page.get_by_role("link", name=ADD_PAYMENT_REQUEST)
            if add_btn.count() == 0:
                add_btn = page.get_by_role("button", name=ADD_PAYMENT_REQUEST)
            visible = add_btn.first.is_visible() if add_btn.count() else False
            if not visible:
                print("  WARN: 'Add ... Payment Request' tile is NOT visible. "
                      "Inspect the screenshot to confirm the flow.", file=sys.stderr)
                return 1
            print("  OK: 'Add ... Payment Request' tile is visible.")
            print("[test_login] Exiting WITHOUT clicking the button (per Phase 3.1 spec).")
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
