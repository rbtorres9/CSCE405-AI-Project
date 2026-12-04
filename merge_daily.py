"""
Module 5 — Align every source onto daily timelines (Anchorage local days), one file per source group.

Reads the raw CSVs from Modules 1, 1b and 2 and writes, one row per local calendar day:
  data/processed/daily_stations.csv              GHCN-Daily (FO + airport fill, CoCoRaHS) + GHCN-Hourly airport
  data/processed/om/<area>/daily_om_archive_<area>.csv     Open-Meteo archive, per area
  data/processed/om/<area>/daily_om_forecast_<area>.csv    Open-Meteo historical forecast, per area
  All files share the same `date` index, so they join on it. `winter` is only in daily_stations.csv.
Raw files keep each source's own field names (GHCN: SNWD, SNOW, ...; GHCNh: temperature, ...;
Open-Meteo: temperature_2m, snowfall in cm, ...). They are renamed here to unit-suffixed
names (snwd_mm, temp_c, ...).

The station-vs-Open-Meteo report is printed and saved to data/processed/reports/station_vs_om_comparison/.

  python merge_daily.py                        # stations + every area with raw Open-Meteo files
  python merge_daily.py --area uaa_ecb         # stations + one area (also the report's area)
  python merge_daily.py --compare airport      # report against another area
"""
import argparse
from pathlib import Path

import pandas as pd

from hourly_clean_depth import clean_snow_depth

RAW = Path("data/raw")
OUT_DIR = Path("data/processed")
OM_OUT_DIR = OUT_DIR / "om"
REPORT_DIR = OUT_DIR / "reports" / "station_vs_om_comparison"
LOCAL_TZ = "America/Anchorage"
START = "2015-01-01"   # first year with hourly airport data and Open-Meteo archive
DEFAULT_COMPARE = "forecast_office"   # Open-Meteo point matching the ground truth (obs_* is mostly Forecast Office)

DAILY_FILES = {
    "fo": "USC00500275_*.csv",   # Forecast Office (primary)
    "ap": "USW00026451_*.csv",   # airport (gap filler)
    "cc": "US1AKAB0052_*.csv",   # CoCoRaHS (held-out test site)
}
CC_SHIFT_DAYS = -1   # CoCoRaHS reads at 07:00, so its 24-h totals belong mostly to the day before

# Units: GHCN metric = mm and °C
GHCND_NAMES = {"SNWD": "snwd_mm", "SNOW": "snow_mm", "PRCP": "prcp_mm", "WESF": "snow_swe_mm", "WESD": "snwd_swe_mm",
               "TMAX": "tmax_c", "TMIN": "tmin_c"}
GHCNH_NAMES = {"temperature": "temp_c", "precipitation": "prcp_mm"}          # °C, mm
OM_NAMES = {"temperature_2m": "temp_c", "precipitation": "prcp_mm", "rain": "rain_mm"}  # °C, mm, mm
OM_SNOWFALL_CM_TO_MM = 10.0   # Open-Meteo returns snowfall in cm (see the ingest summary "API units")

OM_FILES = {   # Open-Meteo source -> (raw subfolder/file prefix, column prefix, output file prefix)
    "archive": ("archive", "om_arch", "daily_om_archive"),
    "historical_forecast": ("historical_forecast", "om_fc", "daily_om_forecast"),
}


def one(folder: Path, pattern: str) -> Path:
    hits = sorted(folder.glob(pattern))
    if not hits:
        raise SystemExit(f"No file matching {folder / pattern}. Run the ingest step first.")
    return hits[0]


def load_daily(key: str) -> pd.DataFrame:
    df = pd.read_csv(one(RAW / "ghcnd", DAILY_FILES[key]), parse_dates=["DATE"]).set_index("DATE")
    return df.rename(columns=GHCND_NAMES)


def load_hourly(path: Path, time_col: str) -> pd.DataFrame:
    """Hourly CSV -> local-time index. Hours are labeled hour-ending, so step back 1 h:
    the hour ending at local midnight then counts toward the day it happened in."""
    h = pd.read_csv(path, low_memory=False)
    ts = pd.to_datetime(h[time_col], utc=True).dt.tz_convert(LOCAL_TZ).dt.tz_localize(None)
    h.index = ts - pd.Timedelta(hours=1)
    return h


