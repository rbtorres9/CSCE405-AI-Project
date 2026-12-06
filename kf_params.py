"""
Fit the Kalman filter's depth model on the train winters and save the numbers for kalman_daily.py.

Daily depth model (mm); melt and settling apply only when snow is on the ground:
  depth_t = depth_{t-1} + A*snow_t - MELT*max(tmax_t, 0) - SETTLE_C - SETTLE_K*depth_{t-1} + w_t
  observed_t = depth_t + v_t
  w ~ N(0, Q)  process noise      v ~ N(0, R)  measurement noise

Output: data/processed/kf_params.json

  python kf_params.py
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from build_features import load_features

OUT = Path("data/processed/kf_params.json")
INCH_MM = 25.4                     # station depth is reported in whole inches
PRED_FILE = Path("data/processed/predictions/correction_gbm.csv")


def daily_steps(df: pd.DataFrame) -> pd.DataFrame:
    """Day-to-day depth changes, only between consecutive days with real readings."""
    d = df.copy()
    d["prev_mm"] = d["obs_snwd_mm"].shift(1)
    d["dd_mm"] = d["obs_snwd_mm"] - d["prev_mm"]
    consecutive = d.index.to_series().diff().dt.days.eq(1)
    real = ~d["obs_filled"].astype(bool) & ~d["obs_filled"].shift(1, fill_value=True).astype(bool)
    ok = consecutive & real & d[["dd_mm", "obs_snow_mm", "obs_tmax_c"]].notna().all(axis=1)
    active = (d["prev_mm"] > 0) | (d["obs_snow_mm"] > 0)   # skip bare-ground days (0 -> 0)
    return d[ok & active]


def design(d: pd.DataFrame) -> np.ndarray:
    """Columns match the model terms: snow, melt, settling constant, settling per mm of depth."""
    pack = (d["prev_mm"] > 0).astype(float)
    return np.column_stack([
        d["obs_snow_mm"],
        -d["obs_tmax_c"].clip(lower=0) * pack,
        -pack,
        -d["prev_mm"],
    ])


def fit(df: pd.DataFrame) -> dict:
    train = daily_steps(df[df["split"] == "train"])
    X, y = design(train), train["dd_mm"].to_numpy()
    (a, melt, settle_c, settle_k), *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ np.array([a, melt, settle_c, settle_k])

    # R: rounding to whole inches alone gives variance INCH^2 / 12
    r = INCH_MM ** 2 / 12
    # one-day residual = w_t + v_t - v_{t-1}, so its variance is about Q + 2R
    q = max(resid.var() - 2 * r, 1.0)

    # with model snowfall, the snow input error adds A^2 * var(snowfall error) on snow days
    q_pred = None
    if PRED_FILE.exists():
        p = pd.read_csv(PRED_FILE, parse_dates=["date"], index_col="date")
        val = p[(p["split"] == "val") & p["event_id"].notna()]
        err = (val["pred_mm"] - val["y_snow_mm"]).dropna()
        q_pred = q + a ** 2 * err.var()

    return {
        "A_snow_to_depth": round(a, 4),
        "MELT_mm_per_degC": round(melt, 3),
        "SETTLE_C_mm_per_day": round(settle_c, 3),
        "SETTLE_K_per_day": round(settle_k, 5),
        "Q_station_mm2": round(q, 1),
        "Q_model_snow_event_mm2": None if q_pred is None else round(q_pred, 1),
        "R_mm2": round(r, 1),
        "P0_mm2": round(r, 1),
        "fit_days": int(len(train)),
        "resid_std_mm": round(resid.std(), 2),
    }


def main() -> None:
    params = fit(load_features())
    OUT.write_text(json.dumps(params, indent=2))
    print(json.dumps(params, indent=2))
    print(f"Saved -> {OUT}")


if __name__ == "__main__":
    main()
