#!/usr/bin/env python3
"""Phase 2.1 — Inspect public NDIS / myplace pages (no login).

Captures 2 screenshots of the public help + myGov login pages so we can
confirm the URL flow documented in `docs/portal_actual.md`. Does NOT log
into myplace.

Verification: 2 PNGs in screenshots/portal_inspection/.
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = PROJECT_ROOT / "screenshots" / "portal_inspection"

PUBLIC_PAGES: list[tuple[str, str]] = [
    (
        "01_ndis_help_how_to_make_a_claim",
        "https://www.ndis.gov.au/participants/working-with-your-providers/making-claim",
    ),
    (
        "02_mygov_login",
        "https://www.my.gov.au/SignIn",
    ),
]


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, slow_mo=200)
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 900})
            page = context.new_page()
            for name, url in PUBLIC_PAGES:
                print(f"[inspect] {name} ← {url}")
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=20_000)
                    page.wait_for_timeout(1_000)  # let it render
                except Exception as e:
                    print(f"  WARN: navigation failed: {e}", file=sys.stderr)
                out = OUT_DIR / f"{name}.png"
                page.screenshot(path=str(out), full_page=True)
                print(f"  saved: {out} ({out.stat().st_size:,} bytes)")
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
