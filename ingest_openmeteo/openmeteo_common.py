"""
Shared code for the Open-Meteo ingest scripts (Module 2).

  ingest_om_archive.py           Historical Weather API  -> data/raw/openmeteo/archive/
  ingest_om_hist_forecast.py     Historical Forecast API -> data/raw/openmeteo/historical_forecast/
  ingest_om_forecast.py          Forecast API (live)     -> data/raw/openmeteo/live_forecast/

Each script only decides the URL and the dates; requesting, the unit check,
weather-code flags, the summary and saving all live here so the three outputs
have identical columns. Columns keep the API's variable names and units.
"""
import argparse
import sys
import time
import json
from datetime import date
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # project root, for ingest_update
import ingest_update as upd


HOURLY_VARS = [
    "temperature_2m", "dew_point_2m", "relative_humidity_2m",
    "precipitation", "rain", "snowfall", "snow_depth",
    "weather_code", "cloud_cover",
]

LENGTH_VARS = {"precipitation": "prcp_mm", "rain": "rain_mm", "snowfall": "snowfall_mm", "snow_depth": "snwd_mm"}
TO_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "inch": 25.4}

# WMO weather codes -> same 0-3 intensity scale as GHCNh
SNOW_CODES = {71: 1, 77: 1, 85: 1, 73: 2, 75: 3, 86: 3}
FREEZING_CODES = {56, 57, 66, 67}

DEFAULTS_FILE = Path("config/default_locations.json")
LOCATIONS_FILE = Path("config/locations.json")           # must match manual_location_input.py
PRIVATE_FILE = Path("config/locations_private.json")     # must match manual_location_input.py

RAW_DIR = Path("data/raw/openmeteo")
LOCAL_TZ = "America/Anchorage"

# local JSON reader (missing file = no areas)

