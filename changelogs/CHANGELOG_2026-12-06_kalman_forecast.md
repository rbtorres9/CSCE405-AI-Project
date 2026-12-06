# Changelog — 2026-12-06 session (part 2): Kalman filter, storm scale, 7-day forecast, season replay

Snow depth prediction app (Anchorage) — the standard Kalman filter runs end to end, the correction model's
storm under-prediction is fixed with a val-fitted scale, a terminal 7-day forecast program is added, and
the current winter is replayed with models that never saw it.
Follows `CHANGELOG_2026-12-06_kalman_prep.md`.

Scope: new `kalman_daily.py`, `forecast.py` and `season_demo.py`, `correction_model.py`, rerun of `kf_params.py`, refreshed
station and Open-Meteo data, and the docs. Items discussed but not applied are listed under [Pending](#pending).

---

## Summary

- **`kalman_daily.py` (Module 10)** runs the standard filter per `docs/kalman_handoff.md`: a station run
  (upper bound) and a `gbm` run (the honest forecast). Results go to `predictions/kalman_<run>.csv` and
  `reports/kalman/metrics_<run>.csv`.
- **Storm under-prediction fixed.** `p_snow × amount_mm` shrinks big storms; `correction_model.py` now
  multiplies `pred_mm` by a scale fit on val event days (`gbm` 1.206, `simple` 1.231). Filter test event
  gain bias −13.0 → +1.7 mm.
- **Planned GBM fixes tested and dropped:** a `max_iter` grid and dry days in the val score made no real
  difference. Poisson loss and a `p_snow` gate were tried too.
- **`forecast.py` (Module 11):** pick a location → 7-day table → hourly tables, starting from the last
  station depth.
- **`season_demo.py` (Module 12):** replays winter 2026-27 (1 Oct – 3 Dec) with the current model and a
  2016-25 refit. Both beat persistence at every lead (−35% at 7 days), but under-predict this warm
  season's snowfall by ~43% (19 Nov: 0 vs 94 mm at +3.9 °C).
- **Yard spot check (6 Dec):** 17 cm measured vs 31.6 cm forecast from the station start; `--depth` added
  so the forecast can start from a measurement.
- **Scope:** model first, plus a terminal forecast program (was "model only, no end-user app").
  The UKF, Previous Runs lead times and the shovel-window advisory are dropped for time.

---

## Why

| Decision | Reason |
|---|---|
| Fix the snowfall input, not the filter | Station run vs `gbm` run differ by ~23 mm daily gain MAE on test; temperature source changes it by < 2 mm |
| One scale factor, not another model | One number fit on 134 val days can't overfit; it removes the average shrink of the expected-value prediction |
| Fit the scale on val | Train predictions are near perfect (overfit), so a scale fit there would be ~1 |
| Keep `pred_raw_mm` | The effect stays visible and reversible |
| Daily + hourly forecast | The model is daily; hours are a display split that always ends at the daily depth |
| Start from the station reading | The only measured depth; the filter rolls it forward with forecast weather |
| Nothing written to disk in `forecast.py` | Private locations stay private |
| Q switch at `pred_mm` ≥ 2.5 mm | `p_snow × amount_mm` is > 0 on 75% of days; only 23% reach 2.5 mm (0.1 in, the smallest snowfall a station reports) |
| Season replay as evaluation | Out-of-time: no decision used 2026-27; tests the program as used (daily 7-day runs vs persistence); kept as a case study because of its small sample |

---

## Added

### `kalman_daily.py` (Module 10)

| Function | Role |
|---|---|
| `predict` | F = 1 − SETTLE_K with snow on the ground; input = A·snow − melt − SETTLE_C; clip at 0; P = F·P·F + Q |
| `update` | K = P / (P + R); blend with station depth |
| `run` | Season reset on date gaps; predict only on missing or airport-filled depth; open-loop track inside events |

Runs: `station` (station snowfall + station tmax), `gbm` (`pred_mm` + Open-Meteo tmax), `gbm_obsT`
(`pred_mm` + station tmax). Q_model on days with `pred_mm` ≥ `SNOW_DAY_MM` (2.5 mm) in the `gbm` runs.

### `forecast.py` (Module 11)

| Step | Function |
|---|---|
| Location: saved (private ones marked) or typed lat/lon; warning beyond 50 km of the Forecast Office | `choose_location` |
| Open-Meteo Forecast API from the last station reading to 8 days ahead (max 92 days back) | `fetch_hourly` |
| Same daily columns as `merge_daily`, same `add_features` as training, `gbm` refit on train × saved scale | `daily_weather`, `predict_snowfall` |
| Depth from the last station reading, `kalman_daily.predict` with no updates | `roll_depth` |
| Each day split into hours: snow by Open-Meteo hourly snowfall, melt by hourly temperature above 0 °C, settling evenly | `split_hours` |
| 7-day table (snowfall, chance, depth start → end, ±1σ, SHOVEL at ≥ 5 cm new snow) and hourly tables on request | `daily_table`, `main` |

Hourly rows run 00:00–23:00, each the hour starting at that time, with the temperature at its start
(`temp_start_c`) and the depth at its end. Menu loop: day number, `a` all, `b` back to locations, `q` quit;
the model is fit once per session. `--location` skips the first menu; `--depth <cm>` starts today from a
measurement instead of the station; `--file` + `--today` run offline from a saved `live_forecast` CSV.
Fetches 9 days so day 7's next-day feature is a full day; a failed fetch returns to the menu.

### `season_demo.py` (Module 12)

| Part | What it does |
|---|---|
| Models | `current` (fit 2016-21, scale 1.206 from 2022-23); `refit` (scale 1.093 fit on 2024-25 from a 2016-23 fit, then refit on 2016-25) |
| Daily 7-day runs | Every morning from the first snowfall: yesterday's station depth → 7 days with `kalman_daily.predict`; persistence as baseline |
| Filtered season | `kalman_daily.run` over the season; `depth_prior` is the 1-day-ahead depth |
| Output | `reports/season_demo/`: `season_daily.csv`, `season_runs.csv`, `metrics.csv`, `metrics_by_lead*.csv`, `season_demo.png` |

Builds the feature table in memory (`build_features.build`), so it needs only `merge_daily.py` after a refresh.

---

## Changed

### `correction_model.py`

| Item | Before | After |
|---|---|---|
| `fit_scale()` | — | Least-squares k (no intercept) on usable val event days |
| `main()` | `pred_mm = p_snow × amount_mm` | `pred_raw_mm` kept; `pred_mm` = raw × k; k saved in `settings.csv` |
| Docstring | — | Scale step described |

### `kalman_daily.py`

`SNOW_DAY_MM = 2.5`: Q_model only on days with `pred_mm` ≥ 2.5 mm (was > 0, true on 75% of days). Test
metrics unchanged (58.36 / 41.72 mm, bias +1.73); median P 51.9 → 43.7 mm². `forecast.py` imports the constant.

### `kf_params.py` output (rerun, code unchanged)

`Q_model_snow_event_mm2` 1468.2 → 1442.4 (estimated from the scaled `pred_mm` errors). Other values unchanged.

### Data

Station and Open-Meteo data refreshed (`ingest_*` update mode incl. historical forecast to 5 Dec,
`merge_daily.py`). `features.csv` rebuilt: 9 new days (25 Nov – 3 Dec 2026) and 10 filled-in days (15–24 Nov),
all in the current winter (`other`). Train, val and test rows are unchanged, so every model and metric is
unchanged.

---

## Results

### Correction model experiments (`gbm`, picked on val, then filter rerun; test split)

| Variant | Snowfall event MAE | Filter daily / event gain MAE | Filter event gain bias |
|---|---|---|---|
| Before (lr 0.2, depth 3, leaf 5, 200 iter) | 45.6 | 58.1 / 42.4 | −13.0 |
| `max_iter` grid (val picks 100) | 47.7 | 59.7 / 42.4 | −15.0 |
| Dry days in val score (any weight) | same settings win | — | — |
| Poisson loss (2-part / 1-part) | 53–58 | 63–71 / 49 | −18 to −22 |
| `p_snow` gate (val picks 0.2) | 47.3 | 59.7 / 43.9 | −3.8 |
| **× 1.21 scale, fit on val (applied)** | **41.6** | 58.4 / **41.7** | **+1.7** |

With 32 test events, differences under ~2 mm are noise.

### Correction model after the scale

| Model | Val daily / event MAE | Test daily / event MAE | Test hits / misses / false | Test all-day bias |
|---|---|---|---|---|
| `simple` × 1.231 | 26.9 / 49.2 | 21.2 / 46.1 | 11 / 1 / 3 | 0.00 |
| **`gbm` × 1.206** | **25.3 / 46.3** | **22.0 / 41.6** | 12 / 0 / 2 | +0.09 |

Train looks worse after scaling (`gbm` event bias +17.8): the model overfits train, so ignore train.

### Kalman filter (open-loop depth gain)

| Run | Val daily / event MAE | Test daily / event MAE | Test event bias | Test POD / FAR |
|---|---|---|---|---|
| Station inputs (upper bound) | 48.0 / 35.4 | 35.5 / 26.2 | +11.2 | 0.77 / 0.09 |
| **`gbm` + Open-Meteo tmax** | 52.8 / 47.7 | **58.4 / 41.7** | **+1.7** | 0.77 / 0.17 |
| Baseline A × `gbm` snowfall | — | 67.6 / 49.6 | +21.1 | 0.85 / 0.15 |

- The filter beats the baseline by 14% daily and 16% per event on test.
- Even with station snowfall, gain is over-predicted by ~11 mm (daily bias +19.7 mid-event): fresh snow
  probably compacts faster than the fitted settling rate.
- Val `gbm` FAR rose to 0.31 after scaling; val also fitted the scale, so read test.

### `forecast.py` check (offline, Forecast Office file, "today" = 27 Nov 2026)

7-day table and hourly tables print as designed: 27 Nov SHOVEL (6.0 cm snowfall, depth 0 → 5.5 cm), melting
overnight on 28 Nov while above 0 °C, 8.2 cm by 3 Dec with ±9.9 cm. A typed location 65 km away gets the
distance warning; unknown `--location` keys and a `--today` outside the file stop with a clear message.

### Season replay, winter 2026-27 (1 Oct – 3 Dec; 7 snow days, 39.3 cm at the station)

| Depth MAE, days with snow on the ground | 1 day ahead | 7 days ahead | Season snowfall |
|---|---|---|---|
| `current` | 15.4 mm | 54.6 mm | 22.5 cm |
| `refit` | 16.0 mm | 58.0 mm | 20.7 cm |
| Persistence | 18.8 mm | 84.3 mm | — |
| Station | — | — | 39.3 cm (Open-Meteo 36.8) |

| Storm | Station | Open-Meteo | `current` | `refit` | Open-Meteo max temp |
|---|---|---|---|---|---|
| 15 Nov | 140 mm | 32 | 112 | 65 | −2.2 °C |
| 19 Nov | 94 | 72 | 0 | 24 | +3.9 °C |
| 27 Nov | 127 | 55 | 44 | 47 | +1.6 °C |

Next-day SHOVEL: 1 hit, 2 misses, 0 false alarms (both models). Open-Meteo's October false snow
(21 / 34 / 12 mm on bare-ground days) was correctly suppressed. Weather is the historical forecast
(about 1 day ahead), so longer leads are optimistic.

### Yard spot check

| Date | Location | Measured | Forecast (station start) | Forecast Office estimate |
|---|---|---|---|---|
| 6 Dec 2026 | `my_yard`, undisturbed spot | 17 cm | 31.6 ± 6.5 cm | 20.2 cm |

Open-Meteo put 100 mm on 4 Dec at the yard (15 mm at the Forecast Office); the correction model raised it to
141 mm. With `--depth 17` the forecast starts from the ruler reading.

---

## Data findings

| Finding | Evidence | Decision |
|---|---|---|
| Snowfall input dominates the forecast error | Station vs `gbm` run: 35.5 vs 58.4 mm test daily gain MAE; `gbm_obsT` within 2 mm of `gbm` | Fix snowfall (scale), not temperature |
| Expected-value prediction shrinks storms | Test event bias −28.7 mm before, −12.2 after | Val scale |
| Fresh-snow settling under-modelled | Station run +11.2 mm event / +19.7 mm daily gain bias | Noted; UKF dropped for time |
| Warm-season snow under-predicted | 2026-27 Nov–Mar mean −1.7 °C so far vs −5 to −8 °C in most training winters; 19 Nov 0 vs 94 mm at +3.9 °C | Future work: dew point / wet-bulb features (`dew_point_2m` is already fetched) |
| More winters didn't help this season | `refit` (2016-25) slightly worse than `current` on the replay | The limit is the features, not the amount of data |
| Local Open-Meteo storms can be wrong | Yard 100 mm vs Forecast Office 15 mm on 4 Dec; yard measured 17 cm vs 31.6 forecast | `--depth` start; state as a limitation |
| Station depth lags | `daily_stations.csv` last depth 15 Nov before the refresh | `forecast.py` rolls forward with forecast weather; refresh first |

---

## Docs updated

- `README.md`: scope, intro (filter built), file tree (Modules 10, 11), run order (steps 5–6), Module 8
  scale, results table (scaled models, experiments), new "Kalman filter results", modeling decisions
  (filters, forecast program; fixed two merged bullets), roadmap (done and dropped items).
- `docs/build_guide.md`: scope, Checkpoint 14 (Kalman filter and storm scale), Checkpoint 15 (forecast
  program), run order.
- `docs/FAQ_Glossary.md`: build order step 2, filter heading, glossary entry.
- `docs/code_docs.md`: val scale note in section 6; new sections 7 (`kf_params.py`), 8 (`kalman_daily.py`),
  9 (`forecast.py`).
- `docs/kalman_handoff.md`: rule 5 threshold (≥ 2.5 mm).
- Season replay, yard spot check, `--depth`, menu loop and `SNOW_DAY_MM` added to README, build guide
  (Checkpoint 16), code docs (sections 8–10) and FAQ (question 24, glossary).
- Repo: `core.autocrlf true` and `git add --renormalize .`, so CRLF saves no longer show as whole-file changes.

---

## Pending

### Not applied yet
- Typed near / far location runs of `forecast.py` against the live API (station, shareable and private passed).
- 3 Dec has no model snowfall in the replay: `build_features` drops the last weather day as partial, so the
  day before it has no next-day feature. Resolves on the next refresh.
- `data/DATA_SOURCES.md` update (carried over).

### Next work
- Evaluation write-up: CoCoRaHS AK-AB-52 and held-out winters, the season replay, and yard spot checks.
- Report and presentation from the results tables above.
- Future work line: humidity-aware temperature (dew point / wet-bulb) for snow vs rain near 0 °C.
