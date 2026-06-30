# Sample Data

This directory contains synthetic sample data for testing the NDIS bulk claim automation scripts.

## `sample_invoices.csv`

A synthetic invoice CSV demonstrating the expected format for `scripts/preflight.py`.

### Required columns (in order):

| Column | Description |
|---|---|
| `Session Date` | ISO date (`YYYY-MM-DD`). Must be within the NDIS 2-year window from today. |
| `Service Type` | e.g. `Physiotherapy`, `Occupational Therapy`, `Speech Pathology` |
| `Provider` | Literal that must match a `PROVIDER_<ID>_CSV_NAME` in your `.env` |
| `Practitioner` | Free text — used in the portal's Description field |
| `Invoice Number` | Unique invoice identifier |
| `Service Code` | Optional NDIS support category code (e.g. `15_055_0128_1_3`) |
| `Amount (AUD)` | Dollar amount with `$` prefix (e.g. `$61.00`) |
| `Invoice Date` | ISO date when the invoice was issued |
| `Payment/Receipt Date` | ISO date when paid (can be empty) |
| `Status` | `Paid`, `Unpaid`, etc. |
| `Cancellation?` | `YES` for cancellation rows, `No` otherwise |
| `Source File` | Optional reference to the source PDF (e.g. `ESA`, `PPSC`) |

### Notes:

- All provider names, practitioner names, invoice numbers, and amounts are **synthetic**.
- The sample uses `Sample Provider A` and `Sample Provider B` which are configured in `.env.example`.
- To test: `cp examples/sample_invoices.csv invoices.csv && python scripts/preflight.py`
- Replace with your own data before running real claims.
