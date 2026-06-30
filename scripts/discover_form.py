#!/usr/bin/env python3
"""Phase 3.2 — Discover the live form-field selectors.

Opens "Add my payment request" and prints every visible form input with
its id/name/type/required/dropdown options. Saves an empty-form screenshot.
Does NOT fill or submit.

Output:
    - screenshots/phase3/empty_form.png
    - docs/form_fields.md (selector map)
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from auth.login import wait_for_myplace  # noqa: E402

OUT_SCREENSHOT = PROJECT_ROOT / "screenshots" / "phase3" / "empty_form.png"
DOC_PATH = PROJECT_ROOT / "docs" / "form_fields.md"
MYPLACE_URL = "https://myplace.ndis.gov.au/"


def main() -> int:
    OUT_SCREENSHOT.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False, slow_mo=150)
        try:
            context = browser.new_context(viewport={"width": 1280, "height": 1000})
            page = context.new_page()
            page.goto(MYPLACE_URL, wait_until="domcontentloaded", timeout=20_000)
            wait_for_myplace(page)

            add_payment_request = re.compile(
                r"Add\b.{1,60}Payment Request", re.IGNORECASE | re.DOTALL
            )
            page.get_by_role("link", name=re.compile(r"Payment Request")).first.click()
            page.wait_for_load_state("domcontentloaded")
            page.wait_for_timeout(800)
            add_btn = page.get_by_role("link", name=add_payment_request)
            if add_btn.count() == 0:
                add_btn = page.get_by_role("button", name=add_payment_request)
            add_btn.first.click()
            page.wait_for_load_state("domcontentloaded")
            page.wait_for_timeout(1_000)

            page.screenshot(path=str(OUT_SCREENSHOT), full_page=True)

            # Dump all inputs/selects/textareas/buttons/checkboxes/radios
            info = page.evaluate(
                """
                () => {
                    const out = [];
                    const labels = document.querySelectorAll('label');
                    const labelMap = new Map();
                    labels.forEach(l => {
                        const forId = l.htmlFor;
                        if (forId) labelMap.set(forId, l.innerText.trim());
                    });
                    document.querySelectorAll('input, select, textarea').forEach(el => {
                        const id = el.id || '';
                        const name = el.name || '';
                        const type = (el.type || el.tagName).toLowerCase();
                        const required = el.required || el.getAttribute('aria-required') === 'true';
                        const placeholder = el.placeholder || '';
                        const labelText = id ? labelMap.get(id) || '' : '';
                        let options = [];
                        if (el.tagName === 'SELECT') {
                            options = Array.from(el.options).map(o => o.text.trim());
                        }
                        out.push({id, name, type, required, placeholder, labelText, options});
                    });
                    return out;
                }
                """
            )

            print(json.dumps(info, indent=2))

            # Write docs/form_fields.md
            lines = [
                "# Form field selectors — \"Add my payment request\"",
                "",
                f"Captured {OUT_SCREENSHOT.relative_to(PROJECT_ROOT)}",
                "",
                "Update `auth/fill_form.py` to match these if they diverge from",
                "the `claim-fields.md` spec.",
                "",
                "## Fields",
                "",
                "| Type | Name | ID | Label | Required | Options |",
                "|------|------|----|----|----------|---------|",
            ]
            for f in info:
                opts = "<br>".join(f.get("options") or []) or ""
                lines.append(
                    f"| {f['type']} | `{f['name']}` | `{f['id']}` | "
                    f"{f.get('labelText','')} | {f['required']} | {opts} |"
                )
            DOC_PATH.write_text("\n".join(lines) + "\n")
            print(f"[discover] Doc written: {DOC_PATH}")
        except PWTimeout as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 2
        finally:
            browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
