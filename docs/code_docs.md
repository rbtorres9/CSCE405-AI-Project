# Code Documentation — analysis, merge, features and models

Covers `analyze_raw.py`, `merge_daily.py`, `build_features.py`, `evaluate.py`, `baselines.py` and
`correction_model.py`. Each section has: purpose, how to run, inputs/outputs, settings, a function
reference, line notes on the non-obvious parts, and known issues.

All scripts run from the project root (paths are relative). Line numbers refer to the current files.

## How the files depend on each other

```
data/raw/ ──► analyze_raw.py   (read-only checks, prints only)
data/raw/ ──► merge_daily.py ──► data/processed/daily_stations.csv
                    │             data/processed/om/<area>/daily_om_*_<area>.csv
                    └─ imports hourly_clean_depth.clean_snow_depth
data/processed/ ──► build_features.py ──► data/processed/features.csv
                         ▲  ▲
         TARGET ─────────┘  └──────── TARGET, FEATURES, load_features
                │                       │
           evaluate.py ◄──── baselines.py
                ▲                       │
                └──── correction_model.py ──► reports/correction/, predictions/
```

`build_features.py` is the single source for `TARGET`, `FEATURES`, `SPLITS` and the table itself;
`evaluate.py` is the single source for scoring. Change those two and every model follows.

---

## 1. `analyze_raw.py` — raw data checks

**Purpose:** Read-only sanity checks on the raw ingest output. Prints a report; writes nothing.
The module docstring (lines 1–72) records the result of each step as of the last run.

**Run:** `python analyze_raw.py`

**Reads:** `data/raw/ghcnd/*.csv` (all three stations), `data/raw/ghcnh/USW00026451_*_hourly.csv`,
and the headers of every CSV under `data/raw/openmeteo/` (Step 1 only).

### Settings

| Name | Value | Meaning |
|---|---|---|
| `RAW` | `data/raw` | Raw data root |
| `LOCAL_TZ` | `America/Anchorage` | Local time for hourly → daily |
| `DAILY` | `fo` / `ap` / `cc` → file patterns | Forecast Office, airport, CoCoRaHS |
| `HOURLY_RENAME` | GHCNh names → `temp_c`, `prcp_mm`, … | Short names for Step 6 |
| `LIMITS` | e.g. `SNWD (0, 2000)` mm | Plausibility limits for Step 3 |
| `MIN_WESF_MM`, `MIN_SNOW_MM` | 2.5, 25.0 | Minimum water / snow for a ratio day (Step 7) |
| `TEMP_BINS` | −40, −10, −5, −2, 0, 5 °C | Temperature bands for Step 7 |

### Functions

| Function | Lines | Does | Returns |
|---|---|---|---|
| `load_daily(key)` | 88–90 | Reads one station's GHCN-Daily file by key (`fo`, `ap`, `cc`), indexed by `DATE`, `station` column dropped. Keeps GHCN names (`SNWD`, `SNOW`, …) | DataFrame |
| `load_hourly(pattern)` | 93–97 | Reads the GHCNh airport file, renames to short names, indexes by local time stepped back 1 h | DataFrame |
| `inventory()` | 101–108 | **Step 1.** Lists every CSV in `ghcnd/`, `ghcnh/`, `openmeteo/` (recursive) with its column names. Reads headers only | — |
| `completeness(daily)` | 113–122 | **Step 2.** Per station: date range, missing rows, duplicate dates, non-null % per column, `SNWD` NaN days per winter month | — |
| `winter_of(idx)` | 126–127 | Winter label for a date index (Jan 2025 → 2024) | Index of ints |
| `per_winter(daily)` | 129–144 | **Step 2b.** Oct–Apr per winter: depth coverage %, total snowfall (cm) per station, % of days FO = airport (snowfall, depth), mean CoCoRaHS − FO depth on snow days | — |
| `ranges(daily)` | 150–160 | **Step 3.** Min/max and out-of-range count per column; days depth rose > 5 cm with no snowfall; top 3 snowfall days | — |
| `agreement(daily)` | 165–175 | **Step 4.** For each station pair and `SNWD` / `SNOW` / `PRCP`: n, correlation, mean difference, % identical (shared days only; skipped if < 10) | — |
| `alignment(daily)` | 179–184 | **Step 5.** Correlation of FO snowfall with CoCoRaHS snowfall shifted −1, 0, +1 day | — |
| `hourly_vs_daily(daily)` | 189–206 | **Step 6.** Airport hourly rolled up to days vs airport daily: days with < 20 reports, hourly precip sum vs daily `PRCP`, snowing hours vs daily `SNOW` | — |
| `snow_ratio(daily)` | 212–225 | **Step 7.** CoCoRaHS `SNOW / WESF` on days above the minimums, paired with the FO's previous-day mean temperature; median, quartiles, shares ≤ 10:1 and ≤ 7:1, median per temperature band | — |

