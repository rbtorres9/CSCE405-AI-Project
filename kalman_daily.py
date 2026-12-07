"""
Standard Kalman filter on daily snow depth (Module 10). Follows docs/kalman_handoff.md.

State: snow depth on undisturbed ground (mm), one step per day.
  predict: x = F*x + A*snow - [x > 0]*(MELT*max(tmax, 0) + SETTLE_C),  F = 1 - SETTLE_K if x > 0 else 1
           P = F*P*F + Q
  update:  station depth z (skipped when missing or airport-filled)
Inside each snowfall event, a second open-loop track starts from the filtered depth the day before the
event and only predicts (depth_open_mm). That track is what evaluate.kalman_gain scores.

Output: data/processed/predictions/kalman_<run>.csv

  python kalman_daily.py                      # station and gbm runs
  python kalman_daily.py --runs gbm_obsT      # snowfall from gbm, temperature from the station
"""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from build_features import load_features
from evaluate import kalman_gain, score_depth_splits, snow_gain

PARAMS_FILE = Path("data/processed/kf_params.json")
PRED_FILE = Path("data/processed/predictions/correction_gbm.csv")
OUT_DIR = Path("data/processed/predictions")
REPORT_DIR = Path("data/processed/reports/kalman")

RUNS = {                      # name: (snowfall column, temperature column, Q_model on predicted-snow days)
    "station": ("obs_snow_mm", "obs_tmax_c", False),
    "gbm": ("pred_mm", "om_temp_max_c", True),
    "gbm_obsT": ("pred_mm", "obs_tmax_c", True),
}
SNOW_DAY_MM = 2.5             # smallest snowfall a station reports (0.1 in); below it, use Q_station



def load_inputs() -> pd.DataFrame:
    """features.csv with the correction model's snowfall joined on."""
    pred = pd.read_csv(PRED_FILE, parse_dates=["date"], index_col="date")["pred_mm"]
    return load_features().join(pred)


def predict(x: float, P: float, snow: float, tmax: float, q: float, p: dict) -> tuple[float, float]:
    """One day forward. Melt and settling only when the prior estimate has snow on the ground."""
    pack = x > 0
    F = 1 - p["SETTLE_K_per_day"] if pack else 1.0
    u = p["A_snow_to_depth"] * snow
    if pack:
        u -= p["MELT_mm_per_degC"] * max(tmax, 0) + p["SETTLE_C_mm_per_day"]
    return max(F * x + u, 0.0), F * P * F + q


def update(x: float, P: float, z: float, r: float) -> tuple[float, float]:
    """Blend the prediction with the station reading, weighted by their variances."""
    K = P / (P + r)
    return max(x + K * (z - x), 0.0), (1 - K) * P


def run(df: pd.DataFrame, snow_col: str, temp_col: str, model_q: bool, p: dict) -> pd.DataFrame:
    out, counts = [], {"missing_snow": 0, "missing_temp": 0, "skipped_updates": 0}
    x, P = 0.0, p["P0_mm2"]
    prev_date, prev_event, open_x, open_P = None, pd.NA, np.nan, np.nan

    for date, r in df.iterrows():
        # season reset: first row, or a gap in dates (the table jumps from 31 May to 1 Oct)
        new_season = prev_date is None or (date - prev_date).days > 1
        if new_season:
            x, P = 0.0, p["P0_mm2"]
        base_x, base_P = x, P                       # yesterday's filtered depth, start of any event today

        snow, tmax = r[snow_col], r[temp_col]
        counts["missing_snow"] += pd.isna(snow)
        counts["missing_temp"] += pd.isna(tmax)
        snow = 0.0 if pd.isna(snow) else snow       # rule 3: missing input -> 0 (no snow, no melt)
        tmax = 0.0 if pd.isna(tmax) else tmax
        q = p["Q_model_snow_event_mm2"] if model_q and snow >= SNOW_DAY_MM else p["Q_station_mm2"]

        # filtered track
        x, P = predict(x, P, snow, tmax, q, p)
        prior_x = x
        z = r["obs_snwd_mm"]
        if pd.isna(z) or bool(r["obs_filled"]):
            counts["skipped_updates"] += 1
        else:
            x, P = update(x, P, z, p["R_mm2"])

        # open-loop track inside events
        event = r["event_id"]
        if pd.isna(event):
            open_x = np.nan
        else:
            if pd.isna(prev_event) or event != prev_event:          # event starts today
                open_x, open_P = (np.nan, np.nan) if new_season else (base_x, base_P)
            if not np.isnan(open_x):
                open_x, open_P = predict(open_x, open_P, snow, tmax, q, p)

        out.append((date, r["split"], event, prior_x, x, P, z, open_x))
        prev_date, prev_event = date, event

    cols = ["date", "split", "event_id", "depth_prior_mm", "depth_post_mm", "P_mm2", "obs_snwd_mm", "depth_open_mm"]
    k = pd.DataFrame(out, columns=cols).set_index("date")
    print("  " + ", ".join(f"{n}: {c}" for n, c in counts.items()))
    return k


def main() -> None:
    ap = argparse.ArgumentParser(description="Standard Kalman filter on daily snow depth")
    ap.add_argument("--runs", nargs="+", choices=list(RUNS), default=["station", "gbm"])
    args = ap.parse_args()

    p = json.loads(PARAMS_FILE.read_text())
    df = load_inputs()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name in args.runs:
        print(f"Run: {name}")
        k = run(df, *RUNS[name], p)
        path = OUT_DIR / f"kalman_{name}.csv"
        k.round(2).to_csv(path)
        print(f"  Saved -> {path}")
        metrics = score_depth_splits(df, kalman_gain(df, k))
        REPORT_DIR.mkdir(parents=True, exist_ok=True)
        metrics.round(3).to_csv(REPORT_DIR / f"metrics_{name}.csv")
        print(metrics.round(2).to_string())
    # save the A x snowfall baseline next to the Kalman runs
    print("Baseline: A x gbm snowfall (no melt or settling)")
    base = score_depth_splits(df, snow_gain(df, df["pred_mm"], p["A_snow_to_depth"]))
    base.round(3).to_csv(REPORT_DIR / "metrics_snow_gain_baseline.csv")
    print(base.round(2).to_string())


if __name__ == "__main__":
    main()
