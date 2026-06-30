#!/usr/bin/env python3
"""Record a manual claim-submission via Playwright's Code Generator.

Launches `playwright codegen --target=python https://myplace.ndis.gov.au/`
as a child process. The codegen tool opens TWO windows:
  - A headed Chromium pointing at myplace (so you can log in via Bitwarden
    + Touch ID and fill the claim form)
  - The Playwright Inspector, which records every action you take in
    real time and shows the generated Python code

The script blocks on a `<Enter>` prompt after codegen starts, so the
Inspector keeps recording. When you press Enter, the script kills
codegen, copies the recorded Python to `output/recorded_actions.py`,
and prints a summary.

Usage:
    python scripts/record_claim.py
    python scripts/record_claim.py --label cancellation   # saves to
                                                          # output/recorded_actions_cancellation.py
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--label",
        default="",
        help="Optional suffix for the recorded-actions file, e.g. 'cancellation' → "
             "output/recorded_actions_cancellation.py",
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()

    # Resolve playwright on PATH (it's installed in the venv)
    playwright_bin = shutil.which("playwright")
    if not playwright_bin:
        print("ERROR: `playwright` CLI not found on PATH.", file=sys.stderr)
        print("Activate the venv:  source .venv/bin/activate", file=sys.stderr)
        return 1

    # Output paths
    suffix = f"_{args.label}" if args.label else ""
    out_dir = PROJECT_ROOT / "output"
    out_dir.mkdir(exist_ok=True)
    out_path = out_dir / f"recorded_actions{suffix}.py"

    # Run codegen. We pipe stdout to /dev/null so the Inspector window
    # is the only thing visible. stdin is a TTY so the user can type.
    print("=================================================================")
    print("  Starting Playwright Codegen")
    print("=================================================================")
    print("  • A headed Chromium window will open at https://myplace.ndis.gov.au/")
    print("  • A 'Playwright Inspector' window will open alongside it")
    print()
    print("  Steps to record a real claim:")
    print("    1. Click the Bitwarden extension icon → select NDIS passkey")
    print("    2. Confirm with Touch ID (or device passcode)")
    print("    3. Once on myplace, click the participant's Payment Request link")
    print("    4. Click 'Add <participant>'s Payment Request'")
    print("    5. Fill the form exactly as you would for a real claim:")
    print("         - Leave Acting As = the participant (do NOT re-select)")
    print("         - Fill Support Start Date and End Date (dd/mm/yyyy)")
    print("         - Select Claim Type (Cancellation Charges for cancellation)")
    print("         - If cancellation, pick Cancellation Reason")
    print("         - Support Category, Provider, ABN, Description, Amount")
    print("         - Click 'Yes' for 'Can you provide the provider ABN?'")
    print("    6. Click 'Next' (Document Upload — skip the upload, click Next again)")
    print("    7. On the declaration page, tick the checkbox")
    print("    8. Click 'Submit' (this WILL submit a real claim — be sure!)")
    print()
    print("  Once the claim is submitted and you can see the confirmation page,")
    print("  return to THIS terminal and press <Enter> to stop recording.")
    print("=================================================================")
    print()
    input("Press <Enter> to start the codegen browser window: ")
    print()

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] Launching: playwright codegen --target=python {out_path}")
    print(f"[{timestamp}] (Output will be written to: {out_path})")
    print(f"[{timestamp}] (Press Ctrl+C in this terminal to abort early.)")
    print()

    codegen = subprocess.Popen(
        [playwright_bin, "codegen", "--target=python", "--output", str(out_path),
         "https://myplace.ndis.gov.au/"],
        cwd=str(PROJECT_ROOT),
    )

    try:
        # Block until the user indicates they're done
        input(
            f"\n>>> Claim submitted? Press <Enter> here to stop recording and save to:\n"
            f"    {out_path.relative_to(PROJECT_ROOT)}\n>>> "
        )
    except KeyboardInterrupt:
        print("\n[record] Ctrl+C received — stopping codegen...")
    finally:
        codegen.terminate()
        try:
            codegen.wait(timeout=5)
        except subprocess.TimeoutExpired:
            codegen.kill()
            codegen.wait()

    if not out_path.exists():
        print(f"\n[record] WARNING: {out_path} was not created.", file=sys.stderr)
        print("[record] Did you perform any actions in the browser?", file=sys.stderr)
        return 1

    size = out_path.stat().st_size
    print()
    print("=================================================================")
    print(f"  Recorded actions saved to: {out_path.relative_to(PROJECT_ROOT)}")
    print(f"  Size: {size} bytes")
    print("=================================================================")
    print()
    print("Next steps:")
    print("  1. Open the file and review the generated actions.")
    print("  2. Send the file to your AI assistant — it will be used as the")
    print("     reference for writing auth/fill_form.py and submit_one.py.")
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
