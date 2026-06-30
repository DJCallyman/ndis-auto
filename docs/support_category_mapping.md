# Provider & Support Category Mapping

> **Source:** Provider configuration is loaded from `.env` via `auth/config.py`.
> **Description format:** `{Service Type} - {Practitioner}` — see `auth/fill_form.py`.

## Provider table

Providers are configured via `PROVIDER_*` environment variables. See `.env.example` for the naming convention. The `auth/config.py` loader builds the `PROVIDERS` dict at import time:

```python
PROVIDERS = {
    "<CSV name>": {
        "name": "<portal name>",
        "abn": "<11-digit ABN>",
        "service_types": ["<Service Type>", ...],
    },
    ...
}
```

| Provider (portal value) | ABN | Allowed `Service Type` values | Source CSV `Provider` literal |
|---|---|---|---|
| *(from `auth.config.PROVIDERS`)* | *(from `auth.config.PROVIDERS`)* | *(from `auth.config.PROVIDERS`)* | *(from `auth.config.PROVIDERS`)* |

## CSV → portal mapping

For every row in `invoices.csv`, the preflight script (`scripts/preflight.py`) maps the `Provider` column to the portal `Provider, Business or Person` value using `auth.config.PROVIDERS`:

| CSV `Provider` literal | Portal `Provider` |
|---|---|
| *(key in `PROVIDERS`)* | *(value of `PROVIDERS[key]["name"]`)* |
| anything else | **HARD HALT** — `preflight.py` will refuse to proceed |

The `Service Type` column in the CSV must be in the provider's `service_types` list. If not, `preflight.py` raises and the row is skipped (after which `bulk_run.py` will log the error and stop).

## Practitioner → description

The portal's **Description of support or service provided** field is filled with `{Service Type} - {Practitioner}`. The `Practitioner` column is carried through `preflight.py` as a column in `claims_to_submit.csv`, and `fill_form.py` formats the description from `row['Service Type']` and `row['practitioner']`.

## Support Category

**Constant for all rows:** `CB Daily Activity(58952066)` (the only category used in NDIS for self-managed CB Daily Activity supports).

## Cancellation rows

If `Cancellation? == "YES"` in the CSV, preflight sets:

- `is_cancellation = True`
- `claim_type = "Cancellation Charges"`
- `cancellation_reason = "No show due to health reason"`

`fill_form.py` then selects these in the form.

## Cross-check against `invoices.csv`

Run `python scripts/preflight.py` to verify your CSV against your configured providers. The script will hard-halt if any row references an unknown provider.
