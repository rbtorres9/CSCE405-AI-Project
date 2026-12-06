"""
Module 12 — Season demo: replay winter 2026-27 with models that never saw it.

Two correction models, side by side:
  current   the gbm in the results tables: fit on winters 2016-21, settings and scale from 2022-23
  refit     same settings; scale fit on 2024-25 from a 2016-23 fit, then refit on every winter 2016-25
Both feed the same Kalman depth model (kf_params.json, fit on 2016-21).

Two replays of the season, from its first station snowfall to the last day with weather and depth:
  daily runs   as if forecast.py ran every morning: start from yesterday's station depth, predict 7 days,
               compare each day with the station. Persistence (depth stays the same) is the baseline.
  filtered     kalman_daily.run over the season with daily station updates; depth_prior is the
               one-day-ahead prediction before each update.

Weather is Open-Meteo historical forecast (om_fc, the training input): close to a 1-day-ahead forecast,
so longer leads look better here than a real 7-day forecast would.

Output: data/processed/reports/season_demo/ (season_daily.csv, season_runs.csv, metrics.csv, season_demo.png)

  python season_demo.py
"""
import io
import json
from contextlib import redirect_stdout
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates  # noqa: F401  (date axis format)
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

import correction_model as cm
from build_features import DEFAULT_AREA, FEATURES, TARGET, build
from kalman_daily import SNOW_DAY_MM, predict as kf_predict, run as kf_run

SEASON = 2026                      # winter label: Oct 2026 - May 2027
LEADS = 7
ALERT_MM = 50                      # 5 cm of new snow (depth), the SHOVEL flag
PARAMS_FILE = Path("data/processed/kf_params.json")
SETTINGS_FILE = Path("data/processed/reports/correction/settings.csv")
OUT_DIR = Path("data/processed/reports/season_demo")
COLORS = {"station": "#191919", "current": "#257de0", "refit": "#f47230", "persistence": "#9c9c9c"}


# --- Models ---
def gbm_parts():
    s = pd.read_csv(SETTINGS_FILE, index_col=0).loc["gbm"]
    build_fn, _ = cm.FAMILIES["gbm"]
    return build_fn(learning_rate=float(s["learning_rate"]), max_depth=int(s["max_depth"]),
                    min_samples_leaf=int(s["min_samples_leaf"])), float(s["scale"])


def ls_scale(pred: pd.Series, rows: pd.DataFrame) -> float:
    """Least-squares k (pred x k ~ station snowfall) on usable event days of `rows`."""
    v = rows[rows["usable"] & rows["event_id"].notna()]
    p, y = pred.reindex(v.index), v[TARGET]
    ok = p.notna()
    return float((p[ok] * y[ok]).sum() / (p[ok] ** 2).sum())


def predictions(df: pd.DataFrame) -> pd.DataFrame:
    """Daily snowfall (pred_mm) from both models for every row of df."""
    out = pd.DataFrame(index=df.index)
    split = df["split"]

    parts, scale = gbm_parts()                                     # current
    out["current"] = cm.predict(cm.fit(parts, df[split == "train"]), df)["pred_mm"] * scale

    early = df[split.isin(["train", "val"])]                       # refit, step 1: scale on 2024-25
    parts, _ = gbm_parts()
    p = cm.predict(cm.fit(parts, early), df)["pred_mm"]
    refit_scale = ls_scale(p, df[split == "test"])
    parts, _ = gbm_parts()                                         # step 2: refit on 2016-25
    out["refit"] = cm.predict(cm.fit(parts, df[split.isin(["train", "val", "test"])]), df)["pred_mm"] * refit_scale
    print(f"Scales: current {scale:.3f} (fit on 2022-23), refit {refit_scale:.3f} (fit on 2024-25)")
    return out


# --- Replays ---
def season_rows(df: pd.DataFrame) -> pd.DataFrame:
    """The season from its first station snowfall to the last day with both weather and station depth."""
    w = df[df["winter"] == SEASON]
    last = min(w["om_temp_max_c"].last_valid_index(), w["obs_snwd_mm"].last_valid_index())
    first = w.index[w["obs_snow_mm"].fillna(0) > 0].min()
    if pd.isna(first) or pd.isna(last):
        raise SystemExit(f"No snowfall or no weather yet for winter {SEASON}. Refresh the data first.")
    return w.loc[:last], first


