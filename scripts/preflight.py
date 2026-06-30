#!/usr/bin/env python3
"""Phase 0.3 — Preflight CSV filter.

Reads `invoices.csv` from the project root, applies the NDIS 2-year
filter, maps providers via `auth.config.PROVIDERS`, and writes
`output/claims_to_submit.csv` ready for submission.

Per user decision 2026-06-10:
    - Source CSV: invoices.csv (NOT a Merged_NDIS_claim.csv)
    - PDFs are not required (upload step is skipped)
    - Description format: "{Service Type} - {Practitioner}"
    - Cancellation sub-reason: "No show due to health reason"

Output: output/claims_to_submit.csv
Stdout: human-readable summary (verified by user before sign-off Gate 0).
"""
from __future__ import annotations

import os
import sys
from datetime import date, datetime
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from auth.config import PROVIDERS  # noqa: E402

# --- Paths -------------------------------------------------------------------

SOURCE_CSV = PROJECT_ROOT / "invoices.csv"
OUTPUT_CSV = PROJECT_ROOT / "output" / "claims_to_submit.csv"

# --- Constants ---------------------------------------------------------------

# NDIS 2-year rule: invoices older than 2 years from today are excluded.
# The cutoff is computed at runtime from today's date.
SUPPORT_CATEGORY = "CB Daily Activity(58952066)"

# Cancellation sub-reason used for every cancellation row (per user decision)
CANCELLATION_REASON = "No show due to health reason"


def map_provider(csv_provider: str, service_type: str) -> tuple[str, str, str]:
    """Map a CSV Provider literal to (portal_provider, abn, claim_type_default).

    Returns the portal value + ABN from the PROVIDERS dict loaded by
    auth/config.py from environment variables. claim_type default is
    "Direct service" — preflight will overwrite it to "Cancellation Charges"
    for cancellation rows.

    HARD HALT: raises ValueError if the provider is not in PROVIDERS.
    """
    if csv_provider not in PROVIDERS:
        raise ValueError(
            f"Unknown CSV Provider literal: {csv_provider!r}. "
            f"Add a PROVIDER_* block to .env (see .env.example) "
            f"before re-running. Aborting."
        )
    entry = PROVIDERS[csv_provider]
    return (entry["name"], entry["abn"], "Direct service")


def is_paid_unpaid_marker(row: pd.Series) -> bool:
    """Return True if the row's Cancellation? column says YES (any case)."""
    val = str(row.get("Cancellation?", "")).strip().upper()
    return val in {"YES", "Y", "TRUE", "1"}


def parse_iso_date(s: str) -> date:
    return datetime.strptime(str(s).strip(), "%Y-%m-%d").date()


def to_au_date(d: date) -> str:
    """ISO date -> AU dd/mm/yyyy string for the portal Date of Support field."""
    return d.strftime("%d/%m/%Y")


def main() -> int:
    # Allow overriding the source CSV path via env var or CLI flag.
    source_csv = Path(os.environ.get("SOURCE_CSV", str(SOURCE_CSV)))
    if not source_csv.exists():
        print(f"ERROR: source CSV not found at {source_csv}", file=sys.stderr)
        return 2

    df = pd.read_csv(source_csv)
    print(f"Loaded {len(df)} rows from {source_csv.name}")

    # Parse dates
    df["Session Date"] = df["Session Date"].apply(parse_iso_date)

    # NDIS 2-year filter (cutoff = today minus 2 years)
    today = date.today()
    cutoff_date = date(today.year - 2, today.month, today.day)
    pre = len(df)
    df = df[df["Session Date"] >= cutoff_date].copy()
    dropped_age = pre - len(df)
    print(f"After 2-year filter (>= {cutoff_date.isoformat()}): {len(df)} rows "
          f"({dropped_age} dropped)")

    # Apply provider mapping + cancellation flags
    rows = []
    for _, r in df.iterrows():
        portal_provider, abn, _ = map_provider(r["Provider"], r["Service Type"])
        is_cancellation = is_paid_unpaid_marker(r)
        claim_type = "Cancellation Charges" if is_cancellation else "Direct service"
        amount_str = str(r["Amount (AUD)"]).replace("$", "").strip()
        amount = float(amount_str)
        practitioner = str(r.get("Practitioner", "")).strip()
        rows.append({
            "Source File": r.get("Source File", ""),
            "Invoice Number": r["Invoice Number"],
            "Service Date": to_au_date(r["Session Date"]),
            "Amount (AUD)": f"{amount:.2f}",
            "Service Type": r["Service Type"],
            "is_cancellation": bool(is_cancellation),
            "claim_type": claim_type,
            "provider": portal_provider,
            "abn": abn,
            "practitioner": practitioner,
        })

    out = pd.DataFrame(rows, columns=[
        "Source File",
        "Invoice Number",
        "Service Date",
        "Amount (AUD)",
        "Service Type",
        "is_cancellation",
        "claim_type",
        "provider",
        "abn",
        "practitioner",
    ])

    # Sort by Service Date (oldest first) for predictable run order
    out["_sort_date"] = pd.to_datetime(out["Service Date"], format="%d/%m/%Y")
    out = out.sort_values("_sort_date").drop(columns=["_sort_date"]).reset_index(drop=True)

    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUTPUT_CSV, index=False)

    # --- Summary ------------------------------------------------------------
    total = out["Amount (AUD)"].astype(float).sum()
    direct = out[out["claim_type"] == "Direct service"]
    canc = out[out["claim_type"] == "Cancellation Charges"]

    print("")
    print("=" * 60)
    print("PREFLIGHT SUMMARY")
    print("=" * 60)
    print(f"Source rows         : {pre}")
    print(f"After 2-yr filter   : {len(out)}")
    print(f"Rows to submit      : {len(out)}")
    print(f"  Direct service    : {len(direct)}  (${direct['Amount (AUD)'].astype(float).sum():.2f})")
    print(f"  Cancellations     : {len(canc)}  (${canc['Amount (AUD)'].astype(float).sum():.2f})")
    print(f"Drops               : {dropped_age}")
    print(f"TOTAL to claim      : ${total:.2f}")
    print(f"Output              : {OUTPUT_CSV}")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
