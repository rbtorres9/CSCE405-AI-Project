"""
Snowfall correction model: Open-Meteo inputs -> daily snowfall at the station (snow board).

Two parts, fit on usable train rows:
  1. classifier: does it snow today? (y_snow_mm > 0)                 -> p_snow
  2. regressor:  how much, on days it snows (fit on snow days only)  -> amount_mm
  prediction = p_snow x amount_mm   (expected snowfall, never negative)
  then x a scale fit on val event days (removes the storm under-prediction of p_snow x amount)

Model families (settings chosen on val, test scored once at the end):
  simple   logistic regression + ridge linear regression (standardised inputs)
  gbm      gradient boosting classifier + regressor (scikit-learn HistGradientBoosting)

Scored with evaluate.py next to the best baseline (om_raw).
Saves data/processed/reports/correction/metrics.csv, events.csv, settings.csv
and data/processed/predictions/correction_<family>.csv (input to the Kalman filter, step 4).

  python correction_model.py
"""
from itertools import product
from pathlib import Path

import pandas as pd
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor


from build_features import FEATURES, TARGET, load_features
from evaluate import event_totals, score, score_splits

REPORT_DIR = Path("data/processed/reports/correction")
PRED_DIR = Path("data/processed/predictions")


# --- Model families: settings grid and how to build the two parts ---
def simple_parts(C: float, alpha: float):
    clf = make_pipeline(StandardScaler(), LogisticRegression(C=C, max_iter=1000))
    reg = make_pipeline(StandardScaler(), Ridge(alpha=alpha))
    return clf, reg

# gradient boosting family
def gbm_parts(learning_rate: float, max_depth: int, min_samples_leaf: int):
    common = dict(learning_rate=learning_rate, max_depth=max_depth, min_samples_leaf=min_samples_leaf,
                  max_iter=200, early_stopping=False, random_state=0)
    return HistGradientBoostingClassifier(**common), HistGradientBoostingRegressor(**common)


# Changed: widened grids (best settings were at the edges)
FAMILIES = {
    "simple": (simple_parts, {"C": [0.01, 0.1, 1, 10], "alpha": [0.01, 0.1, 1, 10, 100]}),
    "gbm": (gbm_parts, {"learning_rate": [0.03, 0.1, 0.2], "max_depth": [2, 3, 4],
                        "min_samples_leaf": [5, 10, 20, 40]}),
}


# --- Fit and predict ---
def fit(parts, train: pd.DataFrame):
    clf, reg = parts
    t = train[train["usable"]]
    snow = t[TARGET] > 0
    clf.fit(t[FEATURES], snow)
    reg.fit(t.loc[snow, FEATURES], t.loc[snow, TARGET])
    return clf, reg


def predict(parts, df: pd.DataFrame) -> pd.DataFrame:
    """p_snow, amount_mm and pred_mm for every row with complete features (blank otherwise)."""
    clf, reg = parts
    out = pd.DataFrame(index=df.index, columns=["p_snow", "amount_mm", "pred_mm"], dtype=float)
    ok = df[FEATURES].notna().all(axis=1)
    X = df.loc[ok, FEATURES]
    out.loc[ok, "p_snow"] = clf.predict_proba(X)[:, 1]
    out.loc[ok, "amount_mm"] = reg.predict(X).clip(min=0)
    out["pred_mm"] = out["p_snow"] * out["amount_mm"]
    return out

# val-fitted scale for storm under-prediction
def fit_scale(pred: pd.Series, df: pd.DataFrame) -> float:
    """Least-squares factor k (pred x k ~ station snowfall) on usable val event days.
    p_snow x amount_mm shrinks big storms; k removes that average under-prediction."""
    v = df[(df["split"] == "val") & df["usable"] & df["event_id"].notna()]
    p, y = pred.reindex(v.index), v[TARGET]
    ok = p.notna()
    return float((p[ok] * y[ok]).sum() / (p[ok] ** 2).sum())



# --- Settings search on val ---
def val_score(m: dict) -> float:
    """Both headline metrics count equally."""
    return m["daily_mae_mm"] + m["event_mae_mm"]


def tune(build, grid: dict, df: pd.DataFrame):
    """Fit every setting on train, keep the one with the lowest val score."""
    train, val = df[df["split"] == "train"], df[df["split"] == "val"]
    rows = []
    for values in product(*grid.values()):
        settings = dict(zip(grid, values))
        parts = fit(build(**settings), train)
        m = score(val, predict(parts, val)["pred_mm"])
        rows.append({**settings, "val_daily_mae": m["daily_mae_mm"], "val_event_mae": m["event_mae_mm"],
                     "val_score": val_score(m)})
    table = pd.DataFrame(rows).sort_values("val_score")
    best = {k: v for k, v in min(rows, key=lambda r: r["val_score"]).items() if k in grid}
    return best, table


def main() -> None:
    df = load_features()
    train = df[df["split"] == "train"]

    preds = {"om_raw": df["om_snowfall_mm"]}   # best baseline, for comparison
    settings = {}
    PRED_DIR.mkdir(parents=True, exist_ok=True)
    for name, (build, grid) in FAMILIES.items():
        best, table = tune(build, grid, df)
        settings[name] = best
        print(f"{name}: best settings on val {best}")
        print(table.head(3).round(2).to_string(index=False), "\n")

        parts = fit(build(**best), train)
        p = predict(parts, df)
        scale = fit_scale(p["pred_mm"], df)
        p["pred_raw_mm"] = p["pred_mm"]
        p["pred_mm"] = p["pred_raw_mm"] * scale
        settings[name]["scale"] = round(scale, 3)
        print(f"{name}: val scale {scale:.3f}")
        p.join(df[["split", "event_id", TARGET]]).round(3).to_csv(PRED_DIR / f"correction_{name}.csv")
        preds[name] = p["pred_mm"]

    metrics = pd.concat({n: score_splits(df, p) for n, p in preds.items()}, names=["model", "split"])
    events = pd.concat({n: event_totals(df, p) for n, p in preds.items()}, names=["model", "event_id"])

    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    metrics.to_csv(REPORT_DIR / "metrics.csv", float_format="%.3f")
    events.to_csv(REPORT_DIR / "events.csv", float_format="%.1f")
    pd.DataFrame(settings).T.to_csv(REPORT_DIR / "settings.csv")

    with pd.option_context("display.width", 200, "display.max_columns", 20):
        print(metrics.astype(float).round(2))
    print(f"\nSaved -> {REPORT_DIR} and {PRED_DIR}")


if __name__ == "__main__":
    main()