# Snow Depth Prediction (Anchorage) — Build Guide

How the project was built, by checkpoint: the idea, the approach chosen, and the files
that implement it. Read top to bottom to understand why each file exists.
Run every script from the project root (the folder holding README.md).

---

## Project scope (latest)
**Idea:** Predict daily snowfall and snow depth in Anchorage (down to a yard) to drive shovel advisories.
Model first, plus a terminal 7-day forecast program.

**Approach:** Station records are the ground truth for past days. Open-Meteo weather is the only input
that exists for future days and any coordinate. A learned correction model turns Open-Meteo weather
into expected station snowfall, and a Kalman filter turns snowfall into depth over time.

**Building blocks:** `data/DATA_SOURCES.md` (what each source offers vs what are fetched),
`data/source_docs/` (GHCN-Daily, GHCNh and Open-Meteo reference PDFs), `requirements.txt`

---

## Checkpoint 1 — Historical ground truth
**Idea:** Get long-term measured snow depth and snowfall for Anchorage.

**Approach:** Fetch GHCN-Daily from the NCEI Access Data Service, one year per request. Mask values
that fail NOAA quality checks and give every calendar day a row (missing = NaN).

**Key decisions:**
- Forecast Office (USC00500275) = primary truth. Airport (USW00026451) = gap filler only:
  the two are effectively the same measurement (r = 0.998, 84% identical days), so they are
  never fed to the Kalman filter as two independent observations.
- CoCoRaHS AK-AB-52 (US1AKAB0052) = held-out test site. It's already in GHCN-Daily, so the planned
  separate CoCoRaHS ingest (old "Module 3") was dropped.
- WESF / WESD (snow water) added later. The airport reports WESD too (2,672 days).

**Building block:** `ingest_ghcnd.py` → `data/raw/ghcnd/<station_id>_<name>.csv`

---

## Checkpoint 2 — Hourly timing and freezing rain
**Idea:** Daily data can't tell when a storm happened or whether it was freezing rain.

**Approach:** Fetch GHCN-Hourly (GHCNh) yearly PSV files for the airport. Keep legacy ISD pass QC codes,
turn present-weather codes into `snow_intensity` (0–3; blowing snow excluded) and `freezing_precip`,
merge duplicate reports, and collapse the irregular :53 reports into hour-ending rows
(max precip per window, to avoid double counting).

**Key decisions:**
- Forecast Office isn't in GHCNh (HTTP 404) → hybrid: daily truth from GHCN-Daily, hourly timing from the airport.

**Building block:** `ingest_ghcnh.py` → `data/raw/ghcnh/USW00026451_ted_stevens_airport_hourly.csv`

---

## Checkpoint 3 — Weather inputs for any place and any day
**Idea:** The model needs inputs that exist for future days and arbitrary coordinates.
**Approach:** Three Open-Meteo APIs with one shared module, so all outputs have identical columns.
Requests go one year at a time with a pause between years, retry on HTTP 429, and a failed year or area
is skipped instead of stopping the run.

| API | Script | Role |
|---|---|---|
| Historical Weather (archive) | `ingest_om_archive.py` | Training-period inputs |
| Historical Forecast | `ingest_om_hist_forecast.py` | Stitched past forecasts (currently the chosen model input, see CP 9) |
| Forecast (live) | `ingest_om_forecast.py` | Prediction time; overwritten each run |

**Key decisions (from the data):**
- Open-Meteo snow depth is unusable (bias swings 0 → 43 cm by winter; ~0 all of 2025–26) → excluded downstream.
- Open-Meteo snowfall = fixed 7:1 of frozen precip (real ratio ~13–14:1), under-counts (~80% of station),
  and shows snow on 18–22% of days with none → needs a two-part correction model (CP 11).
- Archive snowfall is ~3× the station in winters 2014–2015 → training starts winter 2016.
- Historical forecast = archive every day from 2017 at the station points, and the three station
  points share one Open-Meteo grid cell. The UAA points get different data.
**Building blocks:** `ingest_openmeteo/`
- `ingest_om.py` runs all three scripts (`--private` for private areas)
- `openmeteo_common.py` holds requests, cleaning, weather-code flags, area selection and saving
- Outputs: `data/raw/openmeteo/{archive,historical_forecast,live_forecast}/<source>_<area>_hourly.csv`

---

## Checkpoint 4 — Easily add manual locations
**Idea:** Fetch Open-Meteo for any named spot (campus, a yard) without editing code, and keep home
coordinates out of git.