def read_json(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def default_areas() -> dict:
    """Station points from config/default_locations.json."""
    with DEFAULTS_FILE.open(encoding="utf-8") as f:
        return json.load(f)

# rate-limit handling
MAX_RETRIES = 3   # retries per request on HTTP 429
PAUSE_S = 10      # pause between yearly chunks (~6 year-chunks/min stays well under the limit)


def request_hourly(url: str, params: dict, label: str):
    """One GET with retry on HTTP 429. Returns (hourly DataFrame, units dict, grid elevation)."""
    params = {**params, "hourly": ",".join(HOURLY_VARS), "timezone": "GMT"}
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            r = requests.get(url, params=params, timeout=120)
        except requests.RequestException as e:   # no connection, timeout, DNS failure
            raise RuntimeError(f"{label}: {e}") from e
        if r.status_code != 429 or attempt == MAX_RETRIES:
            break
        wait = 65 * attempt

        print(f"  rate limited, waiting {wait}s (attempt {attempt}/{MAX_RETRIES})")
        time.sleep(wait)

    if r.status_code != 200:
        try:
            reason = r.json().get("reason", r.text[:200])
        except ValueError:
            reason = r.text[:200]
        raise RuntimeError(f"{label}: HTTP {r.status_code} - {reason}")
    data = r.json()
    return pd.DataFrame(data["hourly"]), data["hourly_units"], data.get("elevation")


def fetch_years(url: str, label: str, lat: float, lon: float, start_year: int, end_date: date):
    """Date-range APIs (archive, historical forecast): one request per calendar year."""
    frames, units, elevation = [], None, None
    for year in range(start_year, end_date.year + 1):
        start = f"{year}-01-01"
        end = min(date(year, 12, 31), end_date).isoformat()
        params = {"latitude": lat, "longitude": lon, "start_date": start, "end_date": end}
        try:
            df, units, elevation = request_hourly(url, params, f"{label} {start}..{end}")
        except RuntimeError as e:
            print(f"  skipped: {e}")
            continue
        filled = df.drop(columns="time").notna().any(axis=1).mean() * 100
        print(f"  {label} {year}: {len(df)} hours, {filled:.0f}% with data")
        frames.append(df)
        time.sleep(PAUSE_S)   # pace requests

    if not frames:
        raise ValueError(f"No Open-Meteo data for {label}")
    return pd.concat(frames, ignore_index=True), units, elevation


def clean(df: pd.DataFrame, units: dict) -> pd.DataFrame:
    out = pd.DataFrame({"time": pd.to_datetime(df["time"], utc=True)})

    for var in HOURLY_VARS:
        if var != "weather_code":
            out[var] = pd.to_numeric(df.get(var), errors="coerce")

    wx = pd.to_numeric(df["weather_code"], errors="coerce")
    intensity = wx.map(SNOW_CODES).fillna(0).where(wx.notna())
    out["weather_code"] = wx.astype("Int64")
    out["snow_intensity"] = intensity.astype("Int64")
    out["snowing"] = (out["snow_intensity"] > 0).astype("boolean")
    out["freezing_precip"] = wx.isin(FREEZING_CODES).where(wx.notna()).astype("boolean")

    out = out.drop_duplicates("time").sort_values("time").reset_index(drop=True)
    out.insert(1, "ts_local", out["time"].dt.tz_convert(LOCAL_TZ))
    return out


def summarize(h: pd.DataFrame, label: str, units: dict, elevation) -> None:
    print(f"\n== {label} ==")
    print(f"Range: {h['time'].min()} -> {h['time'].max()} ({len(h)} hours)")
    print(f"Model grid elevation: {elevation} m")
    print(f"API units: snowfall={units['snowfall']}, snow_depth={units['snow_depth']}, precip={units['precipitation']}")
    cov = (h.drop(columns=["time", "ts_local"]).notna().mean() * 100).round(1)
    print("Coverage % per column:")
    print(cov.to_string())
    print(f"Hours flagged snowing: {int(h['snowing'].fillna(False).sum())}")
    print(f"Hours flagged freezing precip: {int(h['freezing_precip'].fillna(False).sum())}")
    winter = h[h["time"].dt.month.isin([12, 1, 2, 3])]
    print(f"Median winter snow depth (m): {winter['snow_depth'].median()}")


def parser(description: str) -> argparse.ArgumentParser:
    """Argument parser with the --areas option every script shares."""
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--areas", nargs="+", help="area names to fetch (default: every area in the chosen set)")
    p.add_argument("--private", action="store_true",
                   help="fetch areas from config/locations_private.json instead of the shareable ones")
    return p


def select_areas(keys: list[str] | None, private: bool = False) -> dict:
    """
    Without --private: default stations + config/locations.json.
    With --private:    config/locations_private.json only.
    --areas then picks names from that set. Unknown names stop the script.
    """
    defaults = default_areas()
    shareable = {**defaults, **{k: v for k, v in read_json(LOCATIONS_FILE).items() if k not in defaults}}
    private_areas = {k: v for k, v in read_json(PRIVATE_FILE).items() if k not in shareable}    
    areas = private_areas if private else shareable
    if not areas:
        raise SystemExit(f"No areas saved in {PRIVATE_FILE if private else LOCATIONS_FILE}. "
                         f"Add one with: python manual_location_input.py")
    if keys:
        missing = set(keys) - set(areas)
        if missing:
            raise SystemExit(f"Unknown area(s): {', '.join(sorted(missing))}. "
                             f"Available: {', '.join(areas) or 'none'}")
        areas = {k: v for k, v in areas.items() if k in keys}

    # tag private locations with "*_private*" in their output files
    if private:
        areas = {k if k.endswith("_private") else f"{k}_private": v
                 for k, v in areas.items()}

    return areas



def save(h: pd.DataFrame, out_path: Path, label: str, units: dict, elevation, merge: bool = False) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if merge:
        value_cols = [v for v in HOURLY_VARS if v != "weather_code"]
        h = upd.merge_saved(out_path, h, "time", value_cols, "h")
    h.to_csv(out_path, index=False)
    summarize(h, label, units, elevation)