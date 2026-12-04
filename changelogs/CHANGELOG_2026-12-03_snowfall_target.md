# Changelog — 2026-12-03 session: snowfall target

Snow depth prediction app (Anchorage) — switching the correction model's target from daily depth change to
daily station snowfall, and adding dry-day scoring.

Scope: `build_features.py`, `correction_model.py`, `baselines.py`, `evaluate.py`, and the docs.
`merge_daily.py` and everything upstream are unchanged. Items discussed but not applied are listed under
[Pending](#pending).

---

## Summary

- The correction model's **target is now daily station snowfall** (`y_snow_mm`, a copy of `obs_snow_mm`),
  replacing daily depth change (`y_gain_mm`). Depth is left to the Kalman filter.
- **`snwd_start_mm` removed** from the features. The 15 remaining features are all Open-Meteo.
- The two-part model now asks **"does it snow today, and how much"** (`p_snow`, was `p_rise`).
- **Settings grids widened** once, because the first winners sat at the grid edges. `gbm` (learning rate 0.2,
  depth 3, leaf 5) is chosen on val and carried forward.
- **`evaluate.py` reports dry-day metrics** (`dry_days`, `dry_mae_mm`, `dry_false_days`) and the bias over all
  usable days (`all_bias_mm`). They are reported only; tuning is unchanged.
- **Result:** on test, `gbm` cuts error vs `om_raw` by about 18% daily and 22% per event, and both models roughly
  halve the dry days with false snow.

---

## Why

| Reason | Evidence |
|---|---|
| The shovel question is about new snow on a cleared surface. A snow board is cleared after each reading, so station snowfall is in effect a small shoveled driveway | — |
| Depth change = new snow − settling of the old pack, which a cleared surface doesn't have, so it understates what gets shoveled | Usable train days: 268 with station snowfall, only 132 with a depth rise. The 136 snow days without a rise were mostly light snow (median 8 mm, 86% ≤ 25 mm), hidden by inch rounding and settling |
| Cleaner label, twice the positive examples for the classifier | 268 vs 132 positive train days |
| Depth gain on snow days is already net of settling, so a Kalman filter that adds it and then subtracts settling would subtract settling twice | — |
| Shoveling or piling doesn't contaminate the target: stations measure on undisturbed ground | 0 depth rises without station snowfall in the usable train days |
| Pack depth doesn't drive snowfall, and `snwd_start_mm` tied the model to the Kalman state at prediction time | — |

The project had a snowfall target before the depth-change target, so this switches it back, now with the
reasons above recorded.

---

## Changed

### `build_features.py`

| Item | Before | After |
|---|---|---|
| Docstring | "snow-depth-increase model"; target = depth change | "snowfall correction model"; target = station snowfall |
| `TARGET` | `"y_gain_mm"` | `"y_snow_mm"` |
| Target value (`add_features`) | `obs_snwd_mm − obs_snwd_mm.shift(1)` | `obs_snow_mm` |
| `FEATURES` | 16 columns incl. `snwd_start_mm` | 15 columns, Open-Meteo only |
| `add_features` | computed `snwd_start_mm` | line removed |
| `summary()` column | `gain_days` | `snow_days` |

`KEEP` is unchanged; `obs_snow_mm` stays in it for `mark_events` and the Kalman validation run, which is why
the target gets its own column name.

### `correction_model.py`

| Item | Before | After |
|---|---|---|
| Docstring | depth gain; "does the depth rise today?" | station snowfall; "does it snow today?" |
| `fit()` label | `rise = t[TARGET] > 0` | `snow = t[TARGET] > 0` |
| `predict()` columns | `p_rise`, `amount_mm`, `pred_mm` | `p_snow`, `amount_mm`, `pred_mm` |
| `simple` grid | `C` 0.01–10 · `alpha` 1, 10, 100, 300, 1000 | `C` 0.01–10 · `alpha` 0.01, 0.1, 1, 10, 100 |
| `gbm` grid | `learning_rate` 0.01, 0.03, 0.1 · `max_depth` 1, 2, 3 · `min_samples_leaf` 3, 5, 10, 20 | `learning_rate` 0.03, 0.1, 0.2 · `max_depth` 2, 3, 4 · `min_samples_leaf` 5, 10, 20, 40 |

Both grids still have 20 and 36 combinations. `val_score` (daily MAE + event MAE) is unchanged.

### `baselines.py`

Docstring, `fit_k` docstring and the printed k label now say snowfall instead of depth gain. Logic unchanged.

### `evaluate.py`

Docstrings now say snowfall instead of depth change. The `event_totals` signature keeps `pred: pd.Series`.

---

## Added

### `evaluate.py`: dry-day and all-day metrics

| Item | Meaning |
|---|---|
| `DRY_SNOW_MM = 10` | A dry-day prediction ≥ 1 cm counts as a false snow day |
| `dry_days` | Usable days outside every event (the station saw no snow) |
| `dry_mae_mm` | Error on dry days; the target is 0 there, so this is the mean predicted snowfall |
| `dry_false_days` | Dry days predicted ≥ `DRY_SNOW_MM` |
| `all_bias_mm` | Bias over every usable day |

Every day with station snowfall is inside an event, so every dry day has a target of 0. The new keys appear
as extra columns in `reports/baselines/metrics.csv` and `reports/correction/metrics.csv`.

---

## Removed

- `y_gain_mm` (target), `snwd_start_mm` (feature), `p_rise` (prediction column), `gain_days` (summary column).

**Compatibility:** `features.csv` and `predictions/correction_<family>.csv` changed columns
(`y_gain_mm` → `y_snow_mm`, `p_rise` → `p_snow`, no `snwd_start_mm`). Anything reading the old names needs
updating. Metrics from before this change measured depth change and aren't comparable with the new ones.

---

## Results

### Modeling table

| Split | Winters | Rows | Usable | Events | Snow days | Total snowfall |
|---|---|---|---|---|---|---|
| `train` | 2016–2021 | 1,459 | 1,367 | 117 | 283 | 1,155 cm |
| `val` | 2022–2023 | 487 | 487 | 42 | 118 | 607 cm |
| `test` | 2024–2025 | 486 | 486 | 32 | 72 | 349 cm |
| `other` | 2026 | 55 | 46 | 3 | 4 | 16 cm |

### Settings search

| Family | First grid winner | Widened grid winner | Val score (daily + event MAE) |
|---|---|---|---|
| `simple` | C 0.1, α 1 (α at edge) | C 0.1, α 0.1 (inside) | 85.41 → 85.32 |
| `gbm` | lr 0.1, depth 3, leaf 5 (lr, depth at edge) | lr 0.2, depth 3, leaf 5 (lr at edge) | 82.52 → 81.23 |

`gbm`'s learning rate is at the top of the widened grid again, but the gain over 0.1 is daily MAE 25.58 →
25.59 and event MAE 56.94 → 55.64 over 42 val events, which is within noise. The search stops there.

### Models

| Model | Val daily / event MAE | Test daily / event MAE | Test hits / misses / false | Test dry MAE / false days | Test all-day bias |
|---|---|---|---|---|---|
| `zero` | 45.3 / 144.5 | 44.2 / 109.2 | 0 / 12 / 0 | 0.00 / 0 | −7.2 |
| `om_raw` | 27.5 / 66.6 | 27.5 / 58.5 | 10 / 2 / 2 | 1.61 / 20 | −1.8 |
| `om_scaled` (k = 1.108) | 26.8 / 60.2 | 26.2 / 54.7 | 10 / 2 / 3 | 1.78 / 25 | −1.2 |
| `simple` | 26.4 / 58.9 | 23.9 / 52.6 | 11 / 1 / 2 | 0.92 / 8 | −1.4 |
| **`gbm`** | **25.6 / 55.6** | **22.6 / 45.6** | 11 / 1 / 1 | 0.88 / 11 | −1.2 |

- `gbm` is chosen on val (81.2 vs `simple` 85.3). Test confirms both models beat both baselines.
- Alert differences are one event (12 test events reach 5 cm).
- `gbm` overfits the training winters: train daily MAE 2.8 mm, event MAE 4.4 mm, POD 1.00.

---

## Data findings

| Finding | Evidence | Decision |
|---|---|---|
| Open-Meteo under-counts station snowfall by about 10% on the train winters | Least-squares scale k = 1.108 | `om_scaled` is the strongest baseline; it also scales up false alarms (25 dry false days on test) |
| Event-day bias is a selection effect | Test `gbm`: −11.6 mm on event days, −1.2 mm over all days; `om_raw` −19.2 vs −1.8 | Report `all_bias_mm`; read event-day bias as a property of the subset, not the real under-count |
| The correction models cut false snow days | Test dry days ≥ 1 cm: `om_raw` 20, `simple` 8, `gbm` 11 | Dry-day metrics added so this shows in the reports |
| Station depth isn't disturbed by shoveling | 0 depth rises without snowfall in usable train days | Station target is clean; yard spot checks must use an undisturbed spot |

---

## Concepts clarified

- **Two kinds of depth:** total pack depth (Kalman state) vs new snow since last cleared (the shovel
  decision). Station snowfall measures the second.
- **Snow → depth** is now the Kalman filter's job: corrected snowfall × the snowfall-to-depth factor (~0.84),
  then settling and melt, applied once.
- **The 5 cm alert** now means "about 5 cm of new snow to shovel" per event.
- Supersedes the "Model input vs target" note in `CHANGELOG_2026-12-03.md`, which described the target as
  daily depth change.

---

## Docs updated

- `README.md`: intro, Module 6/7/8, schemas (`features.csv`, predictions), findings, model results, modeling
  decisions, roadmap. Also removed a duplicated "Historical forecast = archive" findings row.
- `docs/build_guide.md`: scope, Checkpoints 9–11 updated, new Checkpoint 12 (this switch), Next is now 13,
  "Dropped along the way" adds the depth target and `snwd_start_mm`.
- `docs/code_docs.md`: `build_features.py`, `evaluate.py`, `baselines.py`, `correction_model.py` sections,
  line numbers, results; the scoring-gap limitation is replaced by "Reading the metrics".
- `docs/FAQ_Glossary.md`: questions 1, 4, 5, 7, 9–13, 15–17 updated; new question 22 (event-day bias);
  glossary rows added (`y_snow_mm`, dry day, `dry_false_days`, snow board, selection effect) and old ones
  marked as former.

---

## Pending

### Not applied yet
- **`val_score`** still ignores dry days. Adding `dry_mae_mm` would let tuning weigh false snow days.
- **`gbm` overfitting:** add `max_iter` (e.g. 50, 100, 200) to the grid to try a less memorizing model.
- **Season-edge events:** an event crossing 30 Sep → 1 Oct or 31 May → 1 Jun is cut short (one case,
  2026-10-01, split `other`, not scored).

### Next work
- **`kf_params.py`:** fit the snowfall-to-depth factor (~0.84), settling and melt on train winters.
- **`kalman_daily.py`:** standard Kalman filter on daily depth, first with station snowfall, then with
  `predictions/correction_gbm.csv` (`pred_mm` × the factor).