**Approach:** Interactive helper. File-safe names only (they become file names), paste `lat, lon` from
Google Maps, then choose private or shareable. Station points are fixed in a separate hand-edited file.

**Building blocks:** `manual_location_input.py` (add / `list` / `remove`), `config/`
- `default_locations.json`: airport, forecast_office, anchorage_4_7_ssw (always fetched)
- `locations.json`: shareable areas (uaa_library, uaa_ecb)
- `locations_private.json`: private areas, gitignored, fetched only with `--private`

---

## Checkpoint 5 — Audit the raw data before trusting it
**Idea:** Make sure files are complete, plausible and aligned before building on them.

**Approach:** Read-only checks: file inventory, completeness, per-winter coverage, plausibility ranges,
cross-station agreement, CoCoRaHS day alignment, hourly vs daily consistency, snow-to-liquid ratio.

**Key findings:** CoCoRaHS 24-h totals belong to the previous day (07:00 readings) → shift −1 day.
The real snow-to-liquid ratio is ~13:1. FO and airport snowfall are ~100% identical.

**Building block:** `analyze_raw.py`

---

## Checkpoint 6 — Fast, safe re-runs (update mode)
**Idea:** Full re-fetches from 2000 take too long, and one run with `--start-year 2026` overwrote 26 years
of history.

**Approach:** Shared update logic. With a saved file, re-fetch only from (last date − 30 days) and merge:
saved rows are never dropped, and empty fetched rows never overwrite saved values. `--full` replaces the file.
The live forecast is excluded (a rolling window, always overwritten).

**Key decision:** `data/raw/` and `data/processed/` CSVs are committed to git so teammates don't have to
fetch from scratch. Only private location data stays ignored.

**Building block:** `ingest_update.py` (used by `ingest_ghcnd.py`, `ingest_ghcnh.py`, and the archive and
historical-forecast scripts)

---

## Checkpoint 7 — Clean the hourly snow depth
**Idea:** GHCNh hourly depth has whole bad periods, not just single glitches.

**Approach:** Flag rather than delete. The original is kept, and the rules are applied in order:
`early` (pre-2013) → `impossible` (<0 or >2 m) → `spike` (>75 mm jump that reverses) →
`off_daily` (>150 mm from the daily record) → `bad_month` (≥50% of days off).

**Result:** 99.8% of readings kept from 2013 on; end-of-day vs daily depth error 6.7 mm.

**Building block:** `hourly_clean_depth.py` (called by `merge_daily.py`) →
`data/processed/ghcnh_airport_depth_clean.csv`

---

## Checkpoint 8 — Put every source on one daily timeline
**Idea:** Sources differ in time zone, frequency and naming, so they must line up by day to be compared or joined.

**Approach:** One row per Anchorage local day from 2015. Hour-ending timestamps step back 1 h so the
midnight hour counts toward the right day. Source field names map to unit-suffixed names.
- `obs_*`: Forecast Office, gaps filled from the airport (`obs_filled`)
- `cc_*`: CoCoRaHS, 24-h totals shifted −1 day (depth not shifted)
- `ap_*`: airport hourly rollups + cleaned end-of-day depth
- `om_arch_*` / `om_fc_*`: Open-Meteo daily sums, no snow depth
- Hour counts are blank (not 0) on days with no reports

**History:** rebuilt on 11-27 after the ingest switched to source field names. On 12-03 the single
`daily_<area>.csv` was split into one file per source group, and every area is written in one run.

**Building block:** `merge_daily.py` (`--area`, `--compare`) →
- `data/processed/daily_stations.csv`
- `data/processed/om/<area>/daily_om_archive_<area>.csv`, `daily_om_forecast_<area>.csv`
- `data/processed/reports/station_vs_om_comparison/` (coverage, snowfall and temperature per winter)

---

## Checkpoint 9 — The modeling table
**Idea:** One table every model reads, so all models share the same target, inputs and split.

**Approach:**
- Join `daily_stations.csv` with one area's Open-Meteo file on `date`. Drop the first and last
  Open-Meteo day (partial hours).
- **Target `y_snow_mm`** = station snowfall that day. (It was daily depth change for a while; see Checkpoint 12.)
- **Features (Open-Meteo only):** snowfall / precip / rain / snow water / rain share, temperatures, snow hours,
  previous and next day's snowfall and temperature, season sin/cos.
