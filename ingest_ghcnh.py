"""
Module 1b — GHCN-Hourly (GHCNh) ingestion for Anchorage airport station

Downloads yearly PSV files, prints the quality codes and weather codes it finds
(so we can decide what to mask), adds a 'snowing' flag, collapses the
irregular airport reports into a clean hourly grid, and saves one CSV per station.
"""
import argparse
import io
import re
from datetime import date
from pathlib import Path

import pandas as pd
import requests

import ingest_update as upd


BASE = "https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/access/by-year"

STATIONS = {
    "USW00026451": "ted_stevens_airport",  # main hourly source
}

FIELDS = ["temperature", "dew_point_temperature", "relative_humidity", "precipitation", "snow_depth"]
WX_COLS = [f"pres_wx_{kind}{i}" for kind in ("mw", "au") for i in (1, 2, 3)]
PASS_QC = {"", "0", "1", "4", "5", "9", "A", "I", "P"}  # legacy ISD pass/accepted codes
BLOWING_SNOW = re.compile(r"(?:BL|DR)SN")
FREEZING_PATTERN = re.compile(r"FZ(?:RA|DZ)|PL")


def normalize_qc(s: pd.Series) -> pd.Series:
    """'5.0' -> '5', NaN -> ''."""
    return s.astype("string").fillna("").str.strip().str.replace(r"\.0$", "", regex=True)


def snow_intensity(cell: str) -> int:
    """0 none, 1 light (-SN), 2 moderate (SN), 3 heavy (+SN). Blowing/drifting snow ignored."""
    code = BLOWING_SNOW.sub("", cell.split(":")[0])
    if "SN" not in code:
        return 0
    if code.startswith("+"):
        return 3
    if code.startswith("-"):
        return 1
    return 2

RAW_DIR = Path("data/raw/ghcnh")
LOCAL_TZ = "America/Anchorage"


def fetch_year(station: str, year: int) -> pd.DataFrame | None:
    url = f"{BASE}/{year}/psv/GHCNh_{station}_{year}.psv"
    r = requests.get(url, timeout=180)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    df = pd.read_csv(io.StringIO(r.text), sep="|", low_memory=False)
    df.columns = df.columns.str.lower()
    return df.copy()  # de-fragment


def fetch_station(station: str, start_year: int, end_year: int) -> pd.DataFrame:
    frames = []
    for year in range(start_year, end_year + 1):
        df = fetch_year(station, year)
        print(f"  {station} {year}: {'missing' if df is None else len(df)} rows")
        if df is not None:
            frames.append(df)
    if not frames:
        raise ValueError(f"No GHCNh data for {station}")
    return pd.concat(frames, ignore_index=True)


def qc_report(raw: pd.DataFrame, name: str) -> None:
    """Show which quality codes and weather codes actually appear, before we mask anything."""
    print(f"\n-- Codes seen: {name} --")
    for f in FIELDS:
        qc = f"{f}_quality_code"
        if qc in raw:
            counts = raw.loc[raw[f].notna(), qc].astype("string").fillna("<blank>").value_counts()
            print(f"  {f} quality codes: {counts.head(8).to_dict()}")
    wx_present = [c for c in WX_COLS if c in raw]
    if wx_present:
        wx = pd.concat([raw[c] for c in wx_present]).dropna().astype(str)
        print(f"  top present-weather codes: {wx.value_counts().head(12).to_dict()}")


