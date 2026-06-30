# NDIS Bulk Claim Automation — Implementation Plan

> **Goal:** Submit NDIS reimbursement claims to the myplace participant portal via browser automation, with **zero rejected submissions**.
>
> **Architecture:** Python 3 + Playwright (sync API) driving Chromium in headed mode, reading the invoice CSV, mapping rows to portal form fields, and submitting one claim at a time with strict verification gates between every phase. State persisted to JSON after every successful submission so the run is resumable and idempotent.
>
> **Tech Stack:**
> - Python 3.13 in `.venv/` at the project root
> - Playwright 1.49.1 with Chromium (headed)
> - pandas 2.2.3 for CSV manipulation
> - structlog 24.4.0 for structured logging

---

## Configuration

All participant identity and provider details are loaded from `.env` (gitignored). See `.env.example` for the schema:

- `NDIS_PARTICIPANT_NUMBER`, `NDIS_PARTICIPANT_NAME`, `NDIS_REPRESENTATIVE`
- `PROVIDER_<ID>_CSV_NAME`, `PROVIDER_<ID>_PORTAL_NAME`, `PROVIDER_<ID>_ABN`, `PROVIDER_<ID>_SERVICE_TYPES`

---

## Form field definitions

The complete field list is documented in `claim-fields.md`. The summary:

| Field | Type | Default for our claims |
|---|---|---|
| Claim Type | dropdown | **Direct service** (face-to-face) / **Cancellation Charges** (cancellation rows) / **Non Face-to-Face Services** (non-face-to-face rows) |
| Cancellation Reason | dropdown (conditional) | **No show due to health reason** (for all cancellation rows) |
| Support Category | dropdown | **CB Daily Activity(58952066)** (always) |
| Provider, Business or Person | text | From `auth.config.PROVIDERS` |
| Can you provide the provider ABN? | boolean | **Yes** (always) |
| Provider ABN | text | From `auth.config.PROVIDERS` |
| Description of support or service provided | text | `{Service Type} - {Practitioner}` |
| Date of Support | date | From `Service Date` column (dd/mm/yyyy AU format) |
| Amount | decimal | From `Amount (AUD)` column |
| Upload Receipt/Invoice | file | PDF at `Source File` path |

---

## Per-row rules

| Row class | Action |
|---|---|
| Paid normal claim (OT/Speech/Physio) | Include. Claim Type = "Direct service" |
| Cancellation fees (paid) | Include. Claim Type = "Cancellation Charges", Reason = "No show due to health reason" |
| Unpaid cancellations | Include. Same cancellation flag |
| Unpaid sessions (non-cancellation) | Include. Claim Type = "Direct service" |
| Same-day pair (two invoices on same date, same provider) | **Combine** into ONE submission, ONE line, sum of amounts, description = "{Service Type} - {Provider}" |
| Pre-2-year-old (any date > 2 years before today) | Exclude (NDIS 2-year rule) |

---

## Phase 0.3 — Pre-flight CSV filter

**Objective:** Transform the raw invoice CSV into `output/claims_to_submit.csv` ready for submission.

**Files:** `scripts/preflight.py`, `output/claims_to_submit.csv`

**Step 1:** Write a script that:
- Reads `invoices.csv` (gitignored, in project root)
- Drops any row where the date is > 2 years old (NDIS 2-year limit)
- For same-day pairs (two invoices on same date, same provider): **merge into one synthetic row** with the combined amount. Mark with `merged_pair=True` and `original_row_ids` listing the two source invoice numbers.
- For each kept row, add flag columns:
  - `is_cancellation`: True for cancellation rows. False otherwise.
  - `provider`: portal provider name from `auth.config.PROVIDERS`
  - `abn`: matching ABN from `auth.config.PROVIDERS`
  - `claim_type`: "Direct service" / "Cancellation Charges" / "Non Face-to-Face Services" by row class
- Outputs `claims_to_submit.csv` with columns: `Source File, Invoice Number, Service Date, Amount (AUD), Service Type, is_cancellation, merged_pair, claim_type, provider, abn, practitioner, original_row_ids`
- Reports a summary: "Found N claims. Y cancellations, Z merged pairs, 0 drops, total $X.XX"

**Step 2:** Run it. Manually verify the output count. Show the user the summary.

