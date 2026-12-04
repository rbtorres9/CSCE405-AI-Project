"""
Module 2b — Open-Meteo Historical Forecast API (stitched short-range model runs).

Matches the archive every day from 2017 on at the station points (CHANGELOG_2026-12-03); kept for comparison.
Output: data/raw/openmeteo/historical_forecast/historical_forecast_<area>_hourly.csv

  python ingest_openmeteo/ingest_om_hist_forecast.py                # every saved area, 2000 -> yesterday
"""
from datetime import date, timedelta

import openmeteo_common as om

URL = "https://historical-forecast-api.open-meteo.com/v1/forecast"
OUT_DIR = om.RAW_DIR / "historical_forecast"


def main() -> None:
    p = om.parser("Download Open-Meteo historical forecasts for Anchorage")
    om.upd.add_args(p)
    args = p.parse_args()

    end_date = date.today() - timedelta(days=1)
    for point, loc in om.select_areas(args.areas, args.private).items():
        label = f"historical_forecast/{point}"
        print(f"Fetching {label} ({loc['name']})...")
        out_path = OUT_DIR / f"historical_forecast_{point}_hourly.csv"
        start_year, merge = om.upd.plan(args, out_path, "time")
        try:
            raw, units, elevation = om.fetch_years(URL, label, loc["lat"], loc["lon"], start_year, end_date)
        except ValueError as e:   # every year failed for this area
            print(f"  skipping area: {e}")
            continue
        om.save(om.clean(raw, units), out_path, label, units, elevation, merge)


if __name__ == "__main__":
    main()
