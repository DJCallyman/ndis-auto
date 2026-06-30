"""Phase 2.2 — Manual-login helper for the myplace participant portal.

The user authenticates manually in the Playwright-controlled browser window
(Bitwarden passkey + Touch ID). This module detects when the browser is on
the myplace home page and returns; otherwise it prints a prompt and blocks
on `input()` until the user confirms the login is complete.

Public API:
    wait_for_myplace(page, *, max_attempts: int = 30, prompt_timeout_s: int = 600) -> None

The function returns once the live `window.location.href` contains
`myplace.ndis.gov.au`. The participant-portal hosts many authed sub-pages
(my-home, my-account, etc.), so we do NOT require a specific body marker
or path — host membership is the only signal. If the user is already
logged in (e.g., a previous script left the session alive in the same
user-data-dir), it returns immediately.

Usage from a script:
    from playwright.sync_api import sync_playwright
    from auth.login import wait_for_myplace

    with sync_playwright() as p:
        browser = p.chromium.launch_persistent_context(
            user_data_dir="./.cache/browser-profile",
            headless=False,
        )
        page = browser.new_page()
        page.goto("https://myplace.ndis.gov.au/")
        wait_for_myplace(page)
        # ... continue with the automation
        browser.close()

There is intentionally **no** session-save or session-load code. Every run
starts with a fresh manual login. (Phase 9 of the plan adds optional
session persistence; not implemented in this module.)
"""
from __future__ import annotations

import sys
import time
from typing import Iterable

from playwright.sync_api import Page, TimeoutError as PWTimeout

MYPLACE_URL = "https://myplace.ndis.gov.au/"
MYPLACE_HOST = "myplace.ndis.gov.au"
LOGIN_PROMPT = (
    "\n"
    "=================================================================\n"
    "  MANUAL LOGIN REQUIRED\n"
    "=================================================================\n"
    "  Please complete login in the browser window:\n"
    "    1. Click the Bitwarden extension icon in the browser toolbar\n"
    "    2. Select the saved passkey for myGov / NDIS\n"
    "    3. Confirm with Touch ID (or device passcode)\n"
    "  Once you can see ANY page on myplace (any URL starting with\n"
    "  https://myplace.ndis.gov.au/, e.g. my-account, my-home, or the\n"
    "  payment-request page),\n"
    "  return here and press <Enter> to continue.\n"
    "=================================================================\n"
)


def _is_on_myplace(page: Page) -> bool:
    """Return True if the current page is on the myplace host (any authed
    sub-page). The host check is the primary signal — once we're on
    `myplace.ndis.gov.au` we are authenticated, regardless of which
    sub-page (my-account, my-home, payment-request, etc.) is loaded.

    Sub-pages under /ndisstorefront/ (e.g. /my-account, /my-home, etc.) are
    all valid myplace destinations after login. We deliberately do NOT
    require a specific path or the body marker.

    We read the URL via `window.location.href` (the live DOM location)
    rather than `page.url`, because `page.url` reflects the most recent
    completed `goto` request, which can lag behind JS-driven redirects
    (e.g. myGov → myndisportal → myplace). The address bar always shows
    the live `window.location`, so that's what we trust.
    """
    try:
        current = page.evaluate("() => window.location.href")
    except Exception:
        current = page.url
    if not isinstance(current, str):
        current = page.url
    return MYPLACE_HOST in current


def wait_for_myplace(
    page: Page,
    *,
    initial_wait_s: float = 2.0,
    prompt_timeout_s: int = 600,
) -> None:
    """Block until the user has completed the myGov passkey flow and the
    page is on the myplace home/dashboard.

    Args:
        page: An already-open Playwright Page. Caller is responsible for
            navigating to https://myplace.ndis.gov.au/ first.
        initial_wait_s: How long to wait after the initial navigation
            before checking for the myplace landing. Allows the page to
            settle after a myGov auto-redirect.
        prompt_timeout_s: Maximum time (in seconds) the user has to
            complete the login. After this many seconds of unconfirmed
            prompts, the function raises a TimeoutError. The default
            (600s = 10 min) is generous enough for a slow Touch ID.

    Raises:
        TimeoutError: If the user cannot reach myplace within
            prompt_timeout_s.
        RuntimeError: If the page is closed before login completes.
    """
    time.sleep(initial_wait_s)

    if _is_on_myplace(page):
        print("[login] Already on myplace home — no manual login required.")
        return

    print(LOGIN_PROMPT, flush=True)
    start = time.monotonic()
    attempts = 0
    while True:
        try:
            input("  Press <Enter> once myplace home is visible: ")
        except EOFError as e:
            raise RuntimeError(
                "stdin closed before manual login completed. "
                "Re-run the script in an interactive terminal."
            ) from e
        attempts += 1

        # Re-check after the user pressed Enter
        if _is_on_myplace(page):
            print(f"[login] myplace detected after {attempts} prompt(s). Continuing.")
            return

        elapsed = time.monotonic() - start
        if elapsed > prompt_timeout_s:
            raise TimeoutError(
                f"Manual login not completed within {prompt_timeout_s} seconds. "
                f"URL is still: {page.url}. Aborting so you can investigate."
            )

        print(
            f"[login] Still not on myplace (URL: {page.url}). "
            f"Finish the login and press <Enter> again "
            f"(timeout in {int(prompt_timeout_s - elapsed)}s).",
            flush=True,
        )


__all__ = ["wait_for_myplace", "MYPLACE_URL", "MYPLACE_HOST"]