**Verification:** `claims_to_submit.csv` exists, has expected row count, every row has all columns. Summary report signed off by user.

**Gate:** ✓ Preflight output reviewed and approved by user.

---

## Phase 2.2 — Manual login flow

**Objective:** Provide a shared module that waits for the user to complete manual authentication.

**Decision:** Authentication is manual. The user logs in via Bitwarden passkey + Touch ID in the browser window that the automation controls. The script pauses and waits for the user to press Enter.

**Files:** `auth/login.py` (shared module) exposing `wait_for_myplace(page)`.

**Flow:**
1. Launch headed Chromium (Playwright bundled, separate user-data-dir)
2. Navigate to `https://myplace.ndis.gov.au/`
3. Detect if already on myplace home (URL contains `myplace.ndis.gov.au`)
4. If not on myplace (i.e., still on myGov login), print prompt and call `input()` to wait for Enter
5. After Enter, re-check the URL — if still on myGov, print warning and wait again
6. Once on myplace, return

**No session persistence.** Every run starts with a fresh manual login.

**Why this is safer:**
- Zero automation touches the credential step
- No need to debug passkey/CDP/Bitwarden interactions
- User has full visibility
- myGov's anti-automation detection is irrelevant

**Gate:** ✓ Manual login flow works (proven by Phase 3.1 test).

---

## Phase 3.1 — Manual login + navigation test

**Objective:** Confirm we can land on the myplace home page and navigate to the payment request sub-menu.

**Files:** `scripts/test_login.py`

**Step 1:** Write a script that:
- Launches headed Chromium
- Calls `auth.login.wait_for_myplace(page)`
- Verifies the page shows the payment request menu
- Clicks it
- Verifies the "Add payment request" tile is visible
- Takes a screenshot at each step in `screenshots/phase3/`
- **Exits without clicking "Add payment request"**

**Verification:** Screenshots in `screenshots/phase3/` show:
1. myGov login (or already-on-myplace)
2. myplace home page (after manual login + Enter)
3. Payment request menu page
4. "Add payment request" tile visible

**Gate:** ✓ Manual login flow + navigation works end-to-end.

---

## Phase 3.2 — Form field discovery

**Objective:** Map the actual portal DOM to selectors.

**Files:** `scripts/discover_form.py`, `docs/form_fields.md`

**Step 1:** Write a script that:
- Loads session, navigates to "Add payment request"
- **Does NOT fill anything in**
- Inspects the DOM and prints every visible form field with its `id`, `name`, `type`, required status, default value, validation rules
- Takes a screenshot of the empty form
- Exits

**Step 2:** Compare findings with `docs/portal_spec.md`. Update `docs/form_fields.md` with the actual DOM selectors.

**Verification:** `docs/form_fields.md` has selectors for every required field. User has signed off.

**Gate:** ✓ Complete selector map. Do NOT proceed to Phase 4 if any field is ambiguous.

---

## Phase 4.1 — Dry-run form fill

**Objective:** Fill the form for test rows, screenshot, exit. No submit.

**Files:** `scripts/dry_run_fill.py`, `auth/fill_form.py`

**Step 1:** Identify test rows from `claims_to_submit.csv`:
- **Paid row (least-risk)**: oldest date, lowest amount
- **Cancellation row**: any cancellation row
- **Non-face-to-face row**: any non-face-to-face row (or a merged pair row)

**Step 2:** Write `auth/fill_form.py` that:
- Accepts a row dict and a Playwright `Page`
- Looks up provider + ABN from `auth.config.PROVIDERS`
- For each field in `claim-fields.md`:
  - Selects the right Claim Type option
  - If Claim Type = Cancellation Charges: selects Cancellation Reason
  - Selects Support Category
  - Toggles "Can you provide ABN?" to Yes
  - Fills Provider name, ABN, Description
  - Fills Date of Support in dd/mm/yyyy AU format
  - Fills Amount as decimal
  - Uploads PDF from `Source File` path
- Exposes `fill_form(page, row)` returning True on success, raising on any field-not-found
- **HARD HALT** if `Service Type` doesn't map to a known provider

**Step 3:** Write `scripts/dry_run_fill.py` that accepts `--row <invoice_number>` and:
- Loads session, navigates to "Add payment request"
- Reads the test row from CSV
- Calls `fill_form.fill_form(page, row)`
- Takes a screenshot to `screenshots/dry_run/{invoice_number}.png`
- **DOES NOT click Submit**