`__main__` (228–237) runs Step 1, loads the three stations once into `daily`, then runs Steps 2–7.

### Line notes

- **95–96** `tz_convert(LOCAL_TZ).dt.tz_localize(None)` turns UTC into Anchorage wall-clock time and drops
  the time zone, so daily grouping uses local days. `- 1 hour` moves each hour-ending label into the
  hour it describes, so 23:00–24:00 counts toward that day, not the next.
- **127** `idx.year - (idx.month < 7)`: the comparison gives True/False, which subtract as 1/0. Jan–Jun
  belong to the winter that started the previous year.
- **139–140** `pd.concat(..., keys=["fo", "ap"]).dropna()` lines up the two stations by date and keeps only
  days where both have a value; `(j["fo"] == j["ap"]).mean()` is then the share of identical readings.
- **142** keeps days with snow on the ground at either site, so summer zeros don't dilute the CoCoRaHS offset.
- **157–158** `diff()` is today − yesterday; a rise > 50 mm with `SNOW` 0 (or missing) is flagged as drift,
  measurement error or a date mismatch.
- **183** `shift(lag, freq="D")` moves the **dates**, not row positions, so gaps in the series can't
  misalign days. `lag = -1` labels Tuesday's report as Monday.
- **192** `snowing` is read from CSV with blanks; `astype("boolean").fillna(False)` treats unreported hours
  as not snowing so the daily sum works.
- **217** FO temperature is shifted **forward** one day: Monday's weather gets Tuesday's label, matching a
  CoCoRaHS report taken Tuesday 07:00 that describes Monday.
- **224** `pd.cut(..., TEMP_BINS)` assigns each day to a temperature band; `observed=True` hides empty bands.

### Known issues

- **Missing raw file → unclear error (lines 89, 94).** `sorted(...)[0]` on an empty match raises
  `IndexError: list index out of range` instead of saying which file is missing and which ingest to run.
- **Line 77** is a second string literal after the module docstring. Python ignores it; it reads like a
  docstring but isn't one.
- Step 2's "missing rows" is expected to be 0: the ingest already fills every calendar day. A non-zero value
  means the ingest's calendar fill broke.
- The results in the docstring are a snapshot from the last run; rerun after an ingest update.

---

## 2. `merge_daily.py` — Module 5, daily timelines

**Purpose:** Puts every source on Anchorage local days from 2015-01-01, one file per source group.
Renames source field names to unit-suffixed names, cleans the airport's hourly depth, and saves a
station-vs-Open-Meteo comparison report.

**Run:**
```bash
python merge_daily.py                    # stations + every area with raw Open-Meteo files; report vs forecast_office
python merge_daily.py --area uaa_ecb     # stations + one area; report vs that area
python merge_daily.py --compare airport  # report against another area
```

**Reads:** `data/raw/ghcnd/`, `data/raw/ghcnh/`, `data/raw/openmeteo/{archive,historical_forecast}/`

**Writes:**

