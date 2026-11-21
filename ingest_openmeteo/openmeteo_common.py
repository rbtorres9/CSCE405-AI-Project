"""
Shared code for the Open-Meteo ingest scripts (Module 2).

  ingest_om_archive.py           Historical Weather API  -> data/raw/openmeteo/
  ingest_om_hist_forecast.py     Historical Forecast API -> data/raw/openmeteo/historical_forecast/
  ingest_om_forecast.py          Forecast API (live)     -> data/raw/openmeteo/live_forecast/

Each script only decides the URL and the dates; requesting, unit conversion,
weather-code flags, the summary and saving all live here so the three outputs
have identical columns.
"""
import argparse
import time
import json
from datetime import date
from pathlib import Path

import pandas as pd
import requests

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
    return areas



def save(h: pd.DataFrame, out_path: Path, label: str, units: dict, elevation) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    h.to_csv(out_path, index=False)
    summarize(h, label, units, elevation)
    print(f"Saved -> {out_path}")
