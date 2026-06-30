"""Phase 4 — Form-fill module for the myplace "Add {participant}'s Payment Request" page.

This module is the **single source of truth** for translating a row from
`output/claims_to_submit.csv` into a filled "Add {participant}'s Payment Request"
form. The selectors and field sequence are derived from
`output/recorded_actions.py` (Playwright codegen output of a real submitted
claim, 2026-06-10). See `docs/form_fields.md` for the complete selector map.

When a selector is wrong, update it here AND in `docs/form_fields.md`.

Public API:
    PROVIDERS: dict — provider → {name, abn, service_types}
    SUPPORT_CATEGORY_VALUE: str — the `value` attribute for the Support
        Category `<select>` (literal `"CB_DAILY_ACTIVITY?58952066"`)
    CANCELLATION_REASON: str — the displayed label for the cancellation
        reason. The portal's option `value` is loaded dynamically; we
        select by `label` instead.
    fill_form(page, row, *, screenshot_path=None) -> None
    click_next(page, *, times=2, settle_ms=800) -> None
    check_declaration_and_submit(page) -> None
    return_to_add_payment_request(page) -> None

The function:
  1. Asserts the row's `Service Type` is allowed by its mapped provider
     (HARD HALT if not — never guess a provider).
  2. Fills `Support Start Date` and `Support End Date` with
     `row["Service Date"]` (dd/mm/yyyy). The form auto-populates with
     today, so we always overwrite.
  3. Polls `Claim Type` until it is no longer `disabled`, then selects
     the value matching `row["claim_type"]`.
  4. If `is_cancellation`, polls `Cancellation Reason` until populated
     and selects "No show due to health reason".
  5. Selects `Support Category` (always `CB Daily Activity`).
  6. Fills `Amount` (via `placeholder="eg."` — no label).
  7. Fills `Provider, Business or Person`.
  8. Clicks `Yes` on the ABN toggle.
  9. Fills `Provider ABN`.
 10. Fills `Description` as `{Service Type} - {Practitioner}`.

It does NOT click "Next" or "Submit" — callers control submission via an
explicit click. The companion `submit_one_in_session()` helper in
`scripts/submit_one.py` handles Submit + the post-submit Return-to-menu
loop for bulk runs.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, TimeoutError as PWTimeout

from auth.config import (
    NDIS_PARTICIPANT_NUMBER,
    PAYMENT_REQUEST_LINK_LABEL,
    ADD_PAYMENT_REQUEST_LABEL,
    PROVIDERS,
)

# --- Provider + category tables (single source of truth) ---------------------
# PROVIDERS is loaded from environment variables by auth/config.py.
# See .env.example for the PROVIDER_* naming convention.

# Support Category <select> uses this literal value, not the display text
# "CB Daily Activity(58952066)". The `?` is a real character in the
# value attribute. See docs/form_fields.md.
SUPPORT_CATEGORY_VALUE = "CB_DAILY_ACTIVITY?58952066"

# Display labels for the Claim Type <select>. The recording used
# "Direct service" as the default; "Cancellation Charges" is the
# value for cancellation rows (per claim-fields.md and plan.md).
CLAIM_TYPE_DIRECT_SERVICE = "Direct service"
CLAIM_TYPE_CANCELLATION = "Cancellation Charges"

# Cancellation Reason display label (the option `value` is not yet
# captured in a recording — we select by label, which is more robust).
CANCELLATION_REASON = "No show due to health reason"

# Field labels the form actually uses (with the trailing `:` / `*`).
LABEL_SUPPORT_START_DATE = "Support Start Date:"
LABEL_SUPPORT_END_DATE = "Support End Date:"
LABEL_CLAIM_TYPE = "Claim Type:"
LABEL_CANCELLATION_REASON = "Cancellation Reason:"
LABEL_SUPPORT_CATEGORY = "Support Category:"
LABEL_PROVIDER_NAME = "Provider, Business or Person:"
LABEL_PROVIDER_ABN = "Provider, Business or Person ABN:"
LABEL_DESCRIPTION = "Description of support or service provided:"

# Stable DOM ids from docs/form_fields.md and recorded_actions.py.
ID_SUPPORT_CATEGORY = "claim-supportCategory-0"
ID_CLAIM_TYPE = "claim-claimType-0"
ID_CANCELLATION_REASON = "claim-claimReason-0"
ID_SUPPORT_START_DATE = "claim.supportStartDate-0"
ID_SUPPORT_END_DATE = "claim.supportEndDate-0"

# The Amount field has no visible label — only a `placeholder="eg."`.
AMOUNT_PLACEHOLDER = "eg."

# ABN toggle is a pair of radio buttons labelled "Yes" / "No". We always
# click "Yes".
ABN_YES_LABEL = "Yes"

# --- Validation --------------------------------------------------------------

_AMOUNT_RE = re.compile(r"^\$?\s*([0-9]+(?:\.[0-9]{1,2})?)\s*$")
_DATE_RE = re.compile(r"^\d{2}/\d{2}/\d{4}$")


def _validate_row(row: dict[str, Any]) -> None:
    """Raise ValueError if the row is missing required columns or has an
    unmapped provider/service-type combination."""
    required = [
        "Invoice Number", "Service Date", "Amount (AUD)", "Service Type",
        "is_cancellation", "claim_type", "provider", "abn", "practitioner",
    ]
    missing = [c for c in required if c not in row]
    if missing:
        raise ValueError(f"Row is missing required columns: {missing}")

    provider = row["provider"]
    if provider not in PROVIDERS:
        raise ValueError(
            f"Unknown provider {provider!r}. Known: {list(PROVIDERS)}. "
            f"Add it to PROVIDERS in auth/fill_form.py before re-running."
        )
    allowed_types = PROVIDERS[provider]["service_types"]
    if row["Service Type"] not in allowed_types:
        raise ValueError(
            f"Provider {provider!r} does not accept Service Type "
            f"{row['Service Type']!r}. Allowed: {allowed_types}. "
            f"Invoice: {row.get('Invoice Number')!r}."
        )
    if str(row["abn"]) != PROVIDERS[provider]["abn"]:
        raise ValueError(
            f"Row ABN {row['abn']!r} does not match provider {provider!r} "
            f"ABN {PROVIDERS[provider]['abn']!r}. Refusing to fill."
        )

    if not _DATE_RE.match(str(row["Service Date"])):
        raise ValueError(
            f"Service Date {row['Service Date']!r} is not dd/mm/yyyy. "
            f"Preflight should have normalised this — check preflight.py."
        )
    if not _AMOUNT_RE.match(str(row["Amount (AUD)"])):
        raise ValueError(
            f"Amount {row['Amount (AUD)']!r} is not a valid decimal."
        )


def _normalise_amount(raw: Any) -> str:
    m = _AMOUNT_RE.match(str(raw))
    if not m:
        raise ValueError(f"Invalid amount: {raw!r}")
    return f"{float(m.group(1)):.2f}"


def _normalise_date(raw: Any) -> str:
    """Ensure the date is in dd/mm/yyyy. The preflight already normalises
    this, but we double-check here in case a row is added by hand."""
    s = str(raw).strip()
    if not _DATE_RE.match(s):
        raise ValueError(
            f"Date {raw!r} is not dd/mm/yyyy. "
            f"Preflight should have normalised this."
        )
    return s


# --- Low-level helpers (one per selector pattern) ----------------------------

def _wait_until_enabled(
    page: Page,
    label: str,
    *,
    control_id: str | None = None,
    timeout_ms: int = 10_000,
) -> None:
    """Wait until a `<select>` identified by its label is no longer disabled.

    The portal's AngularJS form cascades enable-state: dates unlock Claim
    Type, Claim Type unlocks Cancellation Reason, etc. We poll `is_disabled`
    on the underlying element until it's clear, with a generous timeout.
    """
    deadline_ms = timeout_ms
    poll_ms = 200
    elapsed = 0
    while elapsed < deadline_ms:
        try:
            if control_id:
                disabled = page.evaluate(
                    """(id) => {
                        const el = document.getElementById(id);
                        return el ? el.disabled : null;
                    }""",
                    control_id,
                )
                if disabled is False:
                    return
                page.wait_for_timeout(poll_ms)
                elapsed += poll_ms
                continue

            disabled = page.evaluate(
                """(label) => {
                    const norm = (s) => (s || '')
                        .toLowerCase()
                        .replace(/[^a-z0-9]+/g, ' ')
                        .trim();
                    const wanted = norm(label);
                    const labels = document.querySelectorAll('label');
                    for (const l of labels) {
                        const txt = norm(l.innerText || '');
                        const matches = txt === wanted || txt.includes(wanted) || wanted.includes(txt);
                        if (matches) {
                            const id = l.htmlFor;
                            if (id) {
                                const el = document.getElementById(id);
                                if (el) return el.disabled;
                            }
                            // Fallback for labels without htmlFor.
                            const container = l.closest('div, td, th, li, p, form') || l.parentElement;
                            if (container) {
                                const el = container.querySelector('select, input, textarea');
                                if (el) return el.disabled;
                            }
                        }
                    }
                    return null;  // element not found yet
                }""",
                label,
            )
            if disabled is False:
                return
        except Exception:
            pass
        page.wait_for_timeout(poll_ms)
        elapsed += poll_ms
    raise PWTimeout(
        f"Field with label {label!r}"
        f"{f' (id={control_id!r})' if control_id else ''} "
        f"did not become enabled within {timeout_ms}ms. "
        f"Either the form is in a stuck state or the trigger that unlocks it "
        f"was not met. Check the prior fields."
    )


def _get_select_locator(page: Page, label: str, control_id: str | None = None):
    if control_id and page.locator(f"#{control_id}").count() > 0:
        return page.locator(f"#{control_id}").first
    return page.get_by_label(label, exact=False).first


def _select_by_label(
    page: Page,
    label: str,
    value: str,
    *,
    control_id: str | None = None,
    timeout: int = 20_000,
) -> None:
    """Select an option in a `<select>` identified by its label text.

    `value` is the option's `value` attribute. We first wait for the
    select to be enabled (cascading enable state).
    """
    _wait_until_enabled(page, label, control_id=control_id, timeout_ms=timeout)
    locator = _get_select_locator(page, label, control_id)
    locator.select_option(value=value, timeout=1_200)


def _normalise_option_text(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip()).casefold()


def _is_cancellation_claim_type(claim_type: str) -> bool:
    text = _normalise_option_text(claim_type)
    return text == "cancellation" or "cancellation" in text


def _option_pairs(locator) -> list[tuple[str, str]]:
    """Return [(value, label)] for options on a select locator."""
    options = locator.locator("option")
    count = options.count()
    pairs: list[tuple[str, str]] = []
    for i in range(count):
        opt = options.nth(i)
        try:
            value = opt.get_attribute("value") or ""
            label = (opt.inner_text() or "").strip()
        except Exception:
            continue
        pairs.append((value, label))
    return pairs


def _select_option_fuzzy(
    page: Page,
    field_label: str,
    target: str,
    *,
    control_id: str | None = None,
    timeout_ms: int = 12_000,
) -> None:
    """Select an option by tolerant match on either value or label.

    This is used for Claim Type because different sessions may expose small
    variations in value/label casing or spacing (e.g. "Cancellation Charges"
    vs "Cancellation charges").
    """
    _wait_until_enabled(page, field_label, control_id=control_id, timeout_ms=timeout_ms)
    locator = _get_select_locator(page, field_label, control_id)

    # Try exact value first (fast path).
    try:
        locator.select_option(value=target, timeout=1_200)
        return
    except Exception:
        pass

    # Then exact label.
    try:
        locator.select_option(label=target, timeout=1_200)
        return
    except Exception:
        pass

    # Finally, scan current options and pick a case/whitespace-insensitive match.
    expected = _normalise_option_text(target)
    options = locator.locator("option")
    count = options.count()
    for i in range(count):
        opt = options.nth(i)
        try:
            value = opt.get_attribute("value") or ""
            label = opt.inner_text() or ""
        except Exception:
            continue
        if _normalise_option_text(value) == expected or _normalise_option_text(label) == expected:
            # Prefer selecting by value when available; otherwise by label.
            if value:
                locator.select_option(value=value, timeout=1_200)
            else:
                locator.select_option(label=label, timeout=1_200)
            return

    raise PWTimeout(
        f"Could not match option {target!r} for field {field_label!r}. "
        f"The select was enabled but no matching value/label was found."
    )


def _select_claim_type_mode(page: Page, *, cancellation: bool) -> None:
    """Select Claim Type by semantic mode (direct vs cancellation).

    The portal text for cancellation can vary slightly across environments,
    so we match by keyword instead of a strict literal.
    """
    _wait_until_enabled(page, LABEL_CLAIM_TYPE, control_id=ID_CLAIM_TYPE, timeout_ms=12_000)
    locator = _get_select_locator(page, LABEL_CLAIM_TYPE, ID_CLAIM_TYPE)

    pairs = _option_pairs(locator)
    if not pairs:
        raise PWTimeout("Claim Type select has no options to choose from.")

    def score(value: str, label: str) -> int:
        text = _normalise_option_text(f"{value} {label}")
        if cancellation:
            # Strong preference for explicit cancellation entries.
            if "cancellation" in text:
                return 100
            if "cancel" in text:
                return 80
            return 0
        # Direct-service preference.
        if "direct service" in text:
            return 100
        if "direct" in text:
            return 80
        return 0

    ranked = sorted(((score(v, l), v, l) for v, l in pairs), reverse=True)
    best_score, best_value, best_label = ranked[0]
    if best_score <= 0:
        mode = "cancellation" if cancellation else "direct service"
        raise PWTimeout(
            f"Could not find a Claim Type option for {mode}. "
            f"Available labels: {[l for _, l in pairs]}"
        )

    if best_value:
        locator.select_option(value=best_value, timeout=1_200)
    else:
        locator.select_option(label=best_label, timeout=1_200)


def _assert_selected_option_matches(
    page: Page,
    field_label: str,
    expected: str,
    *,
    control_id: str | None = None,
) -> None:
    """Verify the selected option label/value matches expected text.

    This avoids silent false-positives where a select call returns but the
    form keeps the prior value due to framework-level veto logic.
    """
    got = page.evaluate(
        """(params) => {
            const label = params.label;
            const controlId = params.controlId;
            if (controlId) {
                const sel = document.getElementById(controlId);
                if (sel && sel.tagName === 'SELECT') {
                    const opt = sel.options[sel.selectedIndex];
                    return ((opt && opt.text) || sel.value || '').trim();
                }
            }
            const labels = [...document.querySelectorAll('label')];
            const norm = (s) => (s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
            const wanted = norm(label);
            let sel = null;
            for (const l of labels) {
                const txt = norm(l.innerText || '');
                const matches = txt === wanted || txt.includes(wanted) || wanted.includes(txt);
                if (!matches) continue;
                if (l.htmlFor) {
                    const el = document.getElementById(l.htmlFor);
                    if (el && el.tagName === 'SELECT') {
                        sel = el;
                        break;
                    }
                }
            }
            if (!sel) return '';
            const opt = sel.options[sel.selectedIndex];
            return ((opt && opt.text) || sel.value || '').trim();
        }""",
        {"label": field_label, "controlId": control_id},
    )
    if _normalise_option_text(got) != _normalise_option_text(expected):
        raise PWTimeout(
            f"Selected option for {field_label!r} is {got!r}, expected {expected!r}."
        )


def _select_cancellation_reason(
    page: Page,
    display_label: str,
    *,
    control_id: str | None = None,
) -> None:
    """Select a Cancellation Reason by its display label, not value.

    The static HTML for the Cancellation Reason `<select>` is empty; the
    options are populated by JS after Claim Type is set. We poll until the
    matching option appears, then select it.
    """
    deadline_ms = 10_000
    poll_ms = 200
    elapsed = 0
    locator = _get_select_locator(page, LABEL_CANCELLATION_REASON, control_id)
    expected = _normalise_option_text(display_label)
    while elapsed < deadline_ms:
        try:
            # Try to select by label — Playwright will fail if option
            # doesn't exist yet.
            locator.select_option(label=display_label, timeout=1_200)
            return
        except Exception:
            # If exact label doesn't exist, try semantic match against loaded options.
            pairs = _option_pairs(locator)
            if pairs:
                for value, label in pairs:
                    text = _normalise_option_text(label)
                    if text == expected or expected in text or "health" in text:
                        if value:
                            locator.select_option(value=value, timeout=1_200)
                        else:
                            locator.select_option(label=label, timeout=1_200)
                        return
        page.wait_for_timeout(poll_ms)
        elapsed += poll_ms
    raise PWTimeout(
        f"Cancellation Reason option {display_label!r} never appeared. "
        f"Make sure Claim Type was set to a cancellation value first."
    )


def _fill_text_by_label(page: Page, label: str, value: Any) -> None:
    # Playwright's fill() requires a string. Coerce defensively so callers
    # can pass raw CSV values (where abn / invoice numbers may have been
    # read as int64 by pandas).
    page.get_by_label(label, exact=False).first.fill(str(value))


def _fill_amount_by_placeholder(page: Page, value: Any) -> None:
    page.get_by_placeholder(AMOUNT_PLACEHOLDER, exact=False).first.fill(str(value))


def _check_yes(page: Page) -> None:
    page.get_by_label(ABN_YES_LABEL, exact=True).first.check()


# --- Public API --------------------------------------------------------------

def fill_form(
    page: Page,
    row: dict[str, Any],
    *,
    screenshot_path: str | Path | None = None,
) -> None:
    """Fill the "Add {participant}'s Payment Request" form with values from `row`.

    Does NOT click Next / Submit. Caller decides what to do next.

    Raises:
        ValueError: on row validation failure.
        PWTimeout: if a field does not become available (the live DOM
            diverges from our assumptions — update this module and rerun
            Phase 4.1).
    """
    _validate_row(row)

    service_date = _normalise_date(row["Service Date"])
    amount = _normalise_amount(row["Amount (AUD)"])

    # 1. Support Start Date and End Date (overwrite the auto-filled "today")
    #
    # The recorded workflow filled dates, then immediately went to
    # Support Category (not Claim Type). The form's enable-cascade is:
    #   dates filled  →  Support Category enabled
    #   Support Category selected  →  Claim Type enabled
    # So we must follow that order, otherwise Claim Type stays disabled
    # and our _select_by_label poll expires with a TimeoutError.
    start_field = page.get_by_label(LABEL_SUPPORT_START_DATE, exact=False).first
    end_field = page.get_by_label(LABEL_SUPPORT_END_DATE, exact=False).first
    start_field.fill(service_date)
    end_field.click()
    end_field.fill(service_date)
    # Blur End Date by clicking the page heading — this fires the change
    # event and unlocks the Support Category select.
    try:
        page.locator("h1").first.click()
    except Exception:
        page.mouse.click(10, 10)
    page.wait_for_timeout(1_500)  # let the cascade reach Support Category

    # 2. Support Category (always CB Daily Activity). Selecting this
    # unlocks the Claim Type select — that is the actual trigger.
    _select_by_label(
        page,
        LABEL_SUPPORT_CATEGORY,
        SUPPORT_CATEGORY_VALUE,
        control_id=ID_SUPPORT_CATEGORY,
    )
    # Force blur/change handling so the Claim Type enable-cascade fires.
    try:
        page.locator("h1").first.click()
    except Exception:
        page.mouse.click(10, 10)
    page.wait_for_timeout(1_000)  # let the cascade reach Claim Type

    # 3. Claim Type (waits for the select to become enabled)
    claim_type = str(row["claim_type"]).strip()
    if _is_cancellation_claim_type(claim_type):
        _select_claim_type_mode(page, cancellation=True)
    else:
        # Default to "Direct service" for everything else
        _select_claim_type_mode(page, cancellation=False)

    # 4. Cancellation Reason (only on cancellation rows)
    is_cancellation = (
        bool(row.get("is_cancellation"))
        or _is_cancellation_claim_type(claim_type)
        or claim_type == CLAIM_TYPE_CANCELLATION
    )
    if is_cancellation:
        _select_cancellation_reason(
            page,
            CANCELLATION_REASON,
            control_id=ID_CANCELLATION_REASON,
        )
    page.wait_for_timeout(300)  # let the controller re-render the form

    # 5. Amount (no label; use placeholder)
    _fill_amount_by_placeholder(page, amount)

    # 6. Provider name (defensive str() in case the CSV column is numeric)
    _fill_text_by_label(page, LABEL_PROVIDER_NAME, str(row["provider"]))

    # 7. ABN Yes
    _check_yes(page)

    # 8. Provider ABN (the CSV stores 11-digit ints — always str() before fill)
    _fill_text_by_label(page, LABEL_PROVIDER_ABN, str(row["abn"]))

    # 9. Description — {Service Type} - {Practitioner}
    practitioner = str(row.get("practitioner", "")).strip()
    if not practitioner:
        raise ValueError(
            f"Row {row.get('Invoice Number')!r} is missing 'practitioner'. "
            f"Preflight should always populate this from the CSV."
        )
    description = f"{row['Service Type']} - {practitioner}"
    _fill_text_by_label(page, LABEL_DESCRIPTION, description)  # _fill_text_by_label already str()s

    # Give the form a moment to render any computed fields
    page.wait_for_timeout(400)

    if screenshot_path is not None:
        sp = Path(screenshot_path)
        sp.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(sp), full_page=True)


def click_next(page: Page, *, times: int = 2, settle_ms: int = 800) -> None:
    """Click the 'Next' button N times (default 2) to navigate past
    Document Upload and land on the Declaration page.

    Per the recorded workflow: first click goes from form → upload page,
    second click goes from upload page → declaration page. We do not
    upload any PDFs.
    """
    for _ in range(times):
        page.get_by_role("button", name=re.compile(r"^Next$", re.IGNORECASE)).first.click()
        page.wait_for_timeout(settle_ms)


def check_declaration_and_submit(page: Page) -> None:
    """Tick the declaration checkbox, then click Submit.

    The declaration label starts with 'The support category listed' (per
    the recorded workflow); the full text is a long sentence. We match by
    the start, then check the box.
    """
    checked = False

    # 1) Preferred locator from recorded flow.
    try:
        page.get_by_label(re.compile(r"^The support category listed", re.IGNORECASE)).first.check(
            timeout=2_000
        )
        checked = True
    except Exception:
        pass

    # 2) Fallback for wording/layout variants on declaration page.
    if not checked:
        try:
            page.get_by_role(
                "checkbox",
                name=re.compile(r"support category|declare|declaration", re.IGNORECASE),
            ).first.check(timeout=2_000)
            checked = True
        except Exception:
            pass

    # 3) Last resort: first visible, enabled checkbox on page.
    if not checked:
        try:
            page.locator("input[type='checkbox']:visible:not([disabled])").first.check(timeout=2_000)
            checked = True
        except Exception:
            pass

    if not checked:
        raise PWTimeout(
            "Declaration checkbox not found/interactive on the confirmation page."
        )

    page.wait_for_timeout(300)
    page.get_by_role("button", name=re.compile(r"^Submit$", re.IGNORECASE)).first.click()
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(1_000)


def navigate_to_add_payment_request(page: Page) -> None:
    """Click the "Payment Request" landing link, then the
    "Add ... Payment Request" tile. Pure click flow, no URL navigation.

    Both labels are personalised; we use multiple fallback strategies to
    stay robust against DOM variation:
      1. Exact recorded label.
      2. Regex matching "Payment Request" suffix.
      3. Role link fallback.
      4. Any element with a matching aria-label / accessible name.

    If we land on a sub-page that already has the Add tile visible, the
    first strategy may match the tile directly and we skip the link click.

    The landing-link step is optional: if no candidate is found, we still
    try the Add tile directly, which is the only step that is required.
    """
    landing_re = re.compile(r"Payment Request", re.IGNORECASE | re.DOTALL)

    print(f"  [nav] start. url={page.url}")
    print(f"  [nav] add tile present? {_add_tile_locator(page).count() > 0}")

    # Fast path: if the Add-claim form is already loaded (e.g. because
    # return_to_add_payment_request just left us on /makeAClaim), skip all
    # navigation entirely. The form fields are already fresh and filled with
    # today's defaults — no click needed.
    try:
        if page.locator(f"[id='{ID_SUPPORT_START_DATE}']").first.is_visible():
            print(f"  [nav] form already loaded, skipping nav. url={page.url}")
            return
    except Exception:
        pass

    # Step 1: open the Payment Request sub-menu (label is personalised to the
    # participant's first name; see auth.config.PAYMENT_REQUEST_LINK_LABEL).
    # Per the recorded flow, this is always the entry point. We do not
    # skip it on a fresh session, even if a stale Add tile is technically
    # still in the DOM from a prior partial run.
    clicked = False
    for strat in _landing_strategies(page, landing_re):
        try:
            strat()
            page.wait_for_load_state("domcontentloaded")
            page.wait_for_timeout(800)
            print(f"  [nav] landing-link click succeeded. url={page.url}")
            clicked = True
            break
        except Exception as e:
            print(f"  [nav] landing strategy failed: {e!s}")
            continue
    if not clicked:
        # Diagnostic: dump the first few candidate elements matching the
        # regex so we can see what the live DOM actually exposes.
        try:
            candidates = page.get_by_label(
                re.compile(r"Payment Request", re.IGNORECASE)
            ).all_inner_texts()
        except Exception as e:
            candidates = [f"<error: {e!s}>"]
        print(f"  [nav] no landing link matched. candidates={candidates!r}")
        print(f"  [nav] continuing. url={page.url}")

    # Step 2: click the Add tile. This is the only step that is required.
    if not _click_add_payment_request_tile(page):
        raise PWTimeout(
            f"Could not find '{ADD_PAYMENT_REQUEST_LABEL}' tile. "
            f"Current url={page.url}. "
            "Cannot start a new claim."
        )
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(1_000)

    # Step 3: verify a fresh form is ready.
    if not _wait_for_fresh_form(page):
        raise PWTimeout(
            f"Clicked '{ADD_PAYMENT_REQUEST_LABEL}' but the fresh form "
            f"did not become ready. Current url={page.url}."
        )


def _landing_strategies(page: Page, landing_re: re.Pattern[str]):
    """Return click strategies for the participant's Payment Request sub-menu link.

    All strategies target *link* roles or aria-labels that would navigate
    away from the current page. We deliberately avoid `get_by_label` on its
    own because it matches form field labels as well as link text, which
    causes false clicks when we're already on the /makeAClaim form.
    """
    return [
        lambda: page.get_by_role("link", name=PAYMENT_REQUEST_LINK_LABEL).first.click(timeout=5_000),
        lambda: page.get_by_role("link", name=landing_re).first.click(timeout=5_000),
        lambda: page.get_by_role("link", name=re.compile(r"Payment Request", re.IGNORECASE)).first.click(timeout=5_000),
        lambda: page.locator(
            "a[aria-label*='Payment Request']"
        ).first.click(timeout=5_000),
    ]


def _add_tile_locator(page: Page):
    return page.get_by_label(
        re.compile(r"Add\b.{1,60}Payment Request", re.IGNORECASE | re.DOTALL)
    )


def return_to_add_payment_request(page: Page) -> None:
    """From the confirmation page, click 'View Payment Requests' first (per
    the recorded flow), then 'Return to My Payment Request', then
    f'{ADD_PAYMENT_REQUEST_LABEL} to start the next claim.'

    Pure click flow: no URL navigation. This is critical for batch mode so
    every submission walks the same DOM path.
    """
    # 1) Click "View Payment Requests" (matches the recorded post-submit
    #    flow). It may not be present if the portal re-renders without it,
    #    in which case we move on to step 2.
    _click_view_payment_requests(page)
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(800)

    # 2) Click "Return to My Payment Request". Must succeed — there is no
    #    alternative path.
    if not _click_return_button(page):
        raise PWTimeout(
            "Could not find 'Return to My Payment Request' button on the "
            "payment-requests page. Cannot proceed to a new claim."
        )
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(1_000)

    # 3) Click "Add ... Payment Request" (with multiple fallbacks). Must
    #    succeed — no URL alternative.
    if not _click_add_payment_request_tile(page):
        raise PWTimeout(
            f"Could not find '{ADD_PAYMENT_REQUEST_LABEL}' tile on the "
            "sub-menu page. Cannot proceed to a new claim."
        )
    page.wait_for_load_state("domcontentloaded")
    page.wait_for_timeout(1_000)

    # 4) Verify a fresh form is actually present, by content signals.
    if not _wait_for_fresh_form(page):
        raise PWTimeout(
            f"Clicked '{ADD_PAYMENT_REQUEST_LABEL}' but a fresh claim "
            "form did not become ready. Check screenshots/phase5 for the "
            "current state."
        )


def _wait_for_fresh_form(page: Page, *, timeout_ms: int = 10_000) -> bool:
    """Wait until we are on a fresh 'Add {participant}'s Payment Request' form.

    Uses both an ID check and a label check so it survives minor markup
    changes without making the wait fragile.
    """
    deadline = timeout_ms
    poll_ms = 200
    elapsed = 0
    while elapsed < deadline:
        try:
            # 1) Hard ID signal (cheapest).
            if page.locator(f"[id='{ID_SUPPORT_START_DATE}']").first.is_visible():
                return True
        except Exception:
            pass
        try:
            # 2) Label-based signal: Support Start Date appears on the new
            #    form and is wrapped in many lines on the live DOM.
            if page.get_by_label(
                re.compile(r"Support Start Date", re.IGNORECASE)
            ).first.is_visible():
                return True
        except Exception:
            pass
        page.wait_for_timeout(poll_ms)
        elapsed += poll_ms
    return False


def _click_view_payment_requests(page: Page) -> bool:
    """Click the 'View Payment Requests' button shown right after submit.

    Returns True if the click succeeded, False if the button is not present
    (in which case the caller should continue to the next step). Never
    raises.
    """
    strategies = [
        lambda: page.get_by_role(
            "button", name="View Payment Requests"
        ).first.click(timeout=3_000),
        lambda: page.get_by_role(
            "link", name="View Payment Requests"
        ).first.click(timeout=3_000),
        lambda: page.get_by_role(
            "button",
            name=re.compile(r"View .* Payment Requests?", re.IGNORECASE),
        ).first.click(timeout=3_000),
        lambda: page.get_by_role(
            "link",
            name=re.compile(r"View .* Payment Requests?", re.IGNORECASE),
        ).first.click(timeout=3_000),
    ]
    for strat in strategies:
        try:
            strat()
            return True
        except Exception:
            continue
    return False


def _click_return_button(page: Page) -> bool:
    """Click the 'Return to ... Payment Request' button. Returns True on
    success, False if no candidate button was found. Never raises — caller
    decides whether to fall back to direct navigation."""
    strategies = [
        lambda: page.get_by_role(
            "button", name="Return to My Payment Request"
        ).first.click(timeout=3_000),
        lambda: page.get_by_role(
            "button",
            name=re.compile(r"Return to .* Payment Request", re.IGNORECASE),
        ).first.click(timeout=3_000),
        lambda: page.get_by_role(
            "link",
            name=re.compile(r"Return to .* Payment Request", re.IGNORECASE),
        ).first.click(timeout=3_000),
        lambda: page.get_by_role(
            "button", name=re.compile(r"^Return\b", re.IGNORECASE)
        ).first.click(timeout=3_000),
    ]
    for strat in strategies:
        try:
            strat()
            return True
        except Exception:
            continue
    return False


def _click_add_payment_request_tile(page: Page) -> bool:
    """Click the 'Add ... Payment Request' tile. Returns True on success,
    False if no candidate tile was found. Never raises — caller decides
    whether to fall back to direct navigation."""
    add_tile = re.compile(r"Add\b.{1,60}Payment Request", re.IGNORECASE | re.DOTALL)
    strategies = [
        lambda: page.get_by_label(ADD_PAYMENT_REQUEST_LABEL).first.click(timeout=3_000),
        lambda: page.get_by_label(add_tile).first.click(timeout=3_000),
        lambda: page.get_by_role("link", name=add_tile).first.click(timeout=3_000),
        lambda: page.get_by_role("button", name=add_tile).first.click(timeout=3_000),
        lambda: page.locator(
            "[aria-label*='Add'][aria-label*='Payment Request']"
        ).first.click(timeout=3_000),
    ]
    for strat in strategies:
        try:
            strat()
            return True
        except Exception:
            continue
    return False


__all__ = [
    "PROVIDERS",
    "SUPPORT_CATEGORY_VALUE",
    "CLAIM_TYPE_DIRECT_SERVICE",
    "CLAIM_TYPE_CANCELLATION",
    "CANCELLATION_REASON",
    "fill_form",
    "click_next",
    "check_declaration_and_submit",
    "navigate_to_add_payment_request",
    "return_to_add_payment_request",
]