| File | Contents |
|---|---|
| `data/processed/daily_stations.csv` | `winter`, `obs_*`, `cc_*`, `ap_*` |
| `data/processed/om/<area>/daily_om_archive_<area>.csv` | `om_arch_*` |
| `data/processed/om/<area>/daily_om_forecast_<area>.csv` | `om_fc_*` |
| `data/processed/ghcnh_airport_depth_clean.csv` | hourly `snow_depth`, `snow_depth_clean`, `depth_flag` |
| `data/processed/reports/station_vs_om_comparison/` | `report_<area>.txt`, `snowfall_per_winter_<area>.csv`, `temp_per_winter_<area>.csv` |

### Settings

| Name | Value | Meaning |
|---|---|---|
| `START` | `2015-01-01` | First day kept in every file |
| `DEFAULT_COMPARE` | `forecast_office` | Report area when neither `--compare` nor `--area` is given |
| `DAILY_FILES` | `fo` / `ap` / `cc` → patterns | Station files |
| `CC_SHIFT_DAYS` | −1 | CoCoRaHS 24-h totals move back one day |
| `GHCND_NAMES` | `SNWD` → `snwd_mm`, `WESD` → `snwd_swe_mm`, … | GHCN-Daily renames |
| `GHCNH_NAMES` | `temperature` → `temp_c`, `precipitation` → `prcp_mm` | GHCNh renames |
| `OM_NAMES` | `temperature_2m` → `temp_c`, … | Open-Meteo renames |
| `OM_SNOWFALL_CM_TO_MM` | 10.0 | Open-Meteo snowfall arrives in cm |
| `OM_FILES` | source → (raw folder/prefix, column prefix, output prefix) | `archive` → `om_arch` / `daily_om_archive`; `historical_forecast` → `om_fc` / `daily_om_forecast` |

### Functions

| Function | Lines | Does | Returns |
|---|---|---|---|
| `one(folder, pattern)` | 54–58 | First file matching a glob; exits with "Run the ingest step first" if none | Path |
| `load_daily(key)` | 61–63 | Reads one GHCN-Daily station, indexes by `DATE`, applies `GHCND_NAMES` | DataFrame |
| `load_hourly(path, time_col)` | 66–72 | Reads an hourly CSV, converts `time_col` to local naive time, steps back 1 h, sets it as index | DataFrame |
| `hours_true(flag)` | 75–78 | Hours per day where a boolean flag is True; **blank** on days with no reported hours | Series |
| `finish(df)` | 81–87 | Trims to `START` and to the first/last row with any data, reindexes to every day, names the index `date` | DataFrame |
| `station_block()` | 90–108 | `obs_*` (FO, airport-filled), `obs_filled`, `obs_snwd_swe_mm` (FO WESD), `cc_*` (totals shifted) | DataFrame |
| `airport_hourly_block(ap_daily_snwd)` | 111–131 | Cleans GHCNh depth, saves the cleaned hourly file, prints flag counts, rolls hourly data up to `ap_*` daily columns | DataFrame |
| `build_stations()` | 134–139 | Joins station and airport blocks, applies `finish`, fills `obs_filled`, inserts `winter` | DataFrame |
| `om_areas(source)` | 142–146 | Area names that have a raw file for this Open-Meteo source | list[str] |
| `openmeteo_block(source, area)` | 149–169 | One area's Open-Meteo daily table (`om_arch_*` or `om_fc_*`); `None` if the raw file is missing | DataFrame or None |
| `save(df, path)` | 172–175 | Creates the folder, writes the CSV rounded to 2 decimals, prints range and day count | — |
| `report(stations, om, area)` | 177–205 | Joins stations with one area's Open-Meteo blocks (station days only): coverage %, Oct–Apr snowfall per winter (cm), Nov–Mar mean temperature per winter; prints and saves | — |
| `main()` | 208–233 | Parses args, builds and saves stations, builds and saves Open-Meteo files per source and area, collects the comparison area's blocks, runs the report | — |

### Line notes

- **70–71** Same local-time conversion and 1-hour step back as `analyze_raw.py`. At the autumn DST change
  one local hour appears twice; that's fine for `resample`, and `clean_snow_depth` works on row positions
  internally for that reason.
