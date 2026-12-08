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
import numpy as np
import pandas as pd

from forecast import FORECAST_DAYS, PARAMS_FILE, STATIONS_FILE, choose_location
from evaluate import ALERT_MM

from merge_daily import OUT_DIR, RAW, load_hourly, one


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


GHCNH_FILE = "USW00026451_*_hourly.csv"                    # airport, the only hourly station
CLEAN_DEPTH_FILE = OUT_DIR / "ghcnh_airport_depth_clean.csv"
INTENSITY = {1: "light", 2: "moderate", 3: "heavy"}


def airport_hours(start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    """Airport hours from start to end (local days), labelled by hour start, with cleaned depth."""
    h = load_hourly(one(RAW / "ghcnh", GHCNH_FILE), "ts_utc")
    h = h[(h.index >= start) & (h.index < end)].copy()
    clean = pd.read_csv(CLEAN_DEPTH_FILE, usecols=["ts_utc", "snow_depth_clean"])
    depth = clean.set_index(pd.to_datetime(clean["ts_utc"], utc=True))["snow_depth_clean"]
    h["depth_mm"] = pd.to_datetime(h["ts_utc"], utc=True).map(depth).to_numpy()
    return h


def hourly_table(h: pd.DataFrame, date: pd.Timestamp) -> pd.DataFrame:
    """One day's airport hours, laid out like forecast.py's hourly table."""
    day = h[(h.index >= date) & (h.index < date + pd.Timedelta(days=1))]
    return pd.DataFrame({
        "hour": day.index.strftime("%H:%M"),
        "temp_c": day["temperature"].round(1).to_numpy(),
        "prcp_mm": day["precipitation"].to_numpy(),
        "snow": day["snow_intensity"].fillna(0).astype(int).map(INTENSITY).fillna("").to_numpy(),
        "freezing": np.where(day["freezing_precip"].astype(str).eq("True"), "yes", ""),
        "depth_cm": (day["depth_mm"] / 10).round(1).to_numpy(),
    })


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
    hours = airport_hours(run_date, run_date + pd.Timedelta(days=FORECAST_DAYS))
    days = pd.date_range(run_date, periods=FORECAST_DAYS)
    while True:
        pick = input(f"\nHourly table (airport observations): day 1-{FORECAST_DAYS}, 'a' all, 'q' quit: ").strip().lower()
        if pick == "q":
            break
        if pick == "a":
            picks = range(1, FORECAST_DAYS + 1)
        elif pick.isdigit() and 1 <= int(pick) <= FORECAST_DAYS:
            picks = [int(pick)]
        else:
            print(f"  Enter a day number 1-{FORECAST_DAYS}, 'a' or 'q'.")
            continue
        for i in picks:
            date = days[i - 1]
            t = hourly_table(hours, date)
            print(f"\n{date:%a %d %b} (airport)")
            print("  No airport hours for this day." if t.empty else t.to_string(index=False, na_rep="—"))


if __name__ == "__main__":
    main()
