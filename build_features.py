"""
Module 6 — Build the modeling table from the merged daily data.

Reads data/processed/daily_<area>.csv and writes data/processed/features_<area>.csv with:
  - the snowfall-correction model's target (station snowfall) and features (Open-Meteo archive only)
  - the snow-depth observation series for the Kalman filter
  - CoCoRaHS columns, kept only for testing
  - a train / val / test split by whole winters

  python build_features.py                # airport point (training)
  python build_features.py --area uaa     # same table with Open-Meteo inputs at another area
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd

DATA_DIR = Path("data/processed")

FIRST_WINTER = 2016                      # archive snowfall is ~3x too high before this
SEASON_MONTHS = [10, 11, 12, 1, 2, 3, 4, 5]
SPLITS = {                               # whole winters, so no storm is split across sets
    "train": range(2016, 2022),          # winters 2016-2021
    "val": range(2022, 2024),            # winters 2022-2023
    "test": range(2024, 2026),           # winters 2024-2025
}

TARGET = "y_snow_mm"
FEATURES = [
    "om_snowfall_mm", "om_prcp_mm", "om_rain_mm", "om_rain_frac",
    "om_temp_mean_c", "om_temp_min_c", "om_temp_max_c", "om_temp_range_c",
    "om_snow_hours",
    "om_snowfall_prev_mm", "om_snowfall_next_mm", "om_temp_mean_prev_c",
    "season_sin", "season_cos",
]
KEEP = ["obs_snwd_mm", "obs_snwd_change_mm", "obs_filled", "cc_snwd_mm", "cc_snow_mm"]


def build(daily: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(index=daily.index)
    out["winter"] = daily["winter"]

    # Target: what the station actually measured.
    out[TARGET] = daily["obs_snow_mm"]

    # Features: Open-Meteo archive only, because that is all the app has at prediction time.
    for col in ("snowfall_mm", "prcp_mm", "rain_mm", "temp_mean_c", "temp_min_c", "temp_max_c", "snow_hours"):
        out[f"om_{col}"] = daily[f"om_arch_{col}"]
    out["om_rain_frac"] = (out["om_rain_mm"] / out["om_prcp_mm"]).where(out["om_prcp_mm"] > 0, 0.0)
    out["om_temp_range_c"] = out["om_temp_max_c"] - out["om_temp_min_c"]

    # Neighbouring days: a storm's timing is often off by a few hours across midnight.
    out["om_snowfall_prev_mm"] = out["om_snowfall_mm"].shift(1)
    out["om_snowfall_next_mm"] = out["om_snowfall_mm"].shift(-1)
    out["om_temp_mean_prev_c"] = out["om_temp_mean_c"].shift(1)

    # Position in the snow year (1 Oct = 0) as a smooth cycle.
    # count days from 1 Oct of each winter's start year (leap-year safe) ---
    idx = out.index
    season_start = pd.to_datetime(pd.DataFrame({
        "year": idx.year - (idx.month < 10).astype(int),
        "month": 10, "day": 1}))
    day_of_season = (idx - pd.DatetimeIndex(season_start)).days
    out["season_sin"] = np.sin(2 * np.pi * day_of_season / 365)
    out["season_cos"] = np.cos(2 * np.pi * day_of_season / 365)

    # Kalman observations and held-out CoCoRaHS columns (never used as features).
    out["obs_snwd_mm"] = daily["obs_snwd_mm"]
    out["obs_snwd_change_mm"] = daily["obs_snwd_mm"].diff()
    out["obs_filled"] = daily["obs_filled"]
    out["cc_snwd_mm"] = daily["cc_snwd_mm"]
    out["cc_snow_mm"] = daily["cc_snow_mm"]

    out = out[out.index.month.isin(SEASON_MONTHS) & (out["winter"] >= FIRST_WINTER)].copy()

    out["split"] = "unused"              # e.g. the current, unfinished winter
    for name, winters in SPLITS.items():
        out.loc[out["winter"].isin(winters), "split"] = name
    out["usable"] = out[FEATURES + [TARGET]].notna().all(axis=1)

    return out[["winter", "split", "usable", TARGET] + FEATURES + KEEP]


def mae(pred: pd.Series, truth: pd.Series) -> float:
    return float((pred - truth).abs().mean())


def report(df: pd.DataFrame) -> None:
    ok = df[df["usable"]]
    print(f"\nRange: {df.index.min().date()} -> {df.index.max().date()} ({len(df)} days, {len(ok)} usable)")

    counts = ok.groupby("split").agg(days=(TARGET, "size"),
                                     snow_days=(TARGET, lambda s: int((s > 0).sum())),
                                     snowfall_cm=(TARGET, lambda s: round(s.sum() / 10)))
    print("\nRows per split:")
    print(counts.to_string())

    # Baselines the correction model has to beat (mean absolute error, mm per day).
    train = ok[ok["split"] == "train"]
    scale = train[TARGET].sum() / train["om_snowfall_mm"].sum()
    rows = []
    for name in SPLITS:
        part = ok[ok["split"] == name]
        snow = part[(part[TARGET] > 0) | (part["om_snowfall_mm"] > 0)]
        rows.append({
            "split": name,
            "raw_all": mae(part["om_snowfall_mm"], part[TARGET]),
            "scaled_all": mae(part["om_snowfall_mm"] * scale, part[TARGET]),
            "raw_snow_days": mae(snow["om_snowfall_mm"], snow[TARGET]),
            "scaled_snow_days": mae(snow["om_snowfall_mm"] * scale, snow[TARGET]),
            "false_alarm_%": 100 * ((part["om_snowfall_mm"] > 0) & (part[TARGET] == 0)).mean(),
            "missed_%": 100 * ((part["om_snowfall_mm"] == 0) & (part[TARGET] > 0)).mean(),
        })
    print(f"\nBaselines, MAE in mm/day (scaled = Open-Meteo x {scale:.2f}, fitted on train):")
    print(pd.DataFrame(rows).set_index("split").round(1).to_string())

    print("\nFeature correlation with the target (train):")
    print(train[FEATURES].corrwith(train[TARGET]).round(2).sort_values(ascending=False).to_string())


def main() -> None:
    p = argparse.ArgumentParser(description="Build the modeling table")
    p.add_argument("--area", default="airport", help="area key used by merge_daily.py (default: airport)")
    args = p.parse_args()

    src = DATA_DIR / f"daily_{args.area}.csv"
    if not src.exists():
        raise SystemExit(f"{src} not found. Run: python merge_daily.py --area {args.area}")
    daily = pd.read_csv(src, parse_dates=["date"]).set_index("date")
    if "om_arch_snowfall_mm" not in daily:
        raise SystemExit(f"{src} has no Open-Meteo archive columns. Run: python ingest_openmeteo.py --areas {args.area}")

    df = build(daily)
    out_path = DATA_DIR / f"features_{args.area}.csv"
    df.round(3).to_csv(out_path)
    report(df)
    print(f"\nSaved -> {out_path}")


if __name__ == "__main__":
    main()