- **77–78** `astype("boolean")` keeps missing hours as `<NA>` instead of False. `count()` counts only
  non-missing hours, so `sum().where(count > 0)` gives a real 0 on days with reports and no snow, and
  blank on days with no reports at all.
- **84** `first_valid_index()` / `last_valid_index()` find the first and last row with **any** non-null
  value, so each file covers only its own range (stations to 2026-11-24, archive to 2026-11-21, …).
- **85** reindexing to every calendar day makes gaps explicit blank rows, which the Kalman filter and the
  day shifts in `build_features.py` rely on.
- **96** `fo[col].combine_first(ap[col])`: FO value where it exists, otherwise the airport's.
- **107** `shift(CC_SHIFT_DAYS, freq="D")` moves CoCoRaHS dates back one day (see `analyze_raw.py` line 183).
- **113** cleaning compares hourly depth with the **airport's** daily `SNWD`, not the FO's, so the check
  stays within one station.
- **123** `sum(min_count=1)`: a day with no precip reports becomes blank, not 0.
- **128** `.last()` takes the last **non-null** clean reading of the day = end-of-day depth.
- **130** counts readings with a flag other than `ok` (removed by cleaning).
- **135** `.join(..., how="outer")` replaced `pd.concat(axis=1, sort=True)`, which dropped the last 8 days
  of airport data under pandas 3.0.5.
- **137** `obs_filled` is blank on airport-only days after the outer join; `fillna(False)` makes it a clean bool.
- **138** `winter` = year − 1 for Jan–Jun (same rule as `analyze_raw.winter_of`).
- **146** strips the folder prefix and `_hourly.csv` from file names to recover the area name
  (`archive_uaa_ecb_hourly.csv` → `uaa_ecb`).
- **156** snowfall cm → mm. Snow depth is deliberately not carried over (comment at 158–159).
- **181** `join(..., how="left")`: the report covers station days only.
- **213** report area: `--compare` if given, else `--area`, else `forecast_office`.
- **219–231** for each Open-Meteo source: build and save every area in the run; if the report area isn't in
  the run (`--compare` outside `--area`), read it for the report without saving.

### Known issues

- **`obs_filled` can miss filled days (line 97).** `fo["snwd_mm"].isna() & ap["snwd_mm"].notna()` combines
  two Series with different date ranges; dates missing on one side become False. If the airport file runs
  past the FO's last date, `obs_snwd_mm` is filled from the airport but `obs_filled` stays False. Not
  triggered by the current files (both end with blank depth); fix by reindexing both to `out.index` first.
- **Snowfall unit is assumed (line 46).** Raw CSVs don't store units (the ingest only prints them). If
  Open-Meteo changed the snowfall unit, the result would be off by a fixed factor without an error.
- The first and last day of each Open-Meteo file can hold only some hours, so their sums are low.
  `build_features.py` drops them; the files themselves keep them.

---

## 3. `build_features.py` — Module 6, modeling table

**Purpose:** Builds the one table every model reads: target, features, events, splits and test-only columns.
Other scripts import from it so all models share the same table and split.

**Run:**
```bash
python build_features.py                  # forecast_office (training; matches obs_*)
python build_features.py --area uaa_ecb   # Open-Meteo inputs at another area (prediction only)
```

**Reads:** `data/processed/daily_stations.csv`, `data/processed/om/<area>/daily_om_forecast_<area>.csv`

**Writes:** `data/processed/features.csv` (default area) or `features_<area>.csv`. Prints a split summary.

**Exports (imported elsewhere):** `TARGET`, `FEATURES`, `SPLITS`, `FIRST_WINTER`, `OM`, `load_features`

### Settings