def hours_true(flag: pd.Series) -> pd.Series:
    """Hours per day where the flag is True. Blank (not 0) on days with no reported hours."""
    d = flag.astype("boolean").resample("D")
    return d.sum().where(d.count() > 0)


def finish(df: pd.DataFrame) -> pd.DataFrame:
    """Trim to START and to the days that have data, then fill in every day so gaps show as blank rows."""
    df = df.sort_index().loc[START:]
    df = df.loc[df.first_valid_index():df.last_valid_index()]
    df = df.reindex(pd.date_range(df.index.min(), df.index.max(), freq="D"))
    df.index.name = "date"
    return df


def station_block() -> pd.DataFrame:
    fo, ap, cc = load_daily("fo"), load_daily("ap"), load_daily("cc")
    out = pd.DataFrame(index=fo.index.union(ap.index).union(cc.index))

    # Ground truth: Forecast Office, gaps filled from the airport (same snowpack).
    for col in ("snwd_mm", "snow_mm", "prcp_mm", "tmax_c", "tmin_c"):
        out[f"obs_{col}"] = fo[col].combine_first(ap[col])
    out["obs_filled"] = fo["snwd_mm"].isna() & ap["snwd_mm"].notna()

    # snowpack water equivalent, Forecast Office only (airport doesn't report it)
    if "snwd_swe_mm" in fo:
        out["obs_snwd_swe_mm"] = fo["snwd_swe_mm"]

    # CoCoRaHS: depth is an instant reading (no shift); 24-h totals move back one day.
    out["cc_snwd_mm"] = cc["snwd_mm"]
    for col in ("snow_mm", "prcp_mm", "snow_swe_mm"):
        if col in cc:
            out[f"cc_{col}"] = cc[col].shift(CC_SHIFT_DAYS, freq="D")
    return out


def airport_hourly_block(ap_daily_snwd: pd.Series) -> pd.DataFrame:
    h = load_hourly(one(RAW / "ghcnh", "USW00026451_*_hourly.csv"), "ts_utc").rename(columns=GHCNH_NAMES)
    h = clean_snow_depth(h, ap_daily_snwd)
    clean_cols = ["ts_utc", "ts_local", "snow_depth", "snow_depth_clean", "depth_flag"]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    h[clean_cols].to_csv(OUT_DIR / "ghcnh_airport_depth_clean.csv", index=False)
    print("Depth flags (GHCNh airport):", h["depth_flag"].value_counts().to_dict())
    d = h.resample("D")
    return pd.DataFrame({
        "ap_temp_mean_c": d["temp_c"].mean(),
        "ap_temp_min_c": d["temp_c"].min(),
        "ap_temp_max_c": d["temp_c"].max(),
        "ap_prcp_mm": d["prcp_mm"].sum(min_count=1),
        "ap_snow_hours": hours_true(h["snowing"]),
        "ap_snow_intensity_max": d["snow_intensity"].max(),
        "ap_freezing_hours": hours_true(h["freezing_precip"]),
        "ap_hours_reported": d["temp_c"].count(),
        "ap_snwd_mm": d["snow_depth_clean"].last(),
        "ap_snwd_readings": d["snow_depth_clean"].count(),
        "ap_snwd_removed": (h["depth_flag"].notna() & (h["depth_flag"] != "ok")).resample("D").sum(),
    })


def build_stations() -> pd.DataFrame:
    df = station_block().join(airport_hourly_block(load_daily("ap")["snwd_mm"]), how="outer")
    df = finish(df)
    df["obs_filled"] = df["obs_filled"].astype("boolean").fillna(False).astype(bool)
    df.insert(0, "winter", df.index.year - (df.index.month < 7))   # Jan 2025 -> winter 2024
    return df


def om_areas(source: str) -> list[str]:
    """Area keys with a raw hourly file for this Open-Meteo source."""
    folder = OM_FILES[source][0]
    paths = (RAW / "openmeteo" / folder).glob(f"{folder}_*_hourly.csv")
    return sorted(p.name[len(folder) + 1:-len("_hourly.csv")] for p in paths)


