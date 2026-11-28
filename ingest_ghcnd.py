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

import ingest_update as upd


BASE_URL = "https://www.ncei.noaa.gov/access/services/data/v1"

STATIONS = {
    "USC00500275": "anchorage_forecast_office",  # primary
    "USW00026451": "ted_stevens_airport",        # supplementary
    "US1AKAB0052": "anchorage_4_7_ssw",

}

# GHCN elements, saved under their own names (units with units=metric)
DATATYPES = [
    "SNWD",   # snow depth on ground, mm
    "SNOW",   # new snowfall, mm
    "PRCP",   # precipitation (liquid equivalent), mm
    "WESF",   # water equivalent of new snowfall, mm (CoCoRaHS reports it)
    "WESD",   # water equivalent of snow on the ground, mm (Forecast Office, ~37% of days)
    "TMAX",   # max temperature, °C
    "TMIN",   # min temperature, °C
]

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
    out = pd.DataFrame({"DATE": pd.to_datetime(raw["DATE"])})

    for element in DATATYPES:
        if element not in raw:
            out[element] = float("nan")
            continue
        values = pd.to_numeric(raw[element], errors="coerce")

        # Attributes look like "mflag,qflag,sflag,obs_time".
        # A non-blank qflag means the value failed a NOAA quality check.
        attr_col = f"{element}_ATTRIBUTES"
        if attr_col in raw:
            qflag = raw[attr_col].fillna("").str.split(",").str[1].fillna("").str.strip()
            values = values.mask(qflag != "")

        out[element] = values

    out = out.drop_duplicates("DATE").set_index("DATE").sort_index()

    # Every calendar day gets a row; missing days become NaN (the Kalman step needs this).
    full_range = pd.date_range(out.index.min(), out.index.max(), freq="D")
    out = out.reindex(full_range)
    out.index.name = "DATE"
    return out.reset_index()


def summarize(df: pd.DataFrame, name: str) -> None:
    """Quick sanity report."""
    print(f"\n== {name} ==")
    print(f"Range: {df['DATE'].min().date()} -> {df['DATE'].max().date()} ({len(df)} days)")
    coverage = (df.drop(columns="DATE").notna().mean() * 100).round(1)
    print("Coverage % per column:")
    print(coverage.to_string())
    winter = df[df["DATE"].dt.month.isin([12, 1, 2, 3])]
    print(f"Median winter snow depth (mm): {winter['SNWD'].median()}")
    print(f"Max snow depth (mm): {df['SNWD'].max()}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Download GHCN-Daily for Anchorage stations")
    upd.add_args(parser)
    parser.add_argument("--end-year", type=int, default=date.today().year)
    args = parser.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)

    for station_id, name in STATIONS.items():
        print(f"Fetching {name} ({station_id})...")
        out_path = RAW_DIR / f"{station_id}_{name}.csv"
        start_year, merge = upd.plan(args, out_path, "DATE")
        raw = fetch_station(station_id, start_year, args.end_year)
        df = clean(raw)
        df.insert(1, "station", station_id)
        if merge:
            df = upd.merge_saved(out_path, df, "DATE", DATATYPES, "D")
        df.to_csv(out_path, index=False)
        summarize(df, name)


if __name__ == "__main__":
    main()