| Name | Value | Meaning |
|---|---|---|
| `OM` | `"om_fc"` | Open-Meteo input: historical forecast (chosen) |
| `OM_FILE` | `"daily_om_forecast"` | Matching `merge_daily.py` output prefix |
| `DEFAULT_AREA` | `"forecast_office"` | Training area; same grid cell as the ground truth |
| `FIRST_WINTER` | 2016 | First winter kept |
| `MAX_GAP_DAYS` | 1 | Dry days allowed inside one event |
| `SEASON_MONTHS` | Oct–May | Rows kept |
| `SPLITS` | train 2016–21, val 2022–23, test 2024–25 | By whole winters; anything else → `other` |
| `TARGET` | `"y_gain_mm"` | Daily station depth change |
| `FEATURES` | 16 columns | Model inputs (see below) |
| `KEEP` | `event_id`, `obs_*`, `cc_*` | Carried for scoring and testing, never inputs |

**`FEATURES`:** `om_snowfall_mm`, `om_prcp_mm`, `om_rain_mm`, `om_swe_mm`, `om_rain_frac`,
`om_temp_mean_c`, `om_temp_min_c`, `om_temp_max_c`, `om_temp_range_c`, `om_snow_hours`,
`om_snowfall_prev_mm`, `om_snowfall_next_mm`, `om_temp_mean_prev_c`, `snwd_start_mm`,
`season_sin`, `season_cos`

### Functions

| Function | Lines | Does | Returns |
|---|---|---|---|
| `load_daily(area)` | 60–69 | Reads stations, reads the area's Open-Meteo file (exits if missing), drops its first/last day, renames `om_fc_*` → `om_*`, left-joins onto station days | DataFrame |
| `mark_events(daily)` | 73–83 | Numbers snowfall events from `obs_snow_mm` | Series (`Int64`, `<NA>` outside events) |
| `add_features(df)` | 87–108 | Adds target, derived features, neighbour-day features, `snwd_start_mm`, season terms, `event_id`, on the **full** daily table | DataFrame |
| `split_of(winter)` | 111–114 | Maps each winter to `train` / `val` / `test`, else `other` | Series |
| `build(area)` | 117–125 | `load_daily` → `add_features` → season and `FIRST_WINTER` filter → `winter`, `split`, `usable`, target, features, `KEEP` | DataFrame |
| `features_path(area)` | 129–132 | `features.csv` for the default area, `features_<area>.csv` otherwise | Path |
| `load_features(area)` | 136–139 | Reads a saved features file with `event_id` as `Int64` (for model scripts) | DataFrame |
| `summary(df)` | 142–151 | Per split: winters, rows, usable, events, gain days | str |
| `main()` | 154–165 | Builds, saves (rounded to 3 decimals), prints the summary; notes that non-default areas are for prediction only | — |

### Line notes

- **67** `om.iloc[1:-1]` drops the first and last Open-Meteo day, which can be partial (e.g. 2016-12-30).
- **68** `replace(f"{OM}_", "om_", 1)` renames only the prefix, so the feature names stay the same whichever
  source `OM` points at.
- **69** `how="left"` keeps every station day; days without Open-Meteo data get blank features.
- **76–83 `mark_events`**, step by step:
  - `snow` = station snowfall > 0 (missing counts as 0).
  - `day` = row position 0, 1, 2, …
  - `last_snow` = position of the most recent snow day (`ffill`); `next_snow` = position of the next one (`bfill`).
  - `gap = next_snow − last_snow − 1` = number of dry days between the surrounding snow days.
  - `inside` = a snow day, or a dry day in a gap of ≤ `MAX_GAP_DAYS`.
  - `start` = inside today but not yesterday; `cumsum()` numbers the events; `where(inside)` blanks the rest.
  - Example, days S D S D D S: day 1 sits in a 1-day gap (inside), days 3–4 in a 2-day gap (outside) →
    events `[0, 1, 2]` and `[5]`.
  - Event numbers run across the whole table, so every `event_id` is unique.
- **90** `y_gain_mm = obs_snwd_mm − obs_snwd_mm.shift(1)`. It can be negative (settling, melt).
- **92** `om_swe_mm = (prcp − rain).clip(lower=0)`: frozen water, never negative from rounding.
- **93–94** `om_rain_frac` is 0 on dry days and blank when precip is missing.
- **97–101** shifts run on the full daily table **before** the season filter, so 1 October still sees
  30 September as its previous day.