**Step 4:** Run three times: paid row, cancellation row, non-face-to-face row.

**Verification:** Three screenshots show all fields filled correctly. User reviews all three.

**Gate:** ✓ User has approved all three filled-form screenshots.

---

## Phase 5.1 — Single real submission

**Objective:** Submit ONE real claim, verify it appears in the portal.

**Files:** `scripts/submit_one.py`, `state/submissions.json`

**Step 1:** Modify the dry-run script: add a `--submit` flag. With the flag, click Submit. Without, just fill and exit.

**Step 2:** Add state persistence: after successful submission, capture the payment request ID and write to `state/submissions.json` keyed by invoice number.

**Step 3:** Run on the test row with `--submit`.

**Step 4:** Run verification (`scripts/verify_submission.py`) that:
- Loads session
- Navigates to "View Payment Requests"
- Confirms the test row appears with matching amount, date, description
- Reports PASS/FAIL with screenshot

**Verification:** `state/submissions.json` has one entry. Verification reports PASS.

**Gate:** ✓ Single submission verified end-to-end. If FAIL:
- DO NOT retry automatically
- Take a screenshot of the failure state
- Stop the script
- User investigates

**Rollback:** User can log in manually and cancel the pending payment request (NDIA allows same-day cancellation before payment is processed).

---

## Phase 5.2 — 24-hour waiting period

**Objective:** Let any asynchronous issues (anti-fraud checks, rate limiters) surface.

**Step 1:** Wait at least 24 hours after Phase 5.1.

**Step 2:** User logs into myplace manually and confirms:
- The test claim still shows correctly
- No warning banner or hold placed on the account
- No follow-up email asking for clarification

**Gate:** ✓ User confirms clean state 24 hours later.

---

## Phase 6.1 — Small-batch test

**Objective:** Submit 3 more claims with delays, verify all of them.

**Files:** `scripts/submit_batch.py`

**Step 1:** Pick the next 3 rows in `claims_to_submit.csv` (skipping the Phase 5 row). **At least one must be a cancellation row**.

**Step 2:** Write a batch script that:
- For each row:
  - Loads session
  - Navigates to "Add payment request"
  - Calls `fill_form.fill_form(page, row)`
  - Clicks Submit
  - Waits 60 seconds
  - Calls `verify_submission.verify(page, row, expected_payment_id)`
  - Updates `state/submissions.json`
- Stops on any error

**Verification:** `state/submissions.json` has 4 entries. All verified.

**Gate:** ✓ 4 claims successfully submitted and verified.

---

## Phase 6.2 — 24-hour wait + manual portal check

**Step 1:** Wait at least 24 hours.

**Step 2:** User logs in manually, confirms all 4 claims show correctly, no holds, no warnings.

**Gate:** ✓ User confirms clean state.

---

## Phase 7.1 — Bulk run

**Objective:** Submit the remaining claims in safe batches.

**Files:** `scripts/bulk_run.py`

**Step 1:** Write a script that:
- Reads `state/submissions.json` to find what's already submitted
- For each remaining row in `claims_to_submit.csv`:
  - Pre-check: is this row's invoice in the already-submitted set? Skip if so (idempotency).
  - Special case: merged pair rows have `original_row_ids` with two invoice numbers — both must be marked done in state.
  - Calls `fill_form.fill_form(page, row)`
  - Clicks Submit
  - Waits a configurable delay (default 45 seconds)
  - Verifies the submission
  - Updates `state/submissions.json`
  - Saves screenshot to `screenshots/bulk_run/{invoice_number}.png`
- Pause every 10 submissions and ask the user "Continue? (yes/no/quit)"
- Hard stop on any error
- Daily cap: max 50 submissions per run
- Optional `--dry-run` flag

**Step 2:** Test with `--dry-run` first on 5 rows. Verify timing.

**Step 3:** Run real for the remaining rows.

**Verification:** `state/submissions.json` has all expected entries. Verification reports PASS for each.

**Gate:** ✓ All claims submitted and verified.

---

## Phase 7.2 — 24-hour wait + manual portal check

**Step 1:** Wait at least 24 hours after the final batch.

**Step 2:** User logs in manually, does a complete review of all submissions.

