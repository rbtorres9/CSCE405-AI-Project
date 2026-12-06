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


# depth-gain scoring for the Kalman filter runs

def event_base(level: pd.Series, ev: pd.Series) -> pd.Series:
    """Value of `level` on the day before each event starts (NaN if that day has no value)."""
    starts = ev.reset_index().groupby("event_id")["date"].min()
    before = level.reindex(starts - pd.Timedelta(days=1)).to_numpy()
    return pd.Series(before, index=starts.index)


def observed_gain(df: pd.DataFrame) -> pd.Series:
    """Observed depth gain on each event day, counted from the day before the event."""
    ev = df["event_id"].dropna()
    obs = df["obs_snwd_mm"].where(~df["obs_filled"].astype(bool))   # airport-filled days don't count
    return obs.reindex(ev.index) - ev.map(event_base(obs, ev))


def kalman_gain(df: pd.DataFrame, k: pd.DataFrame) -> pd.Series:
    """Predicted gain from the open-loop track: depth_open_mm minus the filtered depth the day before."""
    ev = df["event_id"].dropna()
    return k["depth_open_mm"].reindex(ev.index) - ev.map(event_base(k["depth_post_mm"], ev))


def snow_gain(df: pd.DataFrame, snow_mm: pd.Series, a: float) -> pd.Series:
    """Baseline: A x snowfall summed since the event started (no settling, no melt)."""
    ev = df["event_id"].dropna()
    return (a * snow_mm.reindex(ev.index).fillna(0)).groupby(ev).cumsum()


def score_depth(df: pd.DataFrame, gain_pred: pd.Series) -> dict:
    """Depth-gain metrics for one set of rows. An event is scored only if every day has both gains."""
    ev = df["event_id"].dropna()
    t = pd.DataFrame({"event_id": ev, "obs": observed_gain(df), "pred": gain_pred.reindex(ev.index)})
    complete = t.groupby("event_id")[["obs", "pred"]].transform(lambda c: c.notna().all()).all(axis=1)
    t = t[complete]
    end = t.groupby("event_id").tail(1)          # last event day = total gain over the event
    err_day, err_ev = t["pred"] - t["obs"], end["pred"] - end["obs"]
    hit = ((end["obs"] >= ALERT_MM) & (end["pred"] >= ALERT_MM)).sum()
    miss = ((end["obs"] >= ALERT_MM) & (end["pred"] < ALERT_MM)).sum()
    false = ((end["obs"] < ALERT_MM) & (end["pred"] >= ALERT_MM)).sum()
    return {
        "event_days": len(t),
        "daily_gain_mae_mm": err_day.abs().mean(),
        "daily_gain_bias_mm": err_day.mean(),
        "events": len(end),
        "event_gain_mae_mm": err_ev.abs().mean(),
        "event_gain_bias_mm": err_ev.mean(),
        "alert_hits": int(hit),
        "alert_misses": int(miss),
        "alert_false": int(false),
        "alert_pod": hit / (hit + miss) if hit + miss else np.nan,
        "alert_far": false / (hit + false) if hit + false else np.nan,
    }


def score_depth_splits(df: pd.DataFrame, gain_pred: pd.Series, splits=("train", "val", "test")) -> pd.DataFrame:
    """score_depth() for each split, one row per split."""
    return pd.DataFrame({s: score_depth(df[df["split"] == s], gain_pred) for s in splits}).T
