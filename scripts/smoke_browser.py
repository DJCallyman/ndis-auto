#!/usr/bin/env python3
"""Phase 1.2 — Smoke test that Chromium can launch headed on macOS.

Opens example.com, captures a screenshot, exits. No portal interaction.

First run may trigger a one-time macOS Accessibility prompt for the
Playwright-bundled Chromium. Accept it once; subsequent runs are silent.

Verification: screenshots/smoke_test.png exists and is non-empty.
"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCREENSHOT = PROJECT_ROOT / "screenshots" / "smoke_test.png"


def main() -> int:
    SCREENSHOT.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, slow_mo=100)
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            page.goto("https://example.com", wait_until="domcontentloaded", timeout=15_000)
            # Give the page a moment to render
            page.wait_for_timeout(500)
            page.screenshot(path=str(SCREENSHOT), full_page=True)
            title = page.title()
        finally:
            browser.close()

    size = SCREENSHOT.stat().st_size if SCREENSHOT.exists() else 0
    print(f"Smoke test OK. Page title: {title!r}")
    print(f"Screenshot: {SCREENSHOT} ({size:,} bytes)")
    if size == 0:
        print("ERROR: screenshot is empty", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
