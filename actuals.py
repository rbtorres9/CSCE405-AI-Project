"""
What actually happened: station records for the 7 days of a forecast replay, laid out like forecast.py's
daily table, so the two can be read side by side.

  python forecast.py --run-date 2026-11-18 --location forecast_office
  python actuals.py  --run-date 2026-11-18 --location forecast_office

Ground truth per location (data/processed/daily_stations.csv):
  forecast_office     Forecast Office (airport-filled), the model's ground truth   obs_snwd_mm, obs_snow_mm, obs_tmax_c
  anchorage_4_7_ssw   CoCoRaHS AK-AB-52, never used in training                     cc_snwd_mm, cc_snow_mm
                      (depth is read at 07:00, so the next morning's reading stands for the end of a day)
  airport             airport hourly depth (gaps common), Forecast Office snowfall  ap_snwd_mm, obs_snow_mm, ap_temp_max_c
  anything else       no station there: the Forecast Office record is shown
SHOVEL uses the same rule as forecast.py: new snow x A (kf_params.json) >= 5 cm.
"""
import argparse
import json

import pandas as pd

from forecast import FORECAST_DAYS, PARAMS_FILE, STATIONS_FILE, choose_location
from evaluate import ALERT_MM

SOURCES = {   # location key: (label, depth column, snowfall column, max-temp column)
    "forecast_office": ("Forecast Office station (airport-filled)", "obs_snwd_mm", "obs_snow_mm", "obs_tmax_c"),
    "anchorage_4_7_ssw": ("CoCoRaHS AK-AB-52 (never used in training)", "cc_snwd_mm", "cc_snow_mm", None),
    "airport": ("airport hourly depth; snowfall from the Forecast Office", "ap_snwd_mm", "obs_snow_mm", "ap_temp_max_c"),
}


def actuals_table(st: pd.DataFrame, run_date: pd.Timestamp, depth_col: str, snow_col: str,
                  tmax_col: str | None, a: float) -> pd.DataFrame:
    days = pd.date_range(run_date, periods=FORECAST_DAYS)
    depth = st[depth_col].reindex(days.union([run_date - pd.Timedelta(days=1)]))
    snow = st[snow_col].reindex(days)

    def cm(x):
        return "  —  " if pd.isna(x) else f"{x / 10:5.1f}"

    t = pd.DataFrame(index=pd.RangeIndex(1, FORECAST_DAYS + 1))
    t["day"] = days.strftime("%a %d %b")
    t["snow_cm"] = (snow / 10).round(1).to_numpy()
    t["tmax_c"] = st[tmax_col].reindex(days).round(1).to_numpy() if tmax_col else float("nan")
    starts = depth.shift(1).reindex(days)                       # end of the day before = start of the day
    t["depth_cm"] = [f"{cm(s)} -> {cm(e)}" for s, e in zip(starts, depth.reindex(days))]
    t["alert"] = ["SHOVEL" if pd.notna(s) and s * a >= ALERT_MM else "" for s in snow]
    return t


def main() -> None:
    ap = argparse.ArgumentParser(description="Station record for the 7 days of a forecast replay")
    ap.add_argument("--run-date", required=True, help="same date as forecast.py --run-date (YYYY-MM-DD)")
    ap.add_argument("--location", help="saved location key (menu if left out)")
    args = ap.parse_args()

    run_date = pd.Timestamp(args.run_date)
    loc = choose_location(args.location)
    label, depth_col, snow_col, tmax_col = SOURCES.get(loc["key"], SOURCES["forecast_office"])
    if loc["key"] not in SOURCES:
        label = f"no station at {loc['name']}; showing the {label}"

    st = pd.read_csv(STATIONS_FILE, parse_dates=["date"], index_col="date")
    if loc["key"] == "anchorage_4_7_ssw":                      # 07:00 reading of day d+1 = end of day d
        st["cc_snwd_mm"] = st["cc_snwd_mm"].shift(-1, freq="D")
    last = st[depth_col].last_valid_index()
    a = json.loads(PARAMS_FILE.read_text())["A_snow_to_depth"]

    print(f"\n{loc['name']} — what happened, 7 days from {run_date:%a %d %b %Y}")
    print(f"Source: {label}.")
    if last is None or last < run_date + pd.Timedelta(days=FORECAST_DAYS - 1):
        hint = "the airport's hourly depth has gaps" if loc["key"] == "airport" else \
            "refresh with ingest_ghcnd.py + merge_daily.py"
        when = "no depth record at all" if last is None else f"no depth record after {last:%d %b %Y}"
        print(f"Note: {when}; {hint}.")
    print("Columns: station snowfall | max temp | depth start -> end of day | SHOVEL = about 5 cm or more of new snow\n")
    print(actuals_table(st, run_date, depth_col, snow_col, tmax_col, a).to_string(na_rep="—"))


if __name__ == "__main__":
    main()