- **101** `snwd_start_mm` = yesterday's station depth in training; at prediction time the Kalman state
  supplies it.
- **103–105** `day_of_year / 365.25` → angle; `sin` / `cos` place each day on a circle so 31 Dec and 1 Jan
  are neighbours.
- **119** keeps Oct–May of winters ≥ 2016.
- **122** `usable` requires the target and **all** features present. Oct–Dec 2016 has no `om_fc` data,
  so those rows are unusable (accepted: 1,367 of 1,459 train rows usable).

### Known issues

- **Season-edge events are truncated.** Events are numbered on the full table, then rows outside Oct–May
  are dropped. An event spanning 30 Sep → 1 Oct (or 31 May → 1 Jun) keeps only its in-season days, so its
  total is short. Currently one case: event 214 on 2026-10-01, split `other`, not scored.
- **Negative target days.** 476 rows have a negative `y_gain_mm`, 115 of them on event days. The correction
  model never predicts below 0 (by design; settling and melt belong to the Kalman filter), so those days
  always carry some error.

---

## 4. `evaluate.py` — shared scoring

**Purpose:** One scoring function for every model (baselines, correction model, later the Kalman filter),
so results are comparable.

**Use:**
```python
from evaluate import score_splits, event_totals
table = score_splits(df, pred)     # one row per split
events = event_totals(df, pred)    # one row per event
```
`df` is the features table (`load_features()`); `pred` is a Series of predicted daily depth change on
the same index.

### Settings

| Name | Value | Meaning |
|---|---|---|
| `ALERT_MM` | 50 | 5 cm alert threshold, applied to **event totals** |

### Functions

| Function | Lines | Does | Returns |
|---|---|---|---|
| `event_totals(df, pred)` | 22–35 | Per event: split, winter, start date, days, actual and predicted total depth change. Events with any unusable day are dropped | DataFrame (index `event_id`) |
| `score(df, pred)` | 38–65 | Metrics for one set of rows (usually one split) | dict |
| `score_splits(df, pred, splits)` | 68–71 | `score()` for train, val, test | DataFrame (one row per split) |

**`score()` keys**

| Key | Meaning |
|---|---|
| `event_days` | Usable days inside events (the days daily metrics use) |
| `daily_mae_mm`, `daily_bias_mm` | Error of the daily change on those days |
| `events` | Fully usable events |
| `event_mae_mm`, `event_bias_mm` | Error of each event's total change |
| `alert_hits`, `alert_misses`, `alert_false` | 5 cm alert per event: actual ≥ 50 mm vs predicted ≥ 50 mm |
| `alert_pod` | hits ÷ (hits + misses): share of 5 cm events caught |
| `alert_far` | false ÷ (hits + false): share of alerts that were wrong |

### Line notes

- **24** `.assign(pred=pred)` aligns predictions to rows **by date**, so `pred` can cover more rows than `df`.
- **29** `include_groups=False` needs pandas ≥ 2.2 (hence `requirements.txt`).
- **35** an event counts only if every day in it is usable; a partly missing event would give a misleading total.
- **40–43** daily metrics use usable rows inside events only.
- **47–51** the alert works on event totals: a hit is both ≥ 50 mm, a miss is actual only, a false alarm is
  predicted only.
- **63–64** POD/FAR are `NaN` when undefined (no 5 cm events, or no alerts), rather than dividing by zero.

### Known limitation: days outside events are not scored

Daily metrics and alerts only look at days inside observed snowfall events. Usable days outside events,
about 75% of the table (train 1,060, val 353, test 407), are never scored. As a result:

- A prediction of snow on a day with no observed snowfall adds no error and no false alarm, so
  `alert_far` only counts false alarms **within** observed events and is understated.
- `correction_model.py` tunes on these metrics, so tuning can't see dry-day false alarms either.

On the current data the models do better than the baseline on those days (non-event test days:
`om_raw` MAE 6.9 mm and 20 days ≥ 10 mm; `gbm` MAE 6.1 mm and 7 days ≥ 10 mm), but the reports don't show it.
Kept as is for now; treat FAR and the val score as event-day measures.

