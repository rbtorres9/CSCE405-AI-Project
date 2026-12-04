"""
Shared scoring for every model (baselines, correction model, Kalman filter).

Two headline metrics, reported side by side:
  - daily:  MAE of daily snowfall on event days (days inside a snowfall event)
  - event:  MAE of total snowfall over each event (sum of the daily values)
plus bias for both, and the 5 cm alert scored per event (hits, misses, false alarms).

Only usable rows are scored, and an event is scored only if all its days are usable.

  from evaluate import score_splits
  table = score_splits(df, pred)   # one row per split
"""
import numpy as np
import pandas as pd

from build_features import TARGET

ALERT_MM = 50   # 5 cm snowfall alert threshold, applied to event totals
DRY_SNOW_MM = 10   # 1 cm: a dry-day prediction at or above this counts as a false snow day


def event_totals(df: pd.DataFrame, pred: pd.Series) -> pd.DataFrame:
    """One row per event: actual and predicted total snowfall. Events with unusable days are dropped."""
    d = df[df["event_id"].notna()].assign(pred=pred)
    g = d.groupby("event_id")
    t = pd.DataFrame({
        "split": g["split"].first(),
        "winter": g["winter"].first(),
        "start": g.apply(lambda e: e.index.min().date(), include_groups=False),
        "days": g.size(),
        "all_usable": g["usable"].all(),
        "actual_mm": g[TARGET].sum(),
        "pred_mm": g["pred"].sum(),
    })
    return t[t["all_usable"]].drop(columns="all_usable")


def score(df: pd.DataFrame, pred: pd.Series) -> dict:
    """Metrics for one set of rows (usually one split)."""
    use = df[df["usable"]]
    p = pred.reindex(use.index)
    ev_days = use["event_id"].notna()
    err_day = (p - use[TARGET])[ev_days]

    ev = event_totals(df, pred)
    err_ev = ev["pred_mm"] - ev["actual_mm"]
    actual_alert = ev["actual_mm"] >= ALERT_MM
    pred_alert = ev["pred_mm"] >= ALERT_MM
    hits = int((actual_alert & pred_alert).sum())
    misses = int((actual_alert & ~pred_alert).sum())
    false_alarms = int((~actual_alert & pred_alert).sum())
    # dry days (usable days outside every event; the station saw no snow)
    dry = ~ev_days
    err_all = p - use[TARGET]


    return {
        "event_days": int(ev_days.sum()),
        "daily_mae_mm": err_day.abs().mean(),
        "daily_bias_mm": err_day.mean(),
        "events": len(ev),
        "event_mae_mm": err_ev.abs().mean(),
        "event_bias_mm": err_ev.mean(),
        "alert_hits": hits,
        "alert_misses": misses,
        "alert_false": false_alarms,
        "alert_pod": hits / (hits + misses) if hits + misses else np.nan,   # share of 5 cm events caught
        "alert_far": false_alarms / (hits + false_alarms) if hits + false_alarms else np.nan,   # share of alerts that were wrong
        # dry-day and all-day metrics
        "dry_days": int(dry.sum()),
        "dry_mae_mm": err_all[dry].abs().mean(),                  # = mean predicted snowfall on dry days
        "dry_false_days": int((p[dry] >= DRY_SNOW_MM).sum()),     # dry days predicted >= 1 cm
        "all_bias_mm": err_all.mean(),                            # bias over every usable day
    }


def score_splits(df: pd.DataFrame, pred: pd.Series, splits=("train", "val", "test")) -> pd.DataFrame:
    """score() for each split, one row per split."""
    rows = {s: score(df[df["split"] == s], pred) for s in splits}
    return pd.DataFrame(rows).T