**Gate:** ✓ User confirms all clean.

---

## Phase 8.1 — Reconciliation

**Objective:** Cross-check portal against CSV.

**Files:** `scripts/reconcile.py`, `output/reconciliation_report.csv`

**Step 1:** Write a script that:
- Loads `claims_to_submit.csv` (input)
- Loads `state/submissions.json` (our records)
- Loads "View Payment Requests" page from the portal (live verification)
- Cross-references all three
- Outputs a CSV with: Invoice Number, Expected Amount, Submitted Amount, Portal Status, Match/Mismatch
- Flags any discrepancies

**Verification:** Report shows all rows match.

---

## Phase 8.2 — Final claim summary

**Files:** `output/final_claim_summary.md`

**Step 1:** Generate a markdown summary of all submitted claims, total amount, dates, with portal payment request IDs for evidence.

**Verification:** Summary file exists and is complete.

---

## Safety Mechanisms Summary

| Mechanism | Where it lives | Why |
|---|---|---|
| `--dry-run` mode | All submit scripts | Fills form but never clicks Submit |
| State file (`state/submissions.json`) | Updated after every successful submit | Idempotency — never re-submit |
| Per-claim verification | Phase 5.1, 6.1, 7.1 | Confirms the claim actually landed in the portal |
| Pre-flight filter | `scripts/preflight.py` | Removes rows >2yrs, missing PDFs; adds cancellation flags; merges same-day pairs |
| Daily cap (50) | `scripts/bulk_run.py` | Limits exposure if something goes wrong |
| User-confirm every 10 claims | `scripts/bulk_run.py` | Human-in-the-loop |
| 24-hour waits between gates | Phase 5.2, 6.2, 7.2 | Catches async issues |
| Stop on first error | All submit scripts | Never continue blindly |
| Screenshots per step | `screenshots/` | Audit trail |
| No session persistence | n/a | Every run starts with fresh manual login |
| No automated passkey bypass | `auth/login.py` | We pause, the user confirms Touch ID |
| Provider-name from config; halt on unknown | `auth/fill_form.py` | Never guess the provider |

---

## What to do if something goes wrong

| Symptom | Action |
|---|---|
| Login fails (passkey not detected) | `auth/login.py` will time out. Confirm Bitwarden extension is loaded. Re-run. |
| Form field selector changes | Update `docs/form_fields.md`, re-run Phase 4 dry-run |
| Submission errors | Stop the script. User reviews screenshot. Decide retry vs manual |
| myGov anti-bot blocks manual login | Solve the CAPTCHA manually. Script is just waiting for Enter. |
| Portal times out | Wait 5 minutes. Reduce delay. Try one claim. If still failing, stop |
| Account locked | STOP all automation. User contacts NDIS support. |
| Provider name doesn't match config | HARD HALT in `fill_form.py`. Investigate the CSV row. |

---

## Phase readiness

| Phase | Status | Notes |
|---|---|---|
| 0.1 portal docs | ✅ ready | No blockers |
| 0.2 provider mapping | ✅ ready | Mapping is fixed; Phase 0.2 just verifies CSV service types match |
| 1.1 venv + deps | ✅ ready | Can run in parallel with Phase 0 |
| 1.2 smoke test | ✅ ready | Depends on 1.1 |
| 2.1 inspect public pages | ✅ ready | No blockers |
| 0.3 preflight | ⏸ pending | Depends on CSV path |
| 2.2 manual login | ⏸ pending | User does passkey auth interactively |
| 3.1 test login | ⏸ pending | Depends on 2.2 |
| 3.2 form discovery | ⏸ pending | Depends on 3.1 |
| 4.1 dry-run | ⏸ pending | Depends on 3.2 |
| 5.1 single submit | ⏸ pending | Depends on 4.1 + user sign-off |
| 5.2 24h wait | ⏸ pending | Depends on 5.1 |
| 6.1 batch of 3 | ⏸ pending | Depends on 5.2 |
| 6.2 24h wait | ⏸ pending | Depends on 6.1 |
| 7.1 bulk run | ⏸ pending | Depends on 6.2 |
| 7.2 24h wait | ⏸ pending | Depends on 7.1 |
| 8.1 reconcile | ⏸ pending | Depends on 7.2 |
| 8.2 final summary | ⏸ pending | Depends on 8.1 |
