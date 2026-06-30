# Form field selectors — "Add ... Payment Request"

> **Live DOM captured 2026-06-10** via `scripts/discover_form.py` and refined against `output/recorded_actions.py` (Playwright codegen output of a real submitted claim).

The portal's "Add {participant}'s Payment Request" page is an AngularJS form. The labels are accessible (`<label for="…">`) and `page.get_by_label(...)` works for **every** field that has a label, so the rewrite of `auth/fill_form.py` uses `get_by_label` rather than CSS `#id` selectors. The one exception is the **Amount** field, which has no visible label — its only handle is `placeholder="eg."`.

The `value` column below is the `select_option()` value, not the visible text. For the **Support Category** dropdown the value is a literal string with a `?` character (`"CB_DAILY_ACTIVITY?58952066"`); this is the actual `value` attribute in the static HTML.

> **Personalised labels:** the portal substitutes the participant's first name into link/button text. The automation reads these labels from `auth/config.py` (`PAYMENT_REQUEST_LINK_LABEL`, `ADD_PAYMENT_REQUEST_LABEL`). The NDIS number for the `Acting as` dropdown comes from `auth.config.NDIS_PARTICIPANT_NUMBER`.

## Fields (in form order, top-to-bottom)

| # | Type | Label (or placeholder) | `name` / `id` | `value` for `select_option` | Required | Notes |
|---|---|---|---|---|---|---|
| 1 | select-one | `Acting as` | `userUID` / `selectCustomerOptions` | `NDIS_PARTICIPANT_NUMBER` from `auth.config` | No (but always set it defensively) | The page is personalised: re-selecting the same value nukes the form's DOM. **Do not touch this field** during `fill_form()` — the default is already correct. |
| 2 | text | `Support Start Date: *` | `claims[0].supportStartDate` / `claim.supportStartDate-0` | — | ✅ | Pre-filled with today (`dd/mm/yyyy`); set via `row['Service Date']` |
| 3 | text | `Support End Date: *` | `claims[0].supportEndDate` / `claim.supportEndDate-0` | — | ✅ | Same as Start; client-side validation rejects `yyyy-mm-dd` |
| 4 | select-one | `Claim Type:` | `claims[0].claimTypeCode` / `claim-claimType-0` | `"Direct service"` (always in the recording; cancellation row was not recorded — see warning below) | ✅ | The dropdown is `disabled=""` until the dates are filled; the form auto-populates the dates with today. **Polled before use.** |
| 5 | select-one | `Cancellation Reason:` | `claims[0].claimReasonCode` / `claim-claimReason-0` | `"NO_SHOW_HEALTH"` or whatever the value is for "No show due to health reason" (label-only option list is empty in the static HTML; values load when Claim Type changes) | conditional | Only populated once Claim Type is set to a cancellation type. **Do not use on non-cancellation rows.** |
| 6 | select-one | `Support Category:` | `claims[0].supportCategory` / `claim-supportCategory-0` | **`"CB_DAILY_ACTIVITY?58952066"`** (literal question mark) | ✅ | For ALL rows. |
| 7 | text | *(no label — `placeholder="eg."`)* | `claims[0].supportClaimTotal` / `claim.supportClaimTotal-0` | — | ✅ | No visible label — use `get_by_placeholder("eg.")` |
| 8 | text | `Provider, Business or Person:` | `claims[0].serviceProviderName` / `claim.serviceProvider-0` | — | No | Provider name from `auth.config.PROVIDERS` |
| 9 | radio | `Yes` (in "Can you provide the provider ABN?" group) | `claims[0].canProvideABN` / `claim.canProvideABN.yes-0` | `.check()` | ✅ | Always Yes. The `<label for>` on the parent is the question; `get_by_label("Yes")` is unambiguous here. |
| 10 | text | `Provider, Business or Person ABN:` | `claims[0].serviceProviderABN` / `claim.serviceProviderABN-0` | — | ✅ | ABN from `auth.config.PROVIDERS` |
| 11 | text | `Description of support or service provided:` | `claims[0].paymentRequestDescr` / `claim.description-0` | — | ✅ | Format: `{Service Type} - {Practitioner}` |

## Post-Claim Type flow (Document Upload + Declaration)

| # | Type | Label | Notes |
|---|---|---|---|
| 12 | (page navigation) | `Next` (button) | Clicked **TWICE** in the recording: once to go from claim form → upload page, then again to skip upload and go to declaration. We do not upload PDFs. |
| 13 | checkbox | `The support category listed` (start of full declaration text) | The full label is a long sentence, but `get_by_label` matches the start. `.check()`. |
| 14 | button | `Submit` (button) | Submits the claim. |

## Confirmation page (after Submit)

| # | Type | Label | Notes |
|---|---|---|---|
| 15 | button | `View Payment Requests` (button) | Links to the list of all submitted requests. |
| 16 | button | `Return to My Payment Request` (button) | Returns to the sub-menu (Add / View tiles) so the next claim can be started. |

**No payment-request ID is displayed on the confirmation page** (per the 2026-06-10 recording). The portal does not surface an ID we can extract. The idempotency key is the `Invoice Number` itself, captured in `state/submissions.json`.

## Navigation flow (recorded)

1. `https://www.ndis.gov.au/` → `Portal sign in` link
2. → `Participant portal (External)` link
3. → `Sign in with Digital ID` link
4. → `Select myID` button
5. → enter `myID email` + `Get code` (Bitwarden passkey + Touch ID happens off-screen)
6. → `https://myndisportal.ndis.gov.au/s/` → click the participant name link
7. → `Acting as` dropdown: `select_option(NDIS_PARTICIPANT_NUMBER)`
8. → `https://myplace.ndis.gov.au/ndisstorefront/my-account`
9. → click `PAYMENT_REQUEST_LINK_LABEL` link (e.g. `"<First>'s Payment Request"`)
10. → click `ADD_PAYMENT_REQUEST_LABEL` tile (e.g. `"Add <First>'s Payment Request"`)
11. → fill the form (table above) → `Next` → `Next` → tick declaration → `Submit`
12. → click `View Payment Requests` (verification) or `Return to My Payment Request` (next claim)

The `auth/login.wait_for_myplace(page)` helper handles steps 1-8. Steps 9-12 are implemented per-script (different scripts may stop at different points).
