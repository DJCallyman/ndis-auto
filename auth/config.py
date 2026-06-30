"""Centralised configuration loader.

All participant-identifying information (NDIS number, participant name,
representative name) and provider details (names, ABNs, service types)
are loaded from environment variables. The `.env` file is gitignored;
see `.env.example` for the template.

Usage:
    from auth.config import NDIS_PARTICIPANT_NUMBER, NDIS_PARTICIPANT_NAME, ...

The values are validated at import time. If a required variable is
missing, the loader raises a clear error pointing to `.env.example`.
"""
from __future__ import annotations

import os
from pathlib import Path


def _load_dotenv() -> None:
    """Minimal .env loader (avoids adding python-dotenv as a dependency).

    Lines starting with `#` and blank lines are ignored. Quotes are
    stripped. Existing environment variables take precedence.
    """
    env_path = Path(__file__).resolve().parents[1] / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        # Don't clobber values already set in the real environment
        os.environ.setdefault(key, value)


_load_dotenv()


def _required(name: str) -> str:
    val = os.environ.get(name, "").strip()
    if not val:
        raise RuntimeError(
            f"Required environment variable {name!r} is not set. "
            f"Copy .env.example to .env and fill in the values."
        )
    return val


# --- Participant identity (required) ----------------------------------------

NDIS_PARTICIPANT_NUMBER: str = _required("NDIS_PARTICIPANT_NUMBER")
NDIS_PARTICIPANT_NAME: str = _required("NDIS_PARTICIPANT_NAME")
NDIS_REPRESENTATIVE: str = _required("NDIS_REPRESENTATIVE")

# --- Derived UI labels ------------------------------------------------------
# The myplace portal personalises link/button text with the participant's
# first name, e.g. "<First>'s Payment Request" / "Add <First>'s Payment
# Request". We derive the first name from the full name so the automation
# matches whatever name is configured.

def _first_name(full_name: str) -> str:
    return full_name.split()[0].strip()


PARTICIPANT_FIRST_NAME: str = _first_name(NDIS_PARTICIPANT_NAME)
PAYMENT_REQUEST_LINK_LABEL: str = f"{PARTICIPANT_FIRST_NAME}'s Payment Request"
ADD_PAYMENT_REQUEST_LABEL: str = f"Add {PARTICIPANT_FIRST_NAME}'s Payment Request"


# --- Provider configuration -------------------------------------------------
# Providers are loaded from env vars using a naming convention:
#   PROVIDER_<ID>_CSV_NAME       — literal in invoices.csv
#   PROVIDER_<ID>_PORTAL_NAME    — value entered in the portal form
#   PROVIDER_<ID>_ABN            — 11-digit ABN
#   PROVIDER_<ID>_SERVICE_TYPES  — comma-separated list
#
# Example (in .env):
#   PROVIDER_<ID>_CSV_NAME=Your Provider Name (as it appears in invoices.csv)
#   PROVIDER_<ID>_PORTAL_NAME=Your Provider Name (as entered in the portal)
#   PROVIDER_<ID>_ABN=12345678901
#   PROVIDER_<ID>_SERVICE_TYPES=Service Type 1,Service Type 2
#
# Add as many PROVIDER_* blocks as you have providers. The <ID> prefix
# is arbitrary — just keep it consistent within each block.

def _load_providers() -> dict[str, dict]:
    """Scan env for PROVIDER_*_CSV_NAME blocks and build the PROVIDERS dict.

    Returns a dict keyed by CSV name (the literal in invoices.csv) with
    values: {"name": portal_name, "abn": abn, "service_types": [list]}.
    """
    providers: dict[str, dict] = {}
    seen_prefixes: set[str] = set()
    for key in sorted(os.environ):
        if not (key.startswith("PROVIDER_") and key.endswith("_CSV_NAME")):
            continue
        prefix = key[: -len("_CSV_NAME")]
        if prefix in seen_prefixes:
            continue
        seen_prefixes.add(prefix)
        csv_name = os.environ[f"{prefix}_CSV_NAME"].strip()
        portal_name = os.environ.get(f"{prefix}_PORTAL_NAME", csv_name).strip()
        abn = os.environ.get(f"{prefix}_ABN", "").strip()
        service_types_raw = os.environ.get(f"{prefix}_SERVICE_TYPES", "").strip()
        service_types = [s.strip() for s in service_types_raw.split(",") if s.strip()]
        providers[csv_name] = {
            "name": portal_name,
            "abn": abn,
            "service_types": service_types,
        }
    return providers


PROVIDERS: dict[str, dict] = _load_providers()