- **`event_id`:** consecutive station snowfall days, allowing 1 dry day inside a storm.
- Oct–May, winters ≥ 2016. Split by whole winters so no storm is cut:
  train 2016–21 · val 2022–23 · test 2024–25 · other (current winter).
- `usable` = target and all features present.

**Key decision:** Open-Meteo input `OM = "om_fc"` (historical forecast), area `forecast_office`
(the same grid cell as the ground truth).

**Building block:** `build_features.py` → `data/processed/features.csv` (`features_<area>.csv` for
other areas, prediction only). Exports `TARGET`, `FEATURES`, `SPLITS` and `load_features` for every model.

---

## Checkpoint 10 — One scoreboard and the bar to beat
**Idea:** Every model is judged the same way, against simple baselines.

**Approach:** Two headline metrics plus an alert score and dry-day checks:
- daily MAE / bias on event days
- event-total MAE / bias
- 5 cm alert per event: hits, misses, false alarms, POD, FAR
- dry days (outside every event): MAE and days predicted ≥ 1 cm, plus bias over all usable days

Baselines: `zero`, `om_raw` (Open-Meteo snowfall as station snowfall), `om_scaled` (k = 1.108, fit on train).
**Result:** `om_scaled` is the strongest baseline on test (daily MAE 26.2 mm, event MAE 54.7 mm);
`om_raw` 27.5 / 58.5. Both predict ≥ 1 cm on 20–25 of 407 dry test days.
**Building blocks:** `evaluate.py` (shared scoring), `baselines.py` → `data/processed/reports/baselines/`

---

## Checkpoint 11 — Snowfall correction model
**Idea:** Fix Open-Meteo's false alarms first, then its amounts.

**Approach:** Two parts, fit on usable train rows: a classifier for "does it snow today?" and a
regressor for "how much?" (fit on snow days only). Prediction = P(snow) × amount (never negative).
Two families: `simple` (logistic + ridge) and `gbm` (HistGradientBoosting). Settings are grid-searched
on val (daily + event MAE); the grids were widened once because the first winners sat at their edges.

**Current result:**

| Model | Val daily / event MAE | Test daily / event MAE | Test dry-day false days |
|---|---|---|---|
| om_raw | 27.5 / 66.6 | 27.5 / 58.5 | 20 |
| om_scaled | 26.8 / 60.2 | 26.2 / 54.7 | 25 |
| simple (C 0.1, α 0.1) | 26.4 / 58.9 | 23.9 / 52.6 | 8 |
| **gbm (lr 0.2, depth 3, leaf 5)** | **25.6 / 55.6** | **22.6 / 45.6** | 11 |

`gbm` is chosen on val and carried forward. On test it cuts error vs `om_raw` by ~18% daily and ~22% per
event, and both models roughly halve dry-day false snow days. `gbm` overfits the training winters
(train daily MAE 2.8 mm), but val still prefers it.

**Building block:** `correction_model.py` →
- `data/processed/reports/correction/` (metrics, events, settings)
- `data/processed/predictions/correction_{simple,gbm}.csv` (snowfall input to the Kalman filter)

---

## Checkpoint 12 — Target: snowfall, not depth change
**Idea:** The shovel advisory is about new snow on a cleared surface, not total pack depth.

**Approach:** Switch the correction model's target from daily depth change to station snowfall, and leave
depth to the Kalman filter.
- A snow board is cleared after each reading, like a shoveled driveway, so station snowfall measures what
  you'd shovel. Depth change = new snow − settling of the old pack, which a cleared driveway doesn't have.
- With a depth target, half the train snow days (136 of 268, mostly ≤ 25 mm) showed no depth rise because
  of inch rounding and settling. Snowfall gives the classifier twice as many positive days.
- Depth gain on snow days is already net of settling, so feeding it to a filter that also subtracts settling
  would double count. With snowfall, the filter applies the 0.91 factor and settling once.
- `snwd_start_mm` was dropped: pack depth doesn't drive snowfall, and the feature tied the model to the
  Kalman state at prediction time. The features are Open-Meteo only again.
- Station depth on undisturbed ground isn't affected by shoveling (0 depth rises without snowfall in the
  usable train days), but yard measurements must come from an undisturbed spot.

**Key decision:** target `y_snow_mm`; 5 cm alert on event snowfall totals; dry-day metrics added to
`evaluate.py` so false snow days are visible.

