# Portal Spec — "Add my payment request" (myplace participant portal)

> **Source:** `claim-fields.md` (workspace) — user-confirmed field list, 2026-06-10.
> **Description format:** `{Service Type} - {Practitioner}` (per `claim-fields.md`; the resolved plan decision #13 initially chose Provider, but the user has reverted to Practitioner on 2026-06-10 to match the original spec).
> **Objective:** Document every field the participant portal's "Add my payment request" form exposes, in the order they appear, with the expected type, constraints, and the value our automation will set.

## URL flow (verified 2026-06-10)

> **Note:** The plan's URL `https://www.myplace.ndis.gov.au/` (with `www.`) does
> **not** resolve. The correct URL is the apex `https://myplace.ndis.gov.au/`,
> which redirects to `https://myplace.ndis.gov.au/ndisstorefront/index.html`.
> All scripts use the apex. (Discovered during Phase 3.1; fixed before this
> run.)

```
https://myplace.ndis.gov.au/                          ← landing (apex; www. does not resolve)
  → 302 → https://myplace.ndis.gov.au/ndisstorefront/index.html
  → click "My Payment Request"                        ← left nav (after myGov login)
  → click "Add my payment request"                    ← CTA button
  → Form page 1 (claim details)                       ← THIS DOCUMENT
  → Form page 2 (Document Upload — OPTIONAL)
  → Form page 3 (Preview + Declaration checkbox)
  → Submit
  → Confirmation page (with payment-request ID)
```

## Form fields (Page 1 — claim details)

| # | Field | Type | Required | Allowed values / format | Our value |
|---|-------|------|----------|-------------------------|-----------|
| 1 | **Claim Type** | dropdown | ✅ | `Direct service`, `Cancellation Charges`, `Irregular SIL Supports`, `Non Face-to-Face Services`, `NDIA Required Report`, `Telehealth`, `Provider Travel` | `Direct service` (default) or `Cancellation Charges` (for cancellation rows) |
| 2 | **Cancellation Reason** | dropdown (conditional — only when Claim Type = "Cancellation Charges") | ✅ (when visible) | `Please Select Reason`, `No show due to family issues`, `No show due to health reason`, `Other`, `No show due to unavailability of transport` | `No show due to health reason` (always, for cancellations) |
| 3 | **Support Category** | dropdown | ✅ | `Please Select Category`, `CB Daily Activity(58952066)`, `Consumables(58952066)`, `Daily Activities(58952066)`, `Social Community and Civic Participation(58952066)`, `Transport(58952066)` | `CB Daily Activity(58952066)` (always) |
| 4 | **Provider, Business or Person** | text | ✅ | Free text | Provider name from `auth.config.PROVIDERS` |
| 5 | **Can you provide the provider, business or person ABN?** | boolean (radio / toggle) | ✅ | `Yes` / `No` | `Yes` (always) |
| 6 | **Provider, Business or Person ABN** | text (numeric) | ✅ (when 5 = Yes) | 11-digit ABN, validates checksum | ABN from `auth.config.PROVIDERS` |
| 7 | **Description of support or service provided** | text | ✅ | Free text, max ~200 chars | `{Service Type} - {Practitioner}` |
| 8 | **Date of Support** | date | ✅ | AU `dd/mm/yyyy` | From `Service Date` column (ISO → AU) |
| 9 | **Amount** | decimal | ✅ | `0.00` – varies, 2 dp | From `Amount (AUD)` column |
| 10 | **Upload Receipt/Invoice** | file | ❌ optional | PDF / image | **SKIPPED** per user decision (form is optional; no PDF needed) |

## Form fields (Page 2 — Document Upload)

Per `claim-fields.md` and user decision 2026-06-10: **skipped entirely** by automation. The Document Upload page appears after clicking "Next" on Page 1; we click "Next" again to advance without uploading.

## Form fields (Page 3 — Preview + Declaration)

| # | Field | Type | Required | Action |
|---|-------|------|----------|--------|
| 11 | **Declaration checkbox** | checkbox | ✅ | Tick to enable Submit |
| 12 | **Submit** | button | n/a | Click to commit the payment request |

## Page 4 — Confirmation

The confirmation page shows the **payment request ID** (sometimes called "Request ID" or "Payment Request Number"). We capture this and persist it in `state/submissions.json`.

## Notes / open questions

- The exact wording of the declaration text is not yet captured. The implementer should read it from the live DOM in Phase 3.2 and store the full string in `docs/form_fields.md`.
- The ABN field may have client-side checksum validation. The implementer should verify the validation in Phase 3.2 and adjust `fill_form.py` if the portal rejects our hard-coded values.
- The date picker may be a native input or a custom calendar widget. The implementer should record which in `docs/form_fields.md` and choose the right Playwright fill strategy.
