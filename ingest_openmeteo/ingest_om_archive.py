"""
Module 2a — Open-Meteo Historical Weather API (reanalysis archive).

Training inputs for the correction model. Output: data/raw/openmeteo/archive/archive_<area>_hourly.csv

  python ingest_openmeteo/ingest_om_archive.py                      # every saved area, 2000 -> ~6 days ago
  python ingest_openmeteo/ingest_om_archive.py --areas uaa_library --start-year 2020

"""
from datetime import date, timedelta

import openmeteo_common as om

URL = "https://archive-api.open-meteo.com/v1/archive"
LAG_DAYS = 6   # reanalysis lags ~5 days behind today
OUT_DIR = om.RAW_DIR / "archive"


def main() -> None:
    p = om.parser("Download Open-Meteo archive (Historical Weather API) for Anchorage")
    om.upd.add_args(p)
    args = p.parse_args()

    end_date = date.today() - timedelta(days=LAG_DAYS)
    for point, loc in om.select_areas(args.areas, args.private).items():
        label = f"archive/{point}"
        print(f"Fetching {label} ({loc['name']})...")
        out_path = OUT_DIR / f"archive_{point}_hourly.csv"
        start_year, merge = om.upd.plan(args, out_path, "time")
        try:
            raw, units, elevation = om.fetch_years(URL, label, loc["lat"], loc["lon"], start_year, end_date)
        except ValueError as e:   # every year failed for this area
            print(f"  skipping area: {e}")
            continue
        om.save(om.clean(raw, units), out_path, label, units, elevation, merge)

if __name__ == "__main__":
    main()