---

## 5. `baselines.py` — the bar to beat

**Purpose:** Scores three simple predictions every model has to beat.

**Run:** `python baselines.py`

**Reads:** `data/processed/features.csv` (via `load_features`)

**Writes:** `data/processed/reports/baselines/metrics.csv` (per baseline × split), `events.csv`
(per baseline × event). Prints the fitted k and the metrics.

| Baseline | Prediction |
|---|---|
| `zero` | 0 every day |
| `om_raw` | `om_snowfall_mm` taken as depth gain |
| `om_scaled` | k × `om_snowfall_mm` |

### Functions

| Function | Lines | Does | Returns |
|---|---|---|---|
| `fit_k(train)` | 23–27 | Least-squares slope through 0 of `y_gain_mm` on `om_snowfall_mm`, usable train rows | float |
| `main()` | 30–50 | Fits k on train, builds the three predictions, scores them with `score_splits` and `event_totals`, saves and prints | — |

### Line notes

- **27** `k = Σ(x·y) / Σ(x²)` is the closed form for a line through the origin: the k that minimizes the
  squared error of y ≈ k·x. It's fit on train only, so val and test stay unseen.
- **39–40** `pd.concat({name: …}, names=[...])` stacks one table per baseline into one table with a
  `baseline` index level.

### Current results (test)

| Baseline | Daily MAE | Event MAE | POD | FAR |
|---|---|---|---|---|
| `zero` | 42.1 | 75.4 | 0.00 | — |
| `om_raw` | 33.6 | 50.1 | 0.69 | 0.25 |
| `om_scaled` | 34.8 | 52.7 | 0.69 | 0.18 |

`om_raw` is the best baseline. Scaling doesn't help because the error is which days get snow, not the
overall amount.

### Known issues

Inherits the `evaluate.py` limitation (dry days not scored).

---

## 6. `correction_model.py` — Module 8, two-part correction model

**Purpose:** Turns Open-Meteo inputs into expected daily depth gain at the station, in two parts:
does depth rise today, and by how much. Its predictions are the planned input to the Kalman filter.

**Run:** `python correction_model.py`

**Reads:** `data/processed/features.csv`

**Writes:**

| File | Contents |
|---|---|
| `data/processed/reports/correction/metrics.csv` | Per model (`om_raw`, `simple`, `gbm`) × split |
| `data/processed/reports/correction/events.csv` | Per model × event |
| `data/processed/reports/correction/settings.csv` | Best settings per family |
| `data/processed/predictions/correction_<family>.csv` | `p_rise`, `amount_mm`, `pred_mm`, `split`, `event_id`, `y_gain_mm` for every row |

### Settings

| Family | Parts | Grid | Combinations |
|---|---|---|---|
| `simple` | `LogisticRegression` + `Ridge`, both after `StandardScaler` | `C`: 0.01, 0.1, 1, 10 · `alpha`: 1, 10, 100, 300, 1000 | 20 |
| `gbm` | `HistGradientBoostingClassifier` + `HistGradientBoostingRegressor` | `learning_rate`: 0.01, 0.03, 0.1 · `max_depth`: 1, 2, 3 · `min_samples_leaf`: 3, 5, 10, 20 | 36 |

`gbm` fixed settings: `max_iter=200`, `early_stopping=False`, `random_state=0` (repeatable results).

### Functions

| Function | Lines | Does | Returns |
|---|---|---|---|
| `simple_parts(C, alpha)` | 38–41 | Builds the scaled logistic classifier and the scaled ridge regressor | (clf, reg) |
| `gbm_parts(learning_rate, max_depth, min_samples_leaf)` | 44–47 | Builds the two gradient-boosting models with the same settings | (clf, reg) |
| `fit(parts, train)` | 57–63 | Fits the classifier on all usable train rows (label: gain > 0) and the regressor on usable rise days only | (clf, reg) |
| `predict(parts, df)` | 66–75 | `p_rise`, `amount_mm`, `pred_mm` for rows with complete features; blank otherwise | DataFrame |
| `val_score(m)` | 79–81 | `daily_mae_mm + event_mae_mm` (equal weight) | float |
| `tune(build, grid, df)` | 84–96 | Fits every grid combination on train, scores it on val, picks the lowest `val_score` | (best settings dict, table of all results) |
| `main()` | 99–127 | For each family: tune, refit the best settings on train, predict all rows, save predictions. Then score `om_raw`, `simple`, `gbm` on all splits and save the reports | — |

