"""
Module 1 — GHCN-Daily ingestion via the NCEI Access Data Service.

Pulls SNWD, SNOW, PRCP, TMAX, TMIN for the Anchorage stations in metric units,
drops values that failed NOAA quality checks, fills the calendar so missing
days are explicit NaN, and saves one CSV per station to data/raw/ghcnd/.
"""
import argparse
from datetime import date
from pathlib import Path

import pandas as pd
import requests

BASE_URL = "https://www.ncei.noaa.gov/access/services/data/v1"

STATIONS = {
    "USC00500275": "anchorage_forecast_office",  # primary
    "USW00026451": "ted_stevens_airport",        # supplementary
    "US1AKAB0052": "anchorage_4_7_ssw",

}

# GHCN element -> output column name (units with units=metric)
DATATYPES = {
    "SNWD": "snwd_mm",   # snow depth on ground
    "SNOW": "snow_mm",   # new snowfall
    "PRCP": "prcp_mm",   # precipitation (liquid equivalent)
    "WESF": "snow_swe_mm", # water equivalent of new snowfall (CoCoRaHS reports it)
    "TMAX": "tmax_c",
    "TMIN": "tmin_c",
}

RAW_DIR = Path("data/raw/ghcnd")


def fetch_chunk(station_id: str, start: str, end: str, timeout: int = 90) -> pd.DataFrame:
    """Fetch one date range for one station. Returns raw records as a DataFrame."""
    params = {
        "dataset": "daily-summaries",
        "stations": station_id,
        "startDate": start,
        "endDate": end,
        "dataTypes": ",".join(DATATYPES),
        "units": "metric",
        "includeAttributes": "true",
        "format": "json",
    }
    resp = requests.get(BASE_URL, params=params, timeout=timeout)
    resp.raise_for_status()
    return pd.DataFrame.from_records(resp.json())


def fetch_station(station_id: str, start_year: int, end_year: int) -> pd.DataFrame:
    """Fetch year by year (keeps each request small and avoids timeouts)."""
    chunks = []
    today = date.today().isoformat()
    for year in range(start_year, end_year + 1):
        start = f"{year}-01-01"
        end = min(f"{year}-12-31", today)
        df = fetch_chunk(station_id, start, end)
        print(f"  {station_id} {year}: {len(df)} rows")
        if not df.empty:
            chunks.append(df)
    if not chunks:
        raise ValueError(f"No data returned for {station_id}")
    return pd.concat(chunks, ignore_index=True)


def clean(raw: pd.DataFrame) -> pd.DataFrame:
    """Numeric conversion, quality-flag masking, full daily calendar."""
    out = pd.DataFrame({"date": pd.to_datetime(raw["DATE"])})

    for element, col in DATATYPES.items():
        if element not in raw:
            out[col] = float("nan")
            continue
        values = pd.to_numeric(raw[element], errors="coerce")

        # Attributes look like "mflag,qflag,sflag,obs_time".
        # A non-blank qflag means the value failed a NOAA quality check.
        attr_col = f"{element}_ATTRIBUTES"
        if attr_col in raw:
            qflag = raw[attr_col].fillna("").str.split(",").str[1].fillna("").str.strip()
            values = values.mask(qflag != "")

        out[col] = values

    out = out.drop_duplicates("date").set_index("date").sort_index()

    # Every calendar day gets a row; missing days become NaN (the Kalman step needs this).
    full_range = pd.date_range(out.index.min(), out.index.max(), freq="D")
    out = out.reindex(full_range)
    out.index.name = "date"
    return out.reset_index()


def summarize(df: pd.DataFrame, name: str) -> None:
    """Quick sanity report."""
    print(f"\n== {name} ==")
    print(f"Range: {df['date'].min().date()} -> {df['date'].max().date()} ({len(df)} days)")
    coverage = (df.drop(columns="date").notna().mean() * 100).round(1)
    print("Coverage % per column:")
    print(coverage.to_string())
    winter = df[df["date"].dt.month.isin([12, 1, 2, 3])]
    print(f"Median winter snow depth (mm): {winter['snwd_mm'].median()}")
    print(f"Max snow depth (mm): {df['snwd_mm'].max()}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Download GHCN-Daily for Anchorage stations")
    parser.add_argument("--start-year", type=int, default=2000)
    parser.add_argument("--end-year", type=int, default=date.today().year)
    args = parser.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)

    for station_id, name in STATIONS.items():
        print(f"Fetching {name} ({station_id})...")
        raw = fetch_station(station_id, args.start_year, args.end_year)
        df = clean(raw)
        df.insert(1, "station", station_id)
        out_path = RAW_DIR / f"{station_id}_{name}.csv"
        df.to_csv(out_path, index=False)
        summarize(df, name)
        print(f"Saved -> {out_path}")


if __name__ == "__main__":
    main()