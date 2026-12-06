# Kalman filter handoff (agreed 2026-12-06)

## Inputs
- `load_features()` → `obs_snwd_mm` (observation), `obs_snow_mm`, `obs_tmax_c`, `om_temp_max_c`,
  `split`, `event_id`, `obs_filled`
- `data/processed/predictions/correction_gbm.csv` → `pred_mm`
- `data/processed/kf_params.json` (from `kf_params.py`) → A, MELT, SETTLE_C, SETTLE_K, Q, R, P0

## Model (daily, mm)
x_t = x_{t-1} + A·snow_t − [x_{t-1} > 0]·(MELT·max(tmax_t, 0) + SETTLE_C + SETTLE_K·x_{t-1})
z_t = x_t + v   (station depth)

## Rules
1. One step per day, all values in mm.
2. Reset every 1 Oct: x = 0, P = P0.
3. Missing `pred_mm` or `om_temp_max_c` → use 0 (count these days). Missing or airport-filled
   (`obs_filled`) depth → predict only, skip the update.
4. Melt/settling gated on the **prior estimate** x_{t-1} > 0. After each step x = max(x, 0); P unchanged.
5. Q = Q_model on days with `pred_mm` ≥ 2.5 mm (`SNOW_DAY_MM`, run 2 only), Q_station otherwise. R = R_mm2.
6. Open loop inside events: from the filtered depth on the day before an event, predict through
   the event with no updates (`depth_open_mm`). Normal filtering continues alongside.

## Runs
| File | Snowfall | Temperature |
|---|---|---|
| `predictions/kalman_station.csv` | `obs_snow_mm` | `obs_tmax_c` |
| `predictions/kalman_gbm.csv` | `pred_mm` | `om_temp_max_c` |
| `predictions/kalman_gbm_obsT.csv` (optional) | `pred_mm` | `obs_tmax_c` |

## Output columns
`date, split, event_id, depth_prior_mm, depth_post_mm, P_mm2, obs_snwd_mm, depth_open_mm`
(`depth_open_mm` blank outside events). Scored by `evaluate.score_depth_splits` with `kalman_gain`.