### Line notes

- **39–40** `make_pipeline(StandardScaler(), …)` puts every feature on the same scale before the linear
  models, so the penalty (`C`, `alpha`) treats them equally. The scaler is fit on train inside the
  pipeline, so val and test statistics never leak in.
- **39** `max_iter=1000` gives logistic regression room to converge.
- **46** `early_stopping=False` makes the boosting use all 200 rounds instead of holding out part of train
  to stop early.
- **60–62** the classifier sees every usable train day; the regressor sees only rise days (`y > 0`), so it
  learns "how much, given it snowed" without being pulled toward 0 by dry days (about 10% of train rows
  are rise days).
- **70** `ok` = rows with every feature present; predictions are made for those rows, so `other` and
  unusable-target rows still get predictions (useful for the current winter).
- **72** `predict_proba(X)[:, 1]` = probability of the True class (depth rises).
- **73** `.clip(min=0)` stops the regressor from predicting negative gains.
- **74** `pred_mm = p_rise × amount_mm`: the expected gain. A 30% chance of 40 mm gives 12 mm.
- **88** `product(*grid.values())` walks every combination of the grid.
- **95** keeps only the setting keys (not the score columns) from the best row.
- **112** the final model is refit on **train only** with the best settings, not on train + val. Val stays
  a clean check of the chosen settings, at the cost of not training on the two most recent tuning winters.
- **117** `om_raw` is scored next to the models in the same tables for direct comparison.

### Current results

| Model | Best settings | Val daily / event MAE | Test daily / event MAE | Test POD / FAR |
|---|---|---|---|---|
| `om_raw` | — | 31.9 / 44.9 | 33.6 / 50.1 | 0.69 / 0.25 |
| `simple` | C = 10, α = 100 | 30.5 / 42.3 | 32.3 / 53.6 | 0.77 / 0.23 |
| `gbm` | lr 0.03, depth 2, leaf 3 | 30.3 / 37.9 | 32.5 / 51.5 | 0.77 / 0.17 |

Both models catch more 5 cm events with fewer false alarms and slightly lower daily error; event totals
don't beat `om_raw` on test yet. `gbm` reaches 23.2 mm daily MAE on train, which shows how much of the
train score comes from fitting the training winters.

### Known issues

- **Inherits the `evaluate.py` limitation.** Tuning (`val_score`) and the reports don't see dry-day false
  alarms, even though reducing those is a main reason for the two-part design.
- **Test is printed every run.** The metrics table includes test each time. To keep the test honest, choose
  and change settings by val only, and read test once at the end.
- Negative-target days (115 on event days) always count as error for these models; see `build_features.py`.

---

## Known issues — summary

| File | Issue | Impact | Status |
|---|---|---|---|
| `evaluate.py` | Days outside events not scored; FAR only within events | Reports and tuning miss dry-day false alarms | Documented, kept |
| `merge_daily.py` L97 | `obs_filled` misaligned outside FO's date range | Filled days could be marked unfilled | Not triggered yet |
| `merge_daily.py` L46 | Snowfall unit assumed cm | Silent 10× error if the API unit changed | Low |
| `analyze_raw.py` L89, L94 | Missing file → bare `IndexError` | Unclear error message | Low |
| `analyze_raw.py` L77 | Stray second docstring | Cosmetic | Low |
| `build_features.py` | Events crossing Oct 1 / May 31 truncated | One case, unscored | Low |
| `correction_model.py` | Test scored every run | Risk of tuning on test by eye | Process |