def daily_runs(w: pd.DataFrame, first: pd.Timestamp, preds: pd.DataFrame, p: dict) -> pd.DataFrame:
    """Every morning from the first snowfall: 7 days forward from yesterday's station depth."""
    rows = []
    for issue in w.loc[first:].index:
        start = w["obs_snwd_mm"].get(issue - pd.Timedelta(days=1))
        if pd.isna(start):
            continue
        targets = w.loc[issue:].index[:LEADS]
        for model in ("current", "refit"):
            x, P = start, p["R_mm2"]
            for lead, t in enumerate(targets, 1):
                snow = preds.at[t, model]
                snow = 0.0 if pd.isna(snow) else snow
                tmax = w.at[t, "om_temp_max_c"]
                tmax = 0.0 if pd.isna(tmax) else tmax
                q = p["Q_model_snow_event_mm2"] if snow >= SNOW_DAY_MM else p["Q_station_mm2"]
                x, P = kf_predict(x, P, snow, tmax, q, p)
                rows.append((issue, lead, t, model, x, np.sqrt(P), w.at[t, "obs_snwd_mm"],
                             p["A_snow_to_depth"] * snow, w.at[t, "obs_snow_mm"]))
        for lead, t in enumerate(targets, 1):                     # persistence baseline
            rows.append((issue, lead, t, "persistence", start, np.nan, w.at[t, "obs_snwd_mm"], 0.0,
                         w.at[t, "obs_snow_mm"]))
    cols = ["issue_date", "lead_day", "target_date", "model", "pred_depth_mm", "sigma_mm", "obs_depth_mm",
            "pred_new_snow_mm", "obs_snow_mm"]
    return pd.DataFrame(rows, columns=cols)


def filtered_season(w: pd.DataFrame, preds: pd.DataFrame, p: dict) -> pd.DataFrame:
    out = w[["obs_snwd_mm", "obs_snow_mm", "om_snowfall_mm", "om_temp_max_c"]].copy()
    for model in ("current", "refit"):
        out[f"pred_snow_{model}_mm"] = preds[model]
        with redirect_stdout(io.StringIO()):                      # kf_run prints its counts
            k = kf_run(w.assign(pred_mm=preds[model]), "pred_mm", "om_temp_max_c", True, p)
        out[f"prior_{model}_mm"] = k["depth_prior_mm"]
        out[f"post_{model}_mm"] = k["depth_post_mm"]
        out[f"P_{model}_mm2"] = k["P_mm2"]
    return out


# --- Scores ---
def alert_counts(pred_mm: pd.Series, obs_mm: pd.Series) -> tuple[int, int, int]:
    """Per day: predicted new-snow depth >= 5 cm vs station snowfall x A >= 5 cm."""
    hit = int(((pred_mm >= ALERT_MM) & (obs_mm >= ALERT_MM)).sum())
    miss = int(((pred_mm < ALERT_MM) & (obs_mm >= ALERT_MM)).sum())
    false = int(((pred_mm >= ALERT_MM) & (obs_mm < ALERT_MM)).sum())
    return hit, miss, false


def score_runs(runs: pd.DataFrame, a: float) -> pd.DataFrame:
    r = runs.dropna(subset=["obs_depth_mm"]).assign(err=lambda d: d["pred_depth_mm"] - d["obs_depth_mm"])
    t = r.groupby(["model", "lead_day"])["err"].agg(mae_mm=lambda e: e.abs().mean(), bias_mm="mean", n="size")
    return t.unstack("model").swaplevel(axis=1).sort_index(axis=1)


def summary(runs: pd.DataFrame, season: pd.DataFrame, a: float) -> pd.DataFrame:
    rows = {}
    r = runs.dropna(subset=["obs_depth_mm"])
    for model in ("current", "refit", "persistence"):
        m = r[r["model"] == model]
        err = m["pred_depth_mm"] - m["obs_depth_mm"]
        row = {"runs_mae_lead1_mm": err[m["lead_day"] == 1].abs().mean(),
               "runs_mae_lead7_mm": err[m["lead_day"] == LEADS].abs().mean(),
               "runs_mae_all_mm": err.abs().mean(), "runs_bias_all_mm": err.mean()}
        if model != "persistence":
            one = m[m["lead_day"] == 1]
            row["alert_hits"], row["alert_misses"], row["alert_false"] = alert_counts(
                one["pred_new_snow_mm"], one["obs_snow_mm"] * a)
            s = season.dropna(subset=["obs_snwd_mm"])
            prior_err = s[f"prior_{model}_mm"] - s["obs_snwd_mm"]
            row["filtered_prior_mae_mm"] = prior_err.abs().mean()
            row["season_snow_pred_mm"] = season[f"pred_snow_{model}_mm"].sum()
        rows[model] = row
    t = pd.DataFrame(rows).T
    t.loc["station", "season_snow_pred_mm"] = season["obs_snow_mm"].sum()
    return t


# --- Chart ---
def chart(season: pd.DataFrame, lead_table: pd.DataFrame, first: pd.Timestamp, path: Path) -> None:
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 8), gridspec_kw={"height_ratios": [3, 2]})
    for ax in (ax1, ax2):
        ax.spines[["top", "right"]].set_visible(False)
        ax.grid(axis="y", color="#e5e5e5", linewidth=0.8)
        ax.set_axisbelow(True)

    s = season.loc[first - pd.Timedelta(days=3):] / 10            # mm -> cm
    for model in ("current", "refit"):
        sd = np.sqrt(season.loc[s.index, f"P_{model}_mm2"]) / 10
        ax1.fill_between(s.index, s[f"prior_{model}_mm"] - sd, s[f"prior_{model}_mm"] + sd,
                         color=COLORS[model], alpha=0.12, linewidth=0)
        ax1.plot(s.index, s[f"prior_{model}_mm"], color=COLORS[model], linewidth=2,
                 label=f"{model} model, 1-day-ahead depth (±1σ)")
    ax1.plot(s.index, s["obs_snwd_mm"], color=COLORS["station"], linewidth=2, drawstyle="steps-mid",
             label="station depth (Forecast Office)")
    ax1.set_ylabel("snow depth (cm)")
    ax1.set_title(f"Winter {SEASON}-{(SEASON + 1) % 100:02d} replay: models trained on earlier winters only",
                  loc="left", fontsize=12)
    ax1.legend(frameon=False, loc="upper left", fontsize=9)
    ax1.set_ylim(bottom=0)
    ax1.xaxis.set_major_formatter(matplotlib.dates.DateFormatter("%d %b"))

    leads = lead_table.index
    for model in ("current", "refit", "persistence"):
        ax2.plot(leads, lead_table[(model, "mae_mm")] / 10, color=COLORS[model], linewidth=2, marker="o",
                 markersize=6, label=model)
        ax2.annotate(model, (leads[-1], lead_table[(model, "mae_mm")].iloc[-1] / 10), xytext=(6, 0),
                     textcoords="offset points", va="center", fontsize=9, color="#191919")
    ax2.set_xlabel("days ahead (daily 7-day runs, days with snow on the ground)")
    ax2.set_ylabel("depth error, MAE (cm)")
    ax2.set_xticks(leads)
    ax2.set_ylim(bottom=0)
    ax2.legend(frameon=False, loc="upper left", fontsize=9)
    fig.text(0.01, 0.005, "Weather: Open-Meteo historical forecast (about 1 day ahead), so longer leads "
             "look better than a real 7-day forecast.", fontsize=8, color="#666666")
    fig.tight_layout(rect=(0, 0.02, 1, 1))
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main() -> None:
    df = build(DEFAULT_AREA)                                      # fresh from the processed files
    p = json.loads(PARAMS_FILE.read_text())
    a = p["A_snow_to_depth"]
    preds = predictions(df)
    w, first = season_rows(df)
    print(f"Season {SEASON}: {w.index.min():%d %b} - {w.index.max():%d %b %Y}, first station snowfall {first:%d %b}, "
          f"{int((w['obs_snow_mm'] > 0).sum())} snow days, {w['obs_snow_mm'].sum() / 10:.1f} cm station snowfall")

    runs = daily_runs(w, first, preds.loc[w.index], p)
    season = filtered_season(w, preds.loc[w.index], p)
    lead_table = score_runs(runs, a)
    covered = runs[runs["obs_depth_mm"] > 0]                      # bare-ground days are easy (0 -> 0)
    lead_snow = score_runs(covered, a)
    metrics = summary(runs, season, a)

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    season.round(2).to_csv(OUT_DIR / "season_daily.csv")
    runs.round({c: 2 for c in runs.columns if c.endswith("_mm")}).to_csv(OUT_DIR / "season_runs.csv", index=False)
    metrics.round(2).to_csv(OUT_DIR / "metrics.csv")
    lead_table.round(2).to_csv(OUT_DIR / "metrics_by_lead.csv")
    lead_snow.round(2).to_csv(OUT_DIR / "metrics_by_lead_snow_on_ground.csv")
    chart(season, lead_snow, first, OUT_DIR / "season_demo.png")

    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print("\nDepth MAE by days ahead (mm), all days | days with snow on the ground:")
        both = pd.concat({"all days": lead_table.xs("mae_mm", axis=1, level=1),
                          "snow on ground": lead_snow.xs("mae_mm", axis=1, level=1)}, axis=1)
        print(both.round(1).to_string())
        print("\nSummary (mm; alerts = next-day SHOVEL vs station >= 5 cm new snow):")
        print(metrics.round(1).to_string())
    print(f"\nSaved -> {OUT_DIR}")


if __name__ == "__main__":
    main()