def tidy(raw: pd.DataFrame) -> pd.DataFrame:
    """Keep needed columns, mask failed QC, build weather flags, merge duplicate reports."""
    out = pd.DataFrame({"ts_utc": pd.to_datetime(raw["date"], utc=True)})
    for f in FIELDS:
        if f not in raw:
            out[f] = float("nan")
            continue
        values = pd.to_numeric(raw[f], errors="coerce")
        qc_col = f"{f}_quality_code"
        if qc_col in raw:
            values = values.mask(~normalize_qc(raw[qc_col]).isin(PASS_QC))
        out[f] = values

    wx_present = [c for c in WX_COLS if c in raw]
    if wx_present:
        wx = raw[wx_present].astype("string").fillna("")
        out["snow_intensity"] = wx.apply(lambda col: col.map(snow_intensity)).max(axis=1)
        out["freezing_precip"] = wx.apply(lambda col: col.str.contains(FREEZING_PATTERN)).any(axis=1)
    else:
        out["snow_intensity"] = 0
        out["freezing_precip"] = False

    # Rows sharing a timestamp are merged: first non-null value per field, worst weather wins.
    out = out.groupby("ts_utc").agg(
        {**{f: "first" for f in FIELDS}, "snow_intensity": "max", "freezing_precip": "max"}
    )
    return out.reset_index()



def to_hourly(obs: pd.DataFrame) -> pd.DataFrame:
    """
    Airports send a routine report at about :53 each hour plus extra reports in
    between. The extra reports give precipitation accumulated since the last
    routine report, so summing every report would double count. The window
    (prev :53, this :53] gets labeled with the next top of the hour, and taking
    the max precipitation in each window gives the hourly total.
    """
    obs = obs.set_index("ts_utc")
    bucket = (obs.index + pd.Timedelta(minutes=7)).ceil("h")
    g = obs.groupby(bucket)

    hourly = pd.DataFrame({
        "temperature":           g["temperature"].mean(),            # °C
        "dew_point_temperature": g["dew_point_temperature"].mean(),  # °C
        "relative_humidity":     g["relative_humidity"].mean(),      # %
        "precipitation":         g["precipitation"].max(),           # mm
        "snow_depth":            g["snow_depth"].last(),             # mm, last non-null reading in the hour
        "snow_intensity":  g["snow_intensity"].max(),
        "freezing_precip": g["freezing_precip"].any(),    
    })

    full = pd.date_range(hourly.index.min(), hourly.index.max(), freq="h", tz="UTC")
    hourly = hourly.reindex(full)
    hourly["snow_intensity"] = hourly["snow_intensity"].astype("Int64")      # missing hour -> <NA>
    hourly["snowing"] = (hourly["snow_intensity"] > 0).astype("boolean")
    hourly["freezing_precip"] = hourly["freezing_precip"].astype("boolean")
    hourly.index.name = "ts_utc"
    hourly.insert(0, "ts_local", hourly.index.tz_convert(LOCAL_TZ))
    return hourly.reset_index()


def summarize(h: pd.DataFrame, name: str) -> None:
    print(f"\n== {name} ==")
    print(f"Range: {h['ts_utc'].min()} -> {h['ts_utc'].max()} ({len(h)} hours)")
    cov = (h.drop(columns=["ts_utc", "ts_local"]).notna().mean() * 100).round(1)
    print("Coverage % per column:")
    print(cov.to_string())
    print(f"Hours flagged snowing: {int(h['snowing'].fillna(False).sum())}")
    print(f"Hours flagged freezing precip: {int(h['freezing_precip'].fillna(False).sum())}")
    print(f"Hours with a snow depth reading: {int(h['snow_depth'].notna().sum())}")

def main() -> None:
    p = argparse.ArgumentParser(description="Download GHCN-Hourly for Anchorage airports")
    upd.add_args(p)
    p.add_argument("--end-year", type=int, default=date.today().year)
    args = p.parse_args()

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    for station, name in STATIONS.items():
        print(f"Fetching {name} ({station})...")
        out_path = RAW_DIR / f"{station}_{name}_hourly.csv"
        start_year, merge = upd.plan(args, out_path, "ts_utc")
        raw = fetch_station(station, start_year, args.end_year)
        qc_report(raw, name)
        hourly = to_hourly(tidy(raw))
        hourly.insert(1, "station", station)
        if merge:
            hourly = upd.merge_saved(out_path, hourly, "ts_utc", FIELDS, "h")
        hourly.to_csv(out_path, index=False)
        summarize(hourly, name)
        print(f"Saved -> {out_path}")


if __name__ == "__main__":
    main()