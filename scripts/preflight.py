#!/usr/bin/env python3
"""Phase 0.3 — Preflight CSV filter.

Reads /Users/djcal/GIT/NDIS/invoices.csv, applies the NDIS 2-year filter,
merges the 9-Mar-2026 ESA Speech same-day pair into one row, and writes
output/claims_to_submit.csv with 11 columns and 46 data rows.

Per user decision 2026-06-10:
    - Source CSV: invoices.csv (NOT a Merged_NDIS_claim.csv)
    - PDFs are not required (upload step is skipped)
    - Description format: "{Service Type} - {Provider}"
    - PPSC provider short form: "Penrith Physiotherapy"
    - Cancellation sub-reason: "No show due to health reason"

Output: output/claims_to_submit.csv
Stdout: human-readable summary (verified by user before sign-off Gate 0).
"""
from __future__ import annotations

import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from auth.config import PROVIDERS

# --- Paths -------------------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[1]
WORKSPACE_ROOT = PROJECT_ROOT.parent
SOURCE_CSV = WORKSPACE_ROOT / "invoices.csv"
OUTPUT_CSV = PROJECT_ROOT / "output" / "claims_to_submit.csv"

# --- Constants ---------------------------------------------------------------

CUTOFF_DATE = date(2024, 6, 10)  # NDIS 2-year rule (today is 2026-06-10)
MERGE_DATE = date(2026, 3, 9)     # Same-day pair date
MERGE_INVOICES = ("INV-000367388", "INV-000368333")
MERGE_DESCRIPTION = "Speech Pathology - Early Start Australia"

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
    if not SOURCE_CSV.exists():
        print(f"ERROR: source CSV not found at {SOURCE_CSV}", file=sys.stderr)
        return 2

    df = pd.read_csv(SOURCE_CSV)
    print(f"Loaded {len(df)} rows from {SOURCE_CSV.name}")

    # Parse dates
    df["Session Date"] = df["Session Date"].apply(parse_iso_date)

    # NDIS 2-year filter
    pre = len(df)
    df = df[df["Session Date"] >= CUTOFF_DATE].copy()
    dropped_age = pre - len(df)
    print(f"After 2-year filter (>= {CUTOFF_DATE.isoformat()}): {len(df)} rows "
          f"({dropped_age} dropped)")

    # Identify the same-day pair to merge
    pair_mask = (
        (df["Session Date"] == MERGE_DATE)
        & (df["Service Type"] == "Speech Pathology")
        & (df["Provider"] == "Early Start Australia")
        & (df["Invoice Number"].isin(MERGE_INVOICES))
    )
    pair = df[pair_mask]
    if len(pair) != 2:
        print(
            f"ERROR: expected exactly 2 rows for the 9-Mar-2026 same-day pair, "
            f"found {len(pair)}. Aborting.",
            file=sys.stderr,
        )
        return 3
    pair_sum = pair["Amount (AUD)"].str.replace("$", "", regex=False).astype(float).sum()
    expected_sum = 290.99
    if abs(pair_sum - expected_sum) > 0.005:
        print(
            f"ERROR: same-day pair sums to ${pair_sum:.2f}, expected "
            f"${expected_sum:.2f}. Update the merge amount in preflight.py.",
            file=sys.stderr,
        )
        return 4

    # Build the merged row (drop the two originals, append one synthetic row)
    df = df[~pair_mask].copy()

    merged_row = {
        "Session Date": MERGE_DATE,
        "Service Type": "Speech Pathology",
        "Provider": "Early Start Australia",
        "Practitioner": "Myra Khan",
        "Invoice Number": f"{MERGE_INVOICES[0]}/{MERGE_INVOICES[1]}",
        "Service Code": "",
        "Amount (AUD)": "$290.99",
        "Invoice Date": MERGE_DATE.isoformat(),
        "Payment/Receipt Date": "",
        "Status": "Paid",
        "Cancellation?": "No",
    }
    df = pd.concat([df, pd.DataFrame([merged_row])], ignore_index=True)
    print(f"After 9-Mar-2026 merge: {len(df)} rows (1 merged pair)")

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
            "merged_pair": r["Invoice Number"] == merged_row["Invoice Number"],
            "claim_type": claim_type,
            "provider": portal_provider,
            "abn": abn,
            "practitioner": practitioner,
            "original_row_ids": (
                ",".join(MERGE_INVOICES)
                if r["Invoice Number"] == merged_row["Invoice Number"]
                else ""
            ),
        })

    out = pd.DataFrame(rows, columns=[
        "Source File",
        "Invoice Number",
        "Service Date",
        "Amount (AUD)",
        "Service Type",
        "is_cancellation",
        "merged_pair",
        "claim_type",
        "provider",
        "abn",
        "practitioner",
        "original_row_ids",
    ])

    # Sort by Service Date (oldest first) for predictable run order
    out["_sort_date"] = pd.to_datetime(out["Service Date"], format="%d/%m/%Y")
    out = out.sort_values("_sort_date").drop(columns=["_sort_date"]).reset_index(drop=True)

    OUTPUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUTPUT_CSV, index=False)

    # --- Summary ------------------------------------------------------------
    cancellations = out[out["is_cancellation"] == True]  # noqa: E712
    merged = out[out["merged_pair"] == True]  # noqa: E712
    total = out["Amount (AUD)"].astype(float).sum()
    direct = out[out["claim_type"] == "Direct service"]
    canc = out[out["claim_type"] == "Cancellation Charges"]

    print("")
    print("=" * 60)
    print("PREFLIGHT SUMMARY")
    print("=" * 60)
    print(f"Source rows         : {pre}")
    print(f"After 2-yr filter   : {len(df) + 1}  (1 row pre-merge)")
    print(f"Rows to submit      : {len(out)}")
    print(f"  Direct service    : {len(direct)}  (${direct['Amount (AUD)'].astype(float).sum():.2f})")
    print(f"  Cancellations     : {len(canc)}  (${canc['Amount (AUD)'].astype(float).sum():.2f})")
    print(f"Merged pairs        : {len(merged)}  ({','.join(MERGE_INVOICES)} -> $290.99)")
    print(f"Drops               : {dropped_age}")
    print(f"TOTAL to claim      : ${total:.2f}")
    print(f"Output              : {OUTPUT_CSV}")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
