# NDIS Bulk Claim Automation

Browser-automation tool that submits NDIS reimbursement claims to the myplace participant portal. Participant identity (NDIS number, name, representative) is loaded from environment variables — see `.env.example`.

> **Status:** Implementation in progress. See `plan.md` for the full plan, gates, and decisions.

## Architecture

- **Python 3.13** in `.venv/` at the project root
- **Playwright 1.49.1** driving **Chromium (headed)** so the user can watch
- **pandas** for CSV manipulation
- **Manual authentication** — script pauses for the user to complete Bitwarden passkey + Touch ID, then presses Enter in the terminal (see `auth/login.py`)
- **Idempotent state** — `state/submissions.json` records every successful submission, so re-runs never double-submit

## Layout

```
ndis-claim-automation/
├── auth/           Login helper, form-fill module, config loader
├── docs/           Portal spec, provider mapping, form-field selectors
├── examples/       sample_invoices.csv — synthetic data for format reference
├── output/         claims_to_submit.csv (gitignored), reconciliation report
├── scripts/        preflight, smoke, inspect, test_login, discover, dry_run,
│                   submit_one, verify, submit_batch, bulk_run, reconcile
├── screenshots/    Audit trail (gitignored)
├── state/          submissions.json — idempotency ledger (gitignored)
├── logs/           Structured logs (gitignored)
└── requirements.txt
```

## Quick start

```bash
cd /path/to/ndis-claim-automation
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium

# 1. Configure participant identity
cp .env.example .env
# Edit .env with your NDIS number, participant name, and representative name

# 2. Prepare your invoice CSV (see examples/sample_invoices.csv for format)
# Place it at invoices.csv in the project root (gitignored).

# 3. Run preflight to produce claims_to_submit.csv
python scripts/preflight.py

# 4. Verify Chromium launches
python scripts/smoke_browser.py

# 5. Test the manual-login + nav flow
python scripts/test_login.py

# 6. Dry-run a single row (no submit)
python scripts/dry_run_fill.py --row <INVOICE_NUMBER>

# 7. Submit (interactive)
python scripts/submit_one.py --row <INVOICE_NUMBER> --submit
python scripts/submit_batch.py --rows <INV1>,<INV2>,<INV3>
python scripts/bulk_run.py
```

## Safety

- **Daily cap 50** claims per bulk run
- **Stop on first error** — never retry blindly
- **Pause every 10** submissions for user confirmation
- **24-hour waits** between single-submit and batch, between batch and bulk
- **Idempotent** — re-running the bulk runner skips already-submitted rows
- **Manual auth** — no automated passkey bypass

## Privacy

- All CSVs (`*.csv`) are gitignored. Only `examples/sample_invoices.csv` (synthetic) is committed.
- Participant identity lives in `.env` (gitignored). `.env.example` shows the schema.
- `state/`, `screenshots/`, `logs/`, and `auth/.cache/` are gitignored runtime data.
- `output/recorded_actions.py` (Playwright codegen dump) is gitignored — it may contain hardcoded credentials from the recording session.
