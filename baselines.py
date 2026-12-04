"""
Baselines for daily station snowfall. Every later model has to beat these.

  zero       predicts no snowfall every day
  om_raw     Open-Meteo snowfall taken as station snowfall (om_snowfall_mm)
  om_scaled  k x om_snowfall_mm, with k fit on the train winters (least squares through 0)

Scored with evaluate.py (daily and per-event MAE, bias, 5 cm alert) on train, val and test.
Saves data/processed/reports/baselines/metrics.csv and events.csv.

  python baselines.py
"""
from pathlib import Path

import pandas as pd

from build_features import TARGET, load_features
from evaluate import event_totals, score_splits

REPORT_DIR = Path("data/processed/reports/baselines")


def fit_k(train: pd.DataFrame) -> float:
    """Least-squares slope through 0 of station snowfall on Open-Meteo snowfall (train, usable rows)."""
    t = train[train["usable"]]
    x, y = t["om_snowfall_mm"], t[TARGET]
    return float((x * y).sum() / (x * x).sum())


def main() -> None:
    df = load_features()
    k = fit_k(df[df["split"] == "train"])
    preds = {
        "zero": pd.Series(0.0, index=df.index),
        "om_raw": df["om_snowfall_mm"],
        "om_scaled": k * df["om_snowfall_mm"],
    }

    metrics = pd.concat({name: score_splits(df, p) for name, p in preds.items()}, names=["baseline", "split"])
    events = pd.concat({name: event_totals(df, p) for name, p in preds.items()}, names=["baseline", "event_id"])

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    metrics.to_csv(REPORT_DIR / "metrics.csv", float_format="%.3f")
    events.to_csv(REPORT_DIR / "events.csv", float_format="%.1f")

    show = metrics.astype(float).round(2)
    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(f"k (station snowfall per mm of Open-Meteo snowfall, fit on train) = {k:.3f}\n")
        print(show)
    print(f"\nSaved -> {REPORT_DIR}")


if __name__ == "__main__":
    main()