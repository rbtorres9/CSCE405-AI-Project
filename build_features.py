"""
Build the daily modeling table for the snow-depth-increase model.

Reads data/processed/daily_stations.csv joined with
data/processed/om/<area>/daily_om_forecast_<area>.csv and writes data/processed/features.csv
(default area) or data/processed/features_<area>.csv (other areas),
one row per snow-season day (Oct-May):
  - target: that day's station snow-depth change (today's depth minus yesterday's)
  - features: Open-Meteo historical forecast for the day and its neighbours
  - event_id: the snowfall event the day belongs to (<NA> outside events),
    used to score snowfall days and per-event totals
  - Kalman observations and CoCoRaHS columns, kept only for testing (never model inputs)
  - usable: True when the target and every feature are present
  - a train / val / test split by whole winters

The target always comes from obs_* (Forecast Office, gaps filled from the airport). At other areas
the table is for prediction only: the Open-Meteo inputs change, the station target does not.

Other scripts import SPLITS, FIRST_WINTER, OM, TARGET, FEATURES and load_features from here
so every model uses the same table and split.

  python build_features.py                  # forecast_office point (training; matches obs_*)
  python build_features.py --area uaa_ecb   # Open-Meteo inputs at another area (prediction only)
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

DATA_DIR = Path("data/processed")

OM = "om_fc"                  # Open-Meteo source: om_fc = historical forecast (chosen), om_arch = archive
OM_FILE = "daily_om_forecast"   # merge_daily.py output prefix for om_fc
DEFAULT_AREA = "forecast_office"   # Open-Meteo point matching the ground truth (obs_* is mostly Forecast Office)
FIRST_WINTER = 2016           # om_fc starts Jan 2017; rows with missing inputs are flagged unusable
MAX_GAP_DAYS = 1              # dry days allowed inside one event (snow, dry, snow = one storm)
SEASON_MONTHS = [10, 11, 12, 1, 2, 3, 4, 5]
SPLITS = {                    # whole winters, so no storm is split across sets
    "train": range(2016, 2022),          # winters 2016-2021
    "val": range(2022, 2024),            # winters 2022-2023
    "test": range(2024, 2026),           # winters 2024-2025
}

TARGET = "y_gain_mm"
FEATURES = [
    "om_snowfall_mm", "om_prcp_mm", "om_rain_mm", "om_swe_mm", "om_rain_frac",
    "om_temp_mean_c", "om_temp_min_c", "om_temp_max_c", "om_temp_range_c",
    "om_snow_hours",
    "om_snowfall_prev_mm", "om_snowfall_next_mm", "om_temp_mean_prev_c",
    "snwd_start_mm",
    "season_sin", "season_cos",
]
# Kept for testing only. obs_snow_mm / obs_tmax_c feed the Kalman validation run, not the model.
KEEP = ["event_id", "obs_snwd_mm", "obs_snow_mm", "obs_tmax_c", "obs_filled", "cc_snwd_mm", "cc_snow_mm"]


# --- Loading ---
def load_daily(area: str) -> pd.DataFrame:
    """Station days with one area's Open-Meteo columns, renamed om_fc_* -> om_*."""
    stations = pd.read_csv(DATA_DIR / "daily_stations.csv", parse_dates=["date"], index_col="date")
    om_path = DATA_DIR / "om" / area / f"{OM_FILE}_{area}.csv"
    if not om_path.exists():
        raise SystemExit(f"No file {om_path}. Run merge_daily.py first.")
    om = pd.read_csv(om_path, parse_dates=["date"], index_col="date")
    om = om.iloc[1:-1]   # first/last day can hold only some hours, so their sums are low
    om.columns = [c.replace(f"{OM}_", "om_", 1) for c in om.columns]
    return stations.join(om, how="left")   # keep station days only


# --- Event Detection ---
def mark_events(daily: pd.DataFrame) -> pd.Series:
    """Event number for each day (<NA> outside events). Consecutive snow days form one event;
    a gap of up to MAX_GAP_DAYS dry days between two snow days keeps the event going."""
    snow = daily["obs_snow_mm"].fillna(0) > 0
    day = pd.Series(np.arange(len(daily)), index=daily.index)
    last_snow = day.where(snow).ffill()
    next_snow = day.where(snow).bfill()
    gap = next_snow - last_snow - 1
    inside = snow | (gap <= MAX_GAP_DAYS)
    start = inside & ~inside.shift(1, fill_value=False)
    return start.cumsum().where(inside).astype("Int64")


