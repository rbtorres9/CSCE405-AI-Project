"""
Module 2 — Open-Meteo ingestion (reanalysis archive + historical forecasts).

Fetches hourly weather for the yard and the airport point, converts units to
the pipeline's (mm, °C, %), derives snow/freezing flags from WMO weather codes
so they line up with the GHCNh flags, and saves one CSV per source per point.
"""
import argparse
import time
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import requests

from manual_location_input import load_locations


ENDPOINTS = {
    "archive":  "https://archive-api.open-meteo.com/v1/archive",
    "forecast": "https://historical-forecast-api.open-meteo.com/v1/forecast",
}


HOURLY_VARS = [
    "temperature_2m", "dew_point_2m", "relative_humidity_2m",
    "precipitation", "rain", "snowfall", "snow_depth",
    "weather_code", "cloud_cover",
]

# Open-Meteo variable -> pipeline column. Length variables are converted to mm.
RENAME = {
    "temperature_2m": "temp_c",
    "dew_point_2m": "dewpt_c",
    "relative_humidity_2m": "rh_pct",
    "cloud_cover": "cloud_pct",
}
LENGTH_VARS = {"precipitation": "prcp_mm", "rain": "rain_mm", "snowfall": "snowfall_mm", "snow_depth": "snwd_mm"}
TO_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "inch": 25.4}

# WMO weather codes -> same 0-3 intensity scale as GHCNh
SNOW_CODES = {71: 1, 77: 1, 85: 1, 73: 2, 75: 3, 86: 3}
FREEZING_CODES = {56, 57, 66, 67}

RAW_DIR = Path("data/raw/openmeteo")
LOCAL_TZ = "America/Anchorage"

# rate-imiting handling
MAX_RETRIES = 3   # retries per chunk on HTTP 429
PAUSE_S = 10      # pause between chunks (~6 year-chunks/min stays well under the limit)



def fetch_chunk(source: str, lat: float, lon: float, start: str, end: str):
    params = {
        "latitude": lat,
        "longitude": lon,
        "start_date": start,
        "end_date": end,
        "hourly": ",".join(HOURLY_VARS),
        "timezone": "GMT",
    }

    # retry on 429 instead of failing the chunk
    for attempt in range(1, MAX_RETRIES + 1):
        r = requests.get(ENDPOINTS[source], params=params, timeout=120)
        if r.status_code != 429:
            break
        wait = 65 * attempt
        print(f"  rate limited, waiting {wait}s (attempt {attempt}/{MAX_RETRIES})")
        time.sleep(wait)
    
    if r.status_code != 200:
        try:
            reason = r.json().get("reason", r.text[:200])
        except ValueError:
            reason = r.text[:200]
        raise RuntimeError(f"{source} {start}..{end}: HTTP {r.status_code} - {reason}")
    data = r.json()
    return pd.DataFrame(data["hourly"]), data["hourly_units"], data.get("elevation")


def fetch_source(source: str, point: str, lat: float, lon: float, start_year: int, end_date: date):
    frames, units, elevation = [], None, None

    for year in range(start_year, end_date.year + 1):
        start = f"{year}-01-01"
        end = min(date(year, 12, 31), end_date).isoformat()
        try:
            df, units, elevation = fetch_chunk(source, lat, lon, start, end)
        except RuntimeError as e:
            print(f"  skipped: {e}")
            continue
        filled = df.drop(columns="time").notna().any(axis=1).mean() * 100
        print(f"  {source}/{point} {year}: {len(df)} hours, {filled:.0f}% with data")
        frames.append(df)
        # pace requests
        time.sleep(PAUSE_S)

    if not frames:
        raise ValueError(f"No Open-Meteo data for {source}/{point}")
    return pd.concat(frames, ignore_index=True), units, elevation


def clean(df: pd.DataFrame, units: dict) -> pd.DataFrame:
    out = pd.DataFrame({"ts_utc": pd.to_datetime(df["time"], utc=True)})

    for var, col in RENAME.items():
        out[col] = pd.to_numeric(df.get(var), errors="coerce")

    for var, col in LENGTH_VARS.items():
        factor = TO_MM[units[var]]  # fails loudly if the API reports an unexpected unit
        out[col] = pd.to_numeric(df[var], errors="coerce") * factor

    wx = pd.to_numeric(df["weather_code"], errors="coerce")
    intensity = wx.map(SNOW_CODES).fillna(0).where(wx.notna())
    out["wx_code"] = wx.astype("Int64")
    out["snow_intensity"] = intensity.astype("Int64")
    out["snowing"] = (out["snow_intensity"] > 0).astype("boolean")
    out["freezing_precip"] = wx.isin(FREEZING_CODES).where(wx.notna()).astype("boolean")

    out = out.drop_duplicates("ts_utc").sort_values("ts_utc").reset_index(drop=True)
    out.insert(1, "ts_local", out["ts_utc"].dt.tz_convert(LOCAL_TZ))
    return out


def summarize(h: pd.DataFrame, label: str, units: dict, elevation) -> None:
    print(f"\n== {label} ==")
    print(f"Range: {h['ts_utc'].min()} -> {h['ts_utc'].max()} ({len(h)} hours)")
    print(f"Model grid elevation: {elevation} m")
    print(f"API units: snowfall={units['snowfall']}, snow_depth={units['snow_depth']}, precip={units['precipitation']}")
    cov = (h.drop(columns=["ts_utc", "ts_local"]).notna().mean() * 100).round(1)
    print("Coverage % per column:")
    print(cov.to_string())
    print(f"Hours flagged snowing: {int(h['snowing'].fillna(False).sum())}")
    print(f"Hours flagged freezing precip: {int(h['freezing_precip'].fillna(False).sum())}")
    winter = h[h["ts_utc"].dt.month.isin([12, 1, 2, 3])]
    print(f"Median winter snow depth (mm): {winter['snwd_mm'].median()}")


def main() -> None:
    p = argparse.ArgumentParser(description="Download Open-Meteo hourly data for Anchorage")
    p.add_argument("--start-year", type=int, default=2015, help="archive start year")
    p.add_argument("--forecast-start", type=int, default=2022, help="historical-forecast start year")
    p.add_argument("--sources", nargs="+", choices=["archive", "forecast"],
                   default=["archive", "forecast"])    
    p.add_argument("--areas", nargs="+", help="area keys from manual_location_input.py list (default: all)")
    
    args = p.parse_args()

    today = date.today()
    plan = [
        ("archive", args.start_year, today - timedelta(days=6)),   # reanalysis lags ~5 days
        ("forecast", args.forecast_start, today - timedelta(days=1)),
    ]

    # keep only the requested sources
    plan = [step for step in plan if step[0] in args.sources]


    # load named areas and filter by --areas
    areas = load_locations()
    if args.areas:
        missing = set(args.areas) - set(areas)
        if missing:
            raise SystemExit(f"Unknown area(s): {', '.join(sorted(missing))}. Run: python manual_location_input.py list")
        areas = {k: v for k, v in areas.items() if k in args.areas}



    RAW_DIR.mkdir(parents=True, exist_ok=True)
    for source, start_year, end_date in plan:
        for point, loc in areas.items():
            print(f"Fetching {source} for {point} ({loc['name']})...")
            raw, units, elevation = fetch_source(source, point, loc["lat"], loc["lon"], start_year, end_date)
            h = clean(raw, units)
            out_path = RAW_DIR / f"{source}_{point}_hourly.csv"
            h.to_csv(out_path, index=False)
            summarize(h, f"{source}/{point}", units, elevation)
            print(f"Saved -> {out_path}")


if __name__ == "__main__":
    main()