def openmeteo_block(source: str, area: str) -> pd.DataFrame | None:
    folder, prefix, _ = OM_FILES[source]
    path = RAW / "openmeteo" / folder / f"{folder}_{area}_hourly.csv"
    if not path.exists():
        print(f"Skipping {path} (not found)")
        return None
    h = load_hourly(path, "time").rename(columns=OM_NAMES)
    h["snowfall_mm"] = h["snowfall"] * OM_SNOWFALL_CM_TO_MM
    d = h.resample("D")
    # Open-Meteo snow depth is left out on purpose: the archive's bias swings 0 to 43 cm
    # between winters, and the forecast's depth is unreliable (near zero all of winter 2025-26).
    df = pd.DataFrame({
        f"{prefix}_snowfall_mm": d["snowfall_mm"].sum(min_count=1),
        f"{prefix}_prcp_mm": d["prcp_mm"].sum(min_count=1),
        f"{prefix}_rain_mm": d["rain_mm"].sum(min_count=1),
        f"{prefix}_temp_mean_c": d["temp_c"].mean(),
        f"{prefix}_temp_min_c": d["temp_c"].min(),
        f"{prefix}_temp_max_c": d["temp_c"].max(),
        f"{prefix}_snow_hours": hours_true(h["snowing"]),
    })
    return finish(df)


def save(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    df.round(2).to_csv(path)
    print(f"Saved -> {path} ({df.index.min().date()} -> {df.index.max().date()}, {len(df)} days)")

def report(stations: pd.DataFrame, om: list[pd.DataFrame], area: str) -> None:
    """Station columns next to one Open-Meteo area: coverage and per-winter totals. Printed and saved."""
    df = stations
    for block in om:
        df = df.join(block, how="left")   # keep station days only
    lines = [f"Stations vs Open-Meteo area: {area}" + ("" if om else " (no Open-Meteo files found)"),
             f"Range: {df.index.min().date()} -> {df.index.max().date()} ({len(df)} days)",
             "", "Coverage % per column:"]
    cov = (df.drop(columns=["winter", "obs_filled"]).notna().mean() * 100).round(1)
    lines.append(cov.to_string())

    cols = [c for c in ("obs_snow_mm", "cc_snow_mm", "om_arch_snowfall_mm", "om_fc_snowfall_mm") if c in df]
    season = df[df.index.month.isin([10, 11, 12, 1, 2, 3, 4])]
    snow = (season.groupby("winter")[cols].sum(min_count=1) / 10).round(0)
    snow.columns = [c.replace("_mm", "_cm") for c in snow.columns]
    lines += ["", "Snowfall per winter, Oct-Apr (cm):", snow.to_string()]

    temp_cols = [c for c in ("ap_temp_mean_c", "om_arch_temp_mean_c", "om_fc_temp_mean_c") if c in df]
    cold = df[df.index.month.isin([11, 12, 1, 2, 3])]
    temp = cold.groupby("winter")[temp_cols].mean().round(1)
    lines += ["", "Mean temperature per winter, Nov-Mar (°C):", temp.to_string()]

    text = "\n".join(lines)
    print("\n" + text)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / f"report_{area}.txt").write_text(text + "\n", encoding="utf-8")
    snow.to_csv(REPORT_DIR / f"snowfall_per_winter_{area}.csv")
    temp.to_csv(REPORT_DIR / f"temp_per_winter_{area}.csv")
    print(f"\nReport saved -> {REPORT_DIR}")


def main() -> None:
    p = argparse.ArgumentParser(description="Align all sources onto daily timelines (one file per source group)")
    p.add_argument("--area", help="only this Open-Meteo area (default: every area with raw files)")
    p.add_argument("--compare", help=f"Open-Meteo area for the report (default: --area, else {DEFAULT_COMPARE})")
    args = p.parse_args()
    compare = args.compare or args.area or DEFAULT_COMPARE

    stations = build_stations()
    save(stations, OUT_DIR / "daily_stations.csv")

    compare_blocks = []
    for source, (_, _, out_prefix) in OM_FILES.items():
        areas = [args.area] if args.area else om_areas(source)
        for area in areas:
            block = openmeteo_block(source, area)
            if block is None:
                continue
            save(block, OM_OUT_DIR / area / f"{out_prefix}_{area}.csv")
            if area == compare:
                compare_blocks.append(block)
        if compare not in areas:   # --compare outside --area: read for the report, don't save
            block = openmeteo_block(source, compare)
            if block is not None:
                compare_blocks.append(block)

    report(stations, compare_blocks, compare)


if __name__ == "__main__":
    main()