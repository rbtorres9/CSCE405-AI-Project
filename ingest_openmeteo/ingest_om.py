"""
Run all three Open-Meteo ingest scripts with their default settings.

  python ingest_openmeteo/ingest_om.py               # default_locations.json + locations.json
  python ingest_openmeteo/ingest_om.py --private     # locations_private.json only

Same as running, one after another (with --private added to each when given):
  python ingest_openmeteo/ingest_om_archive.py
  python ingest_openmeteo/ingest_om_hist_forecast.py
  python ingest_openmeteo/ingest_om_forecast.py

Each script runs in its own process, so one failing does not stop the others.
"""

import argparse
import subprocess
import sys
import time
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPTS = [
    HERE / "ingest_om_archive.py",
    HERE / "ingest_om_hist_forecast.py",
    HERE / "ingest_om_forecast.py",
]


def main() -> None:
    p = argparse.ArgumentParser(description="Run all three Open-Meteo ingest scripts with default settings")
    p.add_argument("--private", action="store_true",
                   help="fetch areas from config/locations_private.json instead of the shareable ones")
    args = p.parse_args()   # any other option is rejected here
    extra = ["--private"] if args.private else []

    results = []
    for script in SCRIPTS:
        print(f"\n######## {' '.join([script.name, *extra])} ########", flush=True)
        start = time.monotonic()
        code = subprocess.run([sys.executable, str(script), *extra], cwd=ROOT).returncode
        minutes = (time.monotonic() - start) / 60
        results.append((script.name, code, minutes))
        
    print("\n######## Summary ########")
    for module, code, minutes in results:
        status = "ok" if code == 0 else f"FAILED (exit code {code})"
        print(f"  {module:45s} {status:22s} {minutes:5.1f} min")

    if any(code != 0 for _, code, _ in results):
        sys.exit(1)


if __name__ == "__main__":
    main()