**Building blocks:** `build_features.py` (`TARGET`, `FEATURES`), `correction_model.py` (`p_snow`),
`evaluate.py` (dry-day metrics), `changelogs/CHANGELOG_2026-12-03_snowfall_target.md`

---

## Checkpoint 13 — Kalman parameters and handoff
- `kf_params.py` fits A = 0.91, melt 3.5 mm/°C, settling 0.6 mm + 1.5%/day, Q and R → `kf_params.json`
- Contract for `kalman_daily.py` agreed in `docs/kalman_handoff.md`; depth-gain scoring added to `evaluate.py`

## Checkpoint 14 — Kalman filter and storm scale
- `kalman_daily.py`: standard Kalman filter on daily depth. Runs: station snowfall + station temperature
  (upper bound) and `gbm` snowfall + Open-Meteo temperature. Open-loop depth gain per event is scored with
  `evaluate.score_depth_splits` → `reports/kalman/`.
- The `gbm` run under-predicted storms (event gain bias −13 mm). The cause is `p_snow × amount_mm` shrinking
  big events. Fix: × a scale fit on val event days (1.206) in `correction_model.py`; test event gain bias
  is now +1.7 mm.
- Tried and dropped: `max_iter` grid, dry days in the val score, Poisson loss, `p_snow` gate (all within noise).
- ~~Unscented Kalman filter (depth + settling rate) as a comparison~~ dropped
- ~~Open-Meteo Previous Runs API for true 1–3 day lead-time accuracy~~ dropped
- ~~Shovel-window advisory (5 cm threshold), evaluated on CoCoRaHS, held-out winters, and manual yard spot checks~~ dropped

## Checkpoint 15 — 7-day forecast program
- `forecast.py`: pick a location (saved or lat/lon) → Open-Meteo forecast → corrected snowfall → depth from
  the last station reading, rolled forward → 7-day table (depth range, ±1σ, SHOVEL flag) → hourly tables
  (rows 00:00–23:00 by hour start; snow spread by Open-Meteo's hourly snowfall, melt by hourly temperature
  above 0 °C, settling evenly).
- Nothing is written to disk, so private locations stay private. `--file` / `--today` run it offline.
- Live runs (station, shareable, private) checked. Menu loop (`b` back, `q` quit; model fit once per session),
  `--depth` to start from a measurement, 9-day fetch so day 7's next-day feature is a full day, hourly
  temperature at the start of each hour.
- Q switches to Q_model only at ≥ 2.5 mm predicted snow (`SNOW_DAY_MM`); before, almost every day used it
  and ± grew on dry days.
- Yard spot check 6 Dec: 17 cm measured vs 31.6 forecast; Open-Meteo's local storm at the yard was wrong.

## Checkpoint 16 — Evaluation: out-of-time season replay
- `season_demo.py` replays winter 2026-27 with `current` (fit 2016–21) and `refit` (fit 2016–25): daily
  7-day runs from yesterday's station depth vs persistence, and the filtered season.
- Both beat persistence (−35% at 7 days); both under-predict this warm winter's snowfall by ~43%
  (19 Nov: 0 vs 94 mm at +3.9 °C). The limit is the features (snow vs rain near 0 °C), not the data.


---

## Dropped along the way
| What | Why |
|---|---|
| Separate CoCoRaHS ingest (Module 3) | Already in GHCN-Daily |
| Manual yard log as a model input (Module 4) | Spot checks of final predictions only |
| Elmendorf hourly station | Too sparse |
| Open-Meteo snow depth | Biased, unreliable |
| `data/manually_obtained/` | No script read it |
| `daily_<area>.csv` | Split per source group (12-03) |
| Depth-change target (`y_gain_mm`) | Didn't match the shovel question; double-counted settling in the filter (12-03) |
| `snwd_start_mm` feature | Pack depth doesn't drive snowfall (12-03) |

---

## Run order (fresh clone)
pip install -r requirements.txt
python manual_location_input.py            # optional: add your own areas
python ingest_ghcnd.py                     # update mode; --full to refetch
python ingest_ghcnh.py
python ingest_openmeteo/ingest_om.py       # add --private for private areas
python analyze_raw.py                      # optional audit
python merge_daily.py
python build_features.py
python baselines.py
python correction_model.py
python kf_params.py
python kalman_daily.py
python forecast.py          # after refreshing station data
python season_demo.py       # after refreshing station + historical forecast data

