# Portal Actual — myplace participant portal (verified 2026-06-10)

> **Source of truth** for the live myplace portal URL and flow. Updated whenever Phase 2.1 / 3.1 produces new evidence.

## URL

- **Correct apex:** `https://myplace.ndis.gov.au/`
- **Wrong (does not resolve):** `https://www.myplace.ndis.gov.au/` — DNS returns NXDOMAIN even via Google DNS (`8.8.8.8`). The `www.` prefix was inherited from the original plan and is stale. **Do not use it.**
- Apex responds with HTTP 302 to `https://myplace.ndis.gov.au/ndisstorefront/index.html`, which serves the actual login/landing page.

## DNS verification (2026-06-10)

```
$ nslookup -timeout=3 myplace.ndis.gov.au 8.8.8.8
Server:         8.8.8.8
Address:        8.8.8.8#53

Name:   myplace.ndis.gov.au
Address: 203.13.0.211

$ nslookup -timeout=3 www.myplace.ndis.gov.au 8.8.8.8
** server can't find www.myplace.ndis.gov.au: NXDOMAIN
```

## Public pages captured (Phase 2.1)

| Page | URL | Screenshot |
|------|-----|------------|
| NDIS — How to make a claim | `https://www.ndis.gov.au/participants/working-with-your-providers/making-claim` | `screenshots/portal_inspection/01_ndis_help_how_to_make_a_claim.png` |
| myGov — Sign In | `https://www.my.gov.au/SignIn` | `screenshots/portal_inspection/02_mygov_login.png` |

## Login flow (to be verified by Phase 3.1)

Per `auth/login.py::wait_for_myplace(page)`:

1. Open `https://myplace.ndis.gov.au/`
2. If URL contains `myplace.ndis.gov.au` AND page body contains "My Payment Request" → already authed, return.
3. Otherwise, the page redirects to myGov. The user clicks the Bitwarden extension, selects the passkey, confirms Touch ID. The script blocks on `input()` until the user presses Enter.
4. After Enter, the script re-checks the URL and page text. If still on myGov, the script prints a warning and waits again.
5. Once on myplace home, the script returns.

## Open items

- **Phase 3.1** will confirm the exact post-login URL and the "Add my payment request" button selector. Update this doc when those screenshots are reviewed.
- **Phase 3.2** will dump the live form-field selectors into `docs/form_fields.md`. Cross-check them against `docs/portal_spec.md`.