# --- Features ---
def add_features(df: pd.DataFrame) -> pd.DataFrame:
    """Target and model inputs. Computed on the full daily table so shifts see real neighbours."""
    out = df.copy()
    out[TARGET] = out["obs_snwd_mm"] - out["obs_snwd_mm"].shift(1)

    out["om_swe_mm"] = (out["om_prcp_mm"] - out["om_rain_mm"]).clip(lower=0)
    out["om_rain_frac"] = (out["om_rain_mm"] / out["om_prcp_mm"]).where(out["om_prcp_mm"] > 0, 0.0)
    out.loc[out["om_prcp_mm"].isna(), "om_rain_frac"] = np.nan
    out["om_temp_range_c"] = out["om_temp_max_c"] - out["om_temp_min_c"]

    out["om_snowfall_prev_mm"] = out["om_snowfall_mm"].shift(1)
    out["om_snowfall_next_mm"] = out["om_snowfall_mm"].shift(-1)
    out["om_temp_mean_prev_c"] = out["om_temp_mean_c"].shift(1)

    out["snwd_start_mm"] = out["obs_snwd_mm"].shift(1)   # depth at the start of the day (yesterday's reading)

    angle = 2 * np.pi * out.index.day_of_year / 365.25
    out["season_sin"] = np.sin(angle)
    out["season_cos"] = np.cos(angle)

    out["event_id"] = mark_events(out)
    return out


def split_of(winter: pd.Series) -> pd.Series:
    """Split name per row; winters outside SPLITS (e.g. the current one) are 'other'."""
    lookup = {w: name for name, winters in SPLITS.items() for w in winters}
    return winter.map(lookup).fillna("other")


def build(area: str) -> pd.DataFrame:
    df = add_features(load_daily(area))
    df = df[df.index.month.isin(SEASON_MONTHS) & (df["winter"] >= FIRST_WINTER)]
    out = df[["winter"]].copy()
    out["split"] = split_of(df["winter"])
    out["usable"] = df[[TARGET] + FEATURES].notna().all(axis=1)
    out = out.join(df[[TARGET] + FEATURES + KEEP])
    out.index.name = "date"
    return out


# one place for the output file name
def features_path(area: str = DEFAULT_AREA) -> Path:
    """features.csv for the default (training) area, features_<area>.csv for any other."""
    name = "features.csv" if area == DEFAULT_AREA else f"features_{area}.csv"
    return DATA_DIR / name


# read through features_path
def load_features(area: str = DEFAULT_AREA) -> pd.DataFrame:
    """Read a saved features file (for the model scripts)."""
    return pd.read_csv(features_path(area), parse_dates=["date"], index_col="date",
                       dtype={"event_id": "Int64"})


def summary(df: pd.DataFrame) -> str:
    g = df.groupby("split", sort=False)
    t = pd.DataFrame({
        "winters": g["winter"].agg(lambda w: f"{w.min()}-{w.max()}"),
        "rows": g.size(),
        "usable": g["usable"].sum(),
        "events": g["event_id"].nunique(),
        "gain_days": g[TARGET].apply(lambda y: int((y > 0).sum())),
    })
    return t.to_string()


def main() -> None:
    p = argparse.ArgumentParser(description="Build the daily modeling table")
    p.add_argument("--area", default=DEFAULT_AREA, help=f"Open-Meteo area (default: {DEFAULT_AREA})")
    args = p.parse_args()

    df = build(args.area)
    path = features_path(args.area)
    df.round(3).to_csv(path)
    print(f"Saved -> {path} ({df.index.min().date()} -> {df.index.max().date()}, {len(df)} rows)")
    print(summary(df))
    if args.area != DEFAULT_AREA:
        print(f"Note: target is the Forecast Office station; use this table for prediction only.")


if __name__ == "__main__":
    main()