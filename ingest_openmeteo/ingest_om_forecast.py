"""
Module 2c — Open-Meteo Forecast API (live forecast, used at prediction time).

One request per area; each run overwrites the previous file.
Output: data/raw/openmeteo/live_forecast/live_forecast_<area>_hourly.csv

  python ingest_openmeteo/ingest_om_forecast.py                     # 7 days ahead + 1 day back
  python ingest_openmeteo/ingest_om_forecast.py --forecast-days 3 --past-days 2
"""
from datetime import datetime, timezone

import pandas as pd

import openmeteo_common as om

URL = "https://api.open-meteo.com/v1/forecast"
OUT_DIR = om.RAW_DIR / "live_forecast"


def main() -> None:
    p = om.parser("Download the current Open-Meteo forecast for Anchorage")
    p.add_argument("--forecast-days", type=int, default=7, choices=range(1, 17), metavar="1-16")
    p.add_argument("--past-days", type=int, default=1, choices=range(0, 93), metavar="0-92")
    args = p.parse_args()

    fetched = pd.Timestamp(datetime.now(timezone.utc)).floor("min")
    for point, loc in om.select_areas(args.areas, args.private).items():
        label = f"live_forecast/{point}"
        print(f"Fetching {label} ({loc['name']})...")
        params = {"latitude": loc["lat"], "longitude": loc["lon"],
                  "forecast_days": args.forecast_days, "past_days": args.past_days}
        try:
            raw, units, elevation = om.request_hourly(URL, params, label)
        except RuntimeError as e:
            print(f"  skipping area: {e}")
            continue
        h = om.clean(raw, units)
        h.insert(2, "fetched_utc", fetched)   # when this forecast was pulled
        om.save(h, OUT_DIR / f"live_forecast_{point}_hourly.csv", label, units, elevation)


if __name__ == "__main__":
    main()
