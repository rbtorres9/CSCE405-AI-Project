# Changelog — 2026-12-06 session: Kalman filter prep

Snow depth prediction app (Anchorage) — private-area file naming, fitting the Kalman filter's depth model,
agreeing the filter contract with the teammate building `kalman_daily.py`, and adding depth-gain scoring.

Scope: `ingest_openmeteo/openmeteo_common.py`, `.gitignore`, new `kf_params.py`, `evaluate.py`, new
`docs/kalman_handoff.md`, and the docs. The correction model and everything upstream of it are unchanged.
Items discussed but not applied are listed under [Pending](#pending).

---

## Summary

- **Private-area data files now carry `_private`** in their names (`live_forecast_my_yard_private_hourly.csv`),
  and `data/**/*_private*` is gitignored. The old untagged yard file was removed from the repo.
- **`kf_params.py` fits the filter's depth model** on the train winters: snowfall-to-depth factor A = 0.91
  (replacing the raw-data ~0.84), melt 3.5 mm/°C, settling 0.6 mm + 1.5% of depth per day, plus Q and R.
  Output: `data/processed/kf_params.json`.
- **Filter contract agreed** in `docs/kalman_handoff.md`: inputs, model, seven rules, three runs, output columns.
- **`evaluate.py` scores depth gain** (`score_depth`, `score_depth_splits`): open-loop gain per event and per
  day, plus the 5 cm alert, with A × snowfall as the baseline.
- **Split of work:** teammate writes `kalman_daily.py`; this side owns `kf_params.py` and depth scoring.

---

## Why

| Decision | Reason |
|---|---|
| Tag private files by name, not by folder | All three Open-Meteo ingests and `merge_daily.py` name files from the area key, so one change in `select_areas()` tags every output, raw and processed |
| Fit all depth terms together | Snow days also settle. The plain depth-change / snowfall ratio on snow days is only 0.64; fitted jointly with settling and melt, A = 0.91 |
| R from inch rounding | Station depth is reported in whole inches; rounding alone gives variance 25.4² / 12 = 54 mm² |
| Q = residual variance − 2R | A one-day residual is w_t + v_t − v_{t−1}, so its variance ≈ Q + 2R |
| Model-snowfall Q from **val** errors | `gbm` train error is near zero (overfit); train errors would make the filter overconfident |
| Open loop as the headline metric | At a yard there is no depth gauge. Daily updates read the answer every day, so they're kept only as a reference |
| Depth change (not A × snowfall) as the target gain | It's what a ruler shows; A × snowfall becomes the baseline the filter must beat |

---

## Changed

### `ingest_openmeteo/openmeteo_common.py`

| Item | Before | After |
|---|---|---|
| `select_areas()` with `--private` | Keys returned as stored (`my_yard`) | Keys get `_private` appended (`my_yard_private`) after the `--areas` filter; keys already ending in `_private` are left alone |

`--areas my_yard` still works because the suffix is added after filtering. `merge_daily.py` needs no change: it
reads the area from the file name, so processed files become `om/my_yard_private/daily_om_*_my_yard_private.csv`.

### `.gitignore`

Added `data/**/*_private*` under the personal-config block. Scoped to `data/` so no code file is hidden by accident.

---

## Added

### `kf_params.py` (Module 9)

Daily depth model (mm); melt and settling only with snow on the ground:

    depth_t = depth_{t-1} + A·snow_t − MELT·max(tmax_t, 0) − SETTLE_C − SETTLE_K·depth_{t-1} + w_t
    observed_t = depth_t + v_t

| Function | Role |
|---|---|
| `daily_steps` | Day-to-day depth changes between consecutive days with real readings (no airport fill); bare-ground 0 → 0 days skipped |
| `design` | One column per model term, signed so coefficients come out positive; melt and settling × `pack` |
| `fit` | Least squares on train; R from inch rounding; Q = resid var − 2R; Q_model = Q + A² · var(gbm val error on event days) |

### `docs/kalman_handoff.md`

The contract for `kalman_daily.py`:

1. Daily steps, mm.
2. Reset every 1 Oct: depth 0, P = P0.
3. Missing `pred_mm` or `om_temp_max_c` → 0 (days counted). Missing or airport-filled depth → predict only.
4. Melt and settling gated on the prior estimate > 0; state clipped at 0, P unchanged.
5. Q_model on days with `pred_mm` > 0 (run 2), Q_station otherwise; R = 54 mm².
6. Open loop inside events from the filtered depth the day before (`depth_open_mm`).
7. Runs: `kalman_station.csv` (station snowfall + station tmax), `kalman_gbm.csv` (`pred_mm` + Open-Meteo
   tmax), optional `kalman_gbm_obsT.csv` (`pred_mm` + station tmax, to separate snowfall from temperature error).

Output columns: `date, split, event_id, depth_prior_mm, depth_post_mm, P_mm2, obs_snwd_mm, depth_open_mm`.

### `evaluate.py`: depth-gain scoring

| Function | Role |
|---|---|
| `event_base` | Value on the day before each event starts (NaN if that day isn't in the table) |
| `observed_gain` | Station depth on each event day − depth the day before the event; airport-filled days masked |
| `kalman_gain` | `depth_open_mm` − filtered depth (`depth_post_mm`) the day before the event |
| `snow_gain` | Baseline: A × snowfall summed since the event started |
| `score_depth` | Daily and event gain MAE and bias, 5 cm alert on event gain; an event is scored only if every day has both gains |
| `score_depth_splits` | `score_depth` per split |

---

## Removed

- `data/raw/openmeteo/live_forecast/live_forecast_my_yard_hourly.csv` from the repo (`git rm --cached`),
  rewritten locally as `live_forecast_my_yard_private_hourly.csv`. Commit `cf4a23d` on main.

---

## Results

### Fitted depth model (`kf_params.json`, train winters, 934 days)

| Parameter | Value | Raw-data starting value |
|---|---|---|
| A (snowfall → depth) | 0.9135 | ~0.84 |
| Melt | 3.47 mm/°C above 0 | ~4 |
| Settling | 0.577 mm + 1.545% of depth per day | ~6 mm/day (≈ 6.8 on a 400 mm pack) |
| Q station / Q model-snow days | 189.7 / 1468.2 mm² | — |
| R, P0 | 53.8 mm² | — |
| Residual std | 17.2 mm | — |

Model-snowfall days are about 2.8× noisier (std) than station-snowfall days.

### Scoring check (stand-in, not the real filter)

The depth model run open loop with station inputs from the observed depth before each event, scored with
`score_depth_splits`. It only shows the scoring works and the scale to expect.

| Daily gain MAE (mm) | train | val | test |
|---|---|---|---|
| Depth model, open loop (station inputs) | 27.3 | 48.0 | 35.5 |
| A × station snowfall | 47.8 | 74.6 | 48.2 |
| A × `gbm` snowfall | 46.7 | 53.8 | 63.0 |

Including settling and melt already beats scaling snowfall, which supports using the filter.

---

## Data findings

| Finding | Evidence | Decision |
|---|---|---|
| Depth is 0 at every season edge | 0 mm on every 1 Oct and 31 May | Reset on 1 Oct is exact |
| `pred_mm` gaps only in early train | 92 train days (winter 2016, before `om_fc` starts); 0 in val/test | Use 0 snowfall; headline results unaffected |
| Few depth gaps | 9 missing, 2 airport-filled of 2,487 days | Predict only on those days |
| Most events start on an existing pack | 77% of 194 events; median 2 days, max 20 | Gain must include settling of the old pack, which is the filter's job |
| Raw snow-day ratio understates A | 0.64 alone vs 0.91 fitted with settling | Use the joint fit |

---

## Docs updated

- `README.md`: intro factor (0.91), file tree (`kf_params.py`, Module 9), run order, fitted values under
  "Starting values", modeling decisions (factor, Q switching, Kalman evaluation), roadmap.
- `docs/build_guide.md`: factor on line 234, new Checkpoint 13 (Kalman parameters and handoff), Next is now
  Checkpoint 14, run order.
- `docs/FAQ_Glossary.md`: factor in the inputs table, FAQ 9 (double counting), the prediction step, and the
  glossary entry (0.91 fitted; 0.84 from raw data).
- Left as is: 0.84 where it means the one-day snowfall-shift **correlation** (README findings, FAQ 91,
  `analyze_raw.py`) and in older changelogs.

---

## Pending

### Not applied yet
- **On main:** `openmeteo_common.py` (`_private` tagging) is uncommitted and goes on the new branch with the
  rest. Until it's merged, a `--private` run on main writes untagged names that the ignore rule won't catch.
- **Line endings:** edited files are CRLF while the repo stores LF, so `git diff` shows whole-file changes.
  Set `git config core.autocrlf true` and `git add --renormalize .` before committing.
- **`evaluate.py` docstring** still describes snowfall scoring only; add a line on the depth-gain functions.
- Carried from 12-03: `gbm` overfitting (`max_iter` grid), `val_score` ignoring dry days, season-edge events.

### Next work
- **`kalman_daily.py`** (teammate): runs 1, 2 and optional 2b per `docs/kalman_handoff.md`.
- **Scoring the runs:** `score_depth_splits(df, kalman_gain(df, k))` for each run, against the `snow_gain`
  baselines; save under `data/processed/reports/kalman/`.
- Unscented Kalman filter comparison if time allows; Previous Runs and shovel-window advisory are future work.