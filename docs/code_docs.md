# Code Documentation — analysis, merge, features and models

Covers `analyze_raw.py`, `merge_daily.py`, `build_features.py`, `evaluate.py`, `baselines.py` and
`correction_model.py`. Each section has: purpose, how to run, inputs/outputs, settings, a function
reference, line notes on the non-obvious parts, and known issues.

All scripts run from the project root (paths are relative). Line numbers refer to the files after the
2026-12-03 snowfall-target switch, with change-marker comments removed; `evaluate.py` includes the dry-day metrics.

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
| `TARGET` | `"y_snow_mm"` | Daily station snowfall (copy of `obs_snow_mm`) |
| `FEATURES` | 15 columns, Open-Meteo only | Model inputs (see below) |
| `KEEP` | `event_id`, `obs_*`, `cc_*` | Carried for scoring and testing, never inputs |

**`FEATURES`:** `om_snowfall_mm`, `om_prcp_mm`, `om_rain_mm`, `om_swe_mm`, `om_rain_frac`,
`om_temp_mean_c`, `om_temp_min_c`, `om_temp_max_c`, `om_temp_range_c`, `om_snow_hours`,
`om_snowfall_prev_mm`, `om_snowfall_next_mm`, `om_temp_mean_prev_c`, `season_sin`, `season_cos`

### Functions

| Function | Lines | Does | Returns |
|---|---|---|---|
| `load_daily(area)` | 59–68 | Reads stations, reads the area's Open-Meteo file (exits if missing), drops its first/last day, renames `om_fc_*` → `om_*`, left-joins onto station days | DataFrame |
| `mark_events(daily)` | 72–82 | Numbers snowfall events from `obs_snow_mm` | Series (`Int64`, `<NA>` outside events) |
| `add_features(df)` | 86–105 | Adds target, derived features, neighbour-day features, season terms, `event_id`, on the **full** daily table | DataFrame |
| `split_of(winter)` | 108–111 | Maps each winter to `train` / `val` / `test`, else `other` | Series |
| `build(area)` | 114–122 | `load_daily` → `add_features` → season and `FIRST_WINTER` filter → `winter`, `split`, `usable`, target, features, `KEEP` | DataFrame |
| `features_path(area)` | 126–129 | `features.csv` for the default area, `features_<area>.csv` otherwise | Path |
| `load_features(area)` | 133–136 | Reads a saved features file with `event_id` as `Int64` (for model scripts) | DataFrame |
| `summary(df)` | 139–148 | Per split: winters, rows, usable, events, snow days | str |
| `main()` | 151–162 | Builds, saves (rounded to 3 decimals), prints the summary; notes that non-default areas are for prediction only | — |

### Line notes

- **66** `om.iloc[1:-1]` drops the first and last Open-Meteo day, which can be partial (e.g. 2016-12-30).
- **67** `replace(f"{OM}_", "om_", 1)` renames only the prefix, so the feature names stay the same whichever
  source `OM` points at.
- **68** `how="left"` keeps every station day; days without Open-Meteo data get blank features.
- **75–82 `mark_events`**, step by step:
  - `snow` = station snowfall > 0 (missing counts as 0).
  - `day` = row position 0, 1, 2, …
  - `last_snow` = position of the most recent snow day (`ffill`); `next_snow` = position of the next one (`bfill`).
  - `gap = next_snow − last_snow − 1` = number of dry days between the surrounding snow days.
  - `inside` = a snow day, or a dry day in a gap of ≤ `MAX_GAP_DAYS`.
  - `start` = inside today but not yesterday; `cumsum()` numbers the events; `where(inside)` blanks the rest.
  - Example, days S D S D D S: day 1 sits in a 1-day gap (inside), days 3–4 in a 2-day gap (outside) →
    events `[0, 1, 2]` and `[5]`.
  - Event numbers run across the whole table, so every `event_id` is unique.
- **89** `y_snow_mm` = `obs_snow_mm`, the station's snow-board snowfall. A separate column name keeps
  `obs_snow_mm` in `KEEP` for `mark_events` and the Kalman validation run. It's never negative.
- **91** `om_swe_mm = (prcp − rain).clip(lower=0)`: frozen water, never negative from rounding.
- **92–93** `om_rain_frac` is 0 on dry days and blank when precip is missing.
- **96–98** shifts run on the full daily table **before** the season filter, so 1 October still sees
  30 September as its previous day.
- **100–102** `day_of_year / 365.25` → angle; `sin` / `cos` place each day on a circle so 31 Dec and 1 Jan
  are neighbours.
- **116** keeps Oct–May of winters ≥ 2016.
- **119** `usable` requires the target and **all** features present. Oct–Dec 2016 has no `om_fc` data,
  so those rows are unusable (accepted: 1,367 of 1,459 train rows usable).

### Known issues

- **Season-edge events are truncated.** Events are numbered on the full table, then rows outside Oct–May
  are dropped. An event spanning 30 Sep → 1 Oct (or 31 May → 1 Jun) keeps only its in-season days, so its
  total is short. Currently one case: event 214 on 2026-10-01, split `other`, not scored.
- **Snow days are a subset of events by construction.** Every day with station snowfall is inside an event,
  so every day outside an event has a target of 0. That's what makes the dry-day metrics in `evaluate.py`
  a clean false-snow measure.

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
`df` is the features table (`load_features()`); `pred` is a Series of predicted daily snowfall (mm) on
the same index.

### Settings

| Name | Value | Meaning |
|---|---|---|
| `ALERT_MM` | 50 | 5 cm alert threshold, applied to **event totals** |
| `DRY_SNOW_MM` | 10 | A dry-day prediction ≥ 1 cm counts as a false snow day |

### Functions

| Function | Lines | Does | Returns |
|---|---|---|---|
| `event_totals(df, pred)` | 23–36 | Per event: split, winter, start date, days, actual and predicted total snowfall. Events with any unusable day are dropped | DataFrame (index `event_id`) |
| `score(df, pred)` | 39–73 | Metrics for one set of rows (usually one split) | dict |
| `score_splits(df, pred, splits)` | 76–79 | `score()` for train, val, test | DataFrame (one row per split) |

**`score()` keys**

| Key | Meaning |
|---|---|
| `event_days` | Usable days inside events (the days daily metrics use) |
| `daily_mae_mm`, `daily_bias_mm` | Error of daily snowfall on those days |
| `events` | Fully usable events |
| `event_mae_mm`, `event_bias_mm` | Error of each event's total snowfall |
| `alert_hits`, `alert_misses`, `alert_false` | 5 cm alert per event: actual ≥ 50 mm vs predicted ≥ 50 mm |
| `alert_pod` | hits ÷ (hits + misses): share of 5 cm events caught |
| `alert_far` | false ÷ (hits + false): share of alerts that were wrong (within events) |
| `dry_days` | Usable days outside every event (station saw no snow) |
| `dry_mae_mm` | Error on dry days; the target is 0 there, so this is the mean predicted snowfall |
| `dry_false_days` | Dry days with a prediction ≥ `DRY_SNOW_MM` (1 cm) |
| `all_bias_mm` | Bias over every usable day: the honest overall under- or over-count |

### Line notes

- **25** `.assign(pred=pred)` aligns predictions to rows **by date**, so `pred` can cover more rows than `df`.
- **30** `include_groups=False` needs pandas ≥ 2.2 (hence `requirements.txt`).
- **36** an event counts only if every day in it is usable; a partly missing event would give a misleading total.
- **41–44** daily metrics use usable rows inside events only.
- **48–52** the alert works on event totals: a hit is both ≥ 50 mm, a miss is actual only, a false alarm is
  predicted only.
- **54–55** `dry = ~ev_days` marks usable days outside events; `err_all` is the error on every usable day.
- **67–68** POD/FAR are `NaN` when undefined (no 5 cm events, or no alerts), rather than dividing by zero.
- **69–72** dry-day and all-day keys. They are reported, not used in tuning (`val_score` is unchanged).

### Reading the metrics

- **Event-day bias is always negative for an expected-value prediction.** Event days are chosen *because*
  the station saw snow, which picks days where snowfall beat the inputs. On test, `gbm` shows −11.6 mm on
  event days but only −1.2 mm over all days (`all_bias_mm`). Use `all_bias_mm` for the real under-count.
- **`alert_far` only counts false alarms inside observed events.** Snow predicted on days the station saw
  none shows up in `dry_false_days` instead.
- **Tuning still uses event-day metrics only.** `correction_model.py`'s `val_score` is
  `daily_mae_mm + event_mae_mm`; dry-day metrics are reported so false snow days are visible, but they
  don't steer the settings search. Adding `dry_mae_mm` to `val_score` would be the next step if dry-day
  accuracy should count in model choice.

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
| `om_raw` | `om_snowfall_mm` taken as station snowfall |
| `om_scaled` | k × `om_snowfall_mm` |

### Functions

| Function | Lines | Does | Returns |
|---|---|---|---|
| `fit_k(train)` | 23–27 | Least-squares slope through 0 of `y_snow_mm` on `om_snowfall_mm`, usable train rows | float |
| `main()` | 30–50 | Fits k on train, builds the three predictions, scores them with `score_splits` and `event_totals`, saves and prints | — |

### Line notes

- **27** `k = Σ(x·y) / Σ(x²)` is the closed form for a line through the origin: the k that minimizes the
  squared error of y ≈ k·x. It's fit on train only, so val and test stay unseen.
- **39–40** `pd.concat({name: …}, names=[...])` stacks one table per baseline into one table with a
  `baseline` index level.

### Current results (test)

| Baseline | Daily MAE | Event MAE | POD | FAR | Dry-day MAE | Dry false days | All-day bias |
|---|---|---|---|---|---|---|---|
| `zero` | 44.2 | 109.2 | 0.00 | — | 0.00 | 0 | −7.2 |
| `om_raw` | 27.5 | 58.5 | 0.83 | 0.17 | 1.61 | 20 | −1.8 |
| `om_scaled` | 26.2 | 54.7 | 0.83 | 0.23 | 1.78 | 25 | −1.2 |

k = 1.108: Open-Meteo under-counts station snowfall by about 10% on the train winters. Scaling lowers the
error a little and the bias more, but adds dry-day false snow days, because it scales up Open-Meteo's
false alarms too.


---

## 6. `correction_model.py` — Module 8, two-part correction model

**Purpose:** Turns Open-Meteo inputs into expected daily station snowfall, in two parts:
does it snow today, and how much. Its predictions are the planned snowfall input to the Kalman filter.

**Run:** `python correction_model.py`

**Reads:** `data/processed/features.csv`

**Writes:**

| File | Contents |
|---|---|
| `data/processed/reports/correction/metrics.csv` | Per model (`om_raw`, `simple`, `gbm`) × split |
| `data/processed/reports/correction/events.csv` | Per model × event |
| `data/processed/reports/correction/settings.csv` | Best settings per family |
| `data/processed/predictions/correction_<family>.csv` | `p_snow`, `amount_mm`, `pred_mm`, `split`, `event_id`, `y_snow_mm` for every row |

### Settings

| Family | Parts | Grid | Combinations |
|---|---|---|---|
| `simple` | `LogisticRegression` + `Ridge`, both after `StandardScaler` | `C`: 0.01, 0.1, 1, 10 · `alpha`: 0.01, 0.1, 1, 10, 100 | 20 |
| `gbm` | `HistGradientBoostingClassifier` + `HistGradientBoostingRegressor` | `learning_rate`: 0.03, 0.1, 0.2 · `max_depth`: 2, 3, 4 · `min_samples_leaf`: 5, 10, 20, 40 | 36 |

The grids were widened once (2026-12-03) because the first winners sat at the grid edges.

`gbm` fixed settings: `max_iter=200`, `early_stopping=False`, `random_state=0` (repeatable results).

### Functions

| Function | Lines | Does | Returns |
|---|---|---|---|
| `simple_parts(C, alpha)` | 38–41 | Builds the scaled logistic classifier and the scaled ridge regressor | (clf, reg) |
| `gbm_parts(learning_rate, max_depth, min_samples_leaf)` | 44–47 | Builds the two gradient-boosting models with the same settings | (clf, reg) |
| `fit(parts, train)` | 59–65 | Fits the classifier on all usable train rows (label: snowfall > 0) and the regressor on usable snow days only | (clf, reg) |
| `predict(parts, df)` | 68–77 | `p_snow`, `amount_mm`, `pred_mm` for rows with complete features; blank otherwise | DataFrame |
| `val_score(m)` | 82–84 | `daily_mae_mm + event_mae_mm` (equal weight; dry-day metrics not included) | float |
| `tune(build, grid, df)` | 87–99 | Fits every grid combination on train, scores it on val, picks the lowest `val_score` | (best settings dict, table of all results) |
| `main()` | 102–130 | For each family: tune, refit the best settings on train, predict all rows, save predictions. Then score `om_raw`, `simple`, `gbm` on all splits and save the reports | — |

### Line notes

- **39–40** `make_pipeline(StandardScaler(), …)` puts every feature on the same scale before the linear
  models, so the penalty (`C`, `alpha`) treats them equally. The scaler is fit on train inside the
  pipeline, so val and test statistics never leak in.
- **39** `max_iter=1000` gives logistic regression room to converge.
- **46** `early_stopping=False` makes the boosting use all 200 rounds instead of holding out part of train
  to stop early.
- **62–64** the classifier sees every usable train day; the regressor sees only snow days (`y > 0`), so it
  learns "how much, given it snowed" without being pulled toward 0 by dry days (268 of 1,367 usable train
  rows, about 20%, are snow days).
- **72** `ok` = rows with every feature present; predictions are made for those rows, so `other` and
  unusable-target rows still get predictions (useful for the current winter).
- **74** `predict_proba(X)[:, 1]` = probability of the True class (it snows).
- **75** `.clip(min=0)` stops the regressor from predicting negative snowfall.
- **76** `pred_mm = p_snow × amount_mm`: the expected snowfall. A 30% chance of 40 mm gives 12 mm.
- **91** `product(*grid.values())` walks every combination of the grid.
- **98** keeps only the setting keys (not the score columns) from the best row.
- **115** the final model is refit on **train only** with the best settings, not on train + val. Val stays
  a clean check of the chosen settings, at the cost of not training on the two most recent tuning winters.
- **106** `om_raw` is scored next to the models in the same tables for direct comparison.

### Current results

| Model | Best settings | Val daily / event MAE | Test daily / event MAE | Test POD / FAR |
|---|---|---|---|---|
| `om_raw` | — | 27.5 / 66.6 | 27.5 / 58.5 | 0.83 / 0.17 |
| `simple` | C = 0.1, α = 0.1 | 26.4 / 58.9 | 23.9 / 52.6 | 0.92 / 0.15 |
| **`gbm`** | lr 0.2, depth 3, leaf 5 | **25.6 / 55.6** | **22.6 / 45.6** | 0.92 / 0.08 |

| Test, dry days (407) | Dry-day MAE | Dry false days (≥ 1 cm) | All-day bias |
|---|---|---|---|
| `om_raw` | 1.61 | 20 | −1.8 |
| `simple` | 0.92 | 8 | −1.4 |
| `gbm` | 0.88 | 11 | −1.2 |

- `gbm` is chosen on val (score 81.2 vs `simple` 85.3) and carried forward. On test it cuts error vs `om_raw`
  by ~18% daily and ~22% per event.
- Both models roughly halve dry-day false snow days.
- Alert differences are one event (12 test events reach 5 cm).
- `gbm` reaches 2.8 mm daily MAE and POD 1.00 on train: it largely memorizes the training winters. Its
  `learning_rate` (0.2) is at the top of the grid, but the val gain over 0.1 was within noise, so the search
  stopped there. Adding `max_iter` to the grid is the way to try a less overfit `gbm`

**Val scale (2026-12-06):** `fit_scale()` fits k on usable val event days (least squares through 0) and
`main()` multiplies `pred_mm` by it; the unscaled value is kept as `pred_raw_mm`, and k is saved in
`settings.csv` (`gbm` 1.206, `simple` 1.231). Test `gbm`: event MAE 45.6 → 41.6, all 12 test 5 cm events
caught. Val now picks the settings and fits k, so test is the only independent result.


### Known issues

- **Tuning ignores dry days.** Tested 2026-12-06: adding `dry_mae_mm` to `val_score` (any weight) picks the
  same settings, so it was left out.
- **Test is printed every run.** The metrics table includes test each time. To keep the test honest, choose
  and change settings by val only, and read test once at the end.


## 7. `kf_params.py` — Module 9, Kalman depth model parameters

Least-squares fit on train of daily depth change = A·snow − melt·max(tmax, 0) − settle_c − settle_k·depth
(melt and settling only with snow on the ground). R = inch rounding (25.4²/12); Q = residual variance − 2R;
Q_model adds A² × the `gbm` val snowfall error variance. Output `data/processed/kf_params.json`.

## 8. `kalman_daily.py` — Module 10, standard Kalman filter

| Function | Role |
|---|---|
| `predict` | One day forward: F = 1 − settle_k with snow on the ground; input = A·snow − melt − settle_c; clip at 0 |
| `update` | K = P / (P + R); blend with station depth |
| `run` | Season reset on date gaps; skips updates on missing or airport-filled depth; open-loop track inside events |

Runs `station`, `gbm`, `gbm_obsT`; writes `predictions/kalman_<run>.csv` and `reports/kalman/metrics_<run>.csv`.

`SNOW_DAY_MM = 2.5`: in the `gbm` runs, Q_model applies only on days with `pred_mm` ≥ 2.5 mm (0.1 in, the
smallest station snowfall). `forecast.py` and `season_demo.py` import it.


## 9. `forecast.py` — Module 11, 7-day forecast (terminal)

| Function | Role |
|---|---|
| `choose_location` | Saved locations (private ones marked) or typed lat/lon; warns beyond 50 km from the Forecast Office |
| `fetch_hourly` | Open-Meteo Forecast API from the last station reading to 9 days ahead; local hour-start index; `temp_start_c` = previous hour's reading |
| `daily_weather` / `predict_snowfall` | Same daily columns and `add_features` as training; `gbm` refit on train × saved scale |
| `roll_depth` | `kalman_daily.predict` from the start depth (station, or `--depth`), no updates |
| `split_hours` | Spreads each day's snow, melt and settling over its hours; the last hour ends at the daily depth |
| `show_forecast` | One location: fetch, tables, hourly prompt; returns `b` or `q` |
| `main` | Fits the model once, then loops locations until `q`; `--location` / `--depth` apply to the first only |

## 10. `season_demo.py` — Module 12, season replay

| Function | Role |
|---|---|
| `predictions` | `current`: fit on train × 1.206. `refit`: scale fit on 2024-25 from a 2016-23 fit, then refit on 2016-25 |
| `season_rows` | Winter 2026 from the first station snowfall to the last day with weather and station depth |
| `daily_runs` | Every morning: yesterday's station depth → 7 days (`kalman_daily.predict`), plus persistence |
| `filtered_season` | `kalman_daily.run` over the season per model |
| `score_runs` / `summary` | MAE and bias by lead (all days and snow on the ground), next-day SHOVEL hits / misses / false |
| `chart` | Depth vs station with ±1σ; MAE by lead vs persistence → `season_demo.png` |

---

## Known issues — summary

| File | Issue | Impact | Status |
|---|---|---|---|
| `evaluate.py` / `correction_model.py` | Dry days not in `val_score` | Tested: same settings chosen | Closed |
| `build_features.py` | Last weather day dropped as partial | Day before it has no next-day feature (replay: 3 Dec) | Low |
| `forecast.py` | Start depth is the station's, local weather after | Local Open-Meteo errors carry into the yard (spot check 6 Dec) | Use `--depth` |
| `correction_model.py` | Snow vs rain judged by daily temperature | Warm-day snow under-predicted (19 Nov 2026) | Future work |
| `merge_daily.py` L97 | `obs_filled` misaligned outside FO's date range | Filled days could be marked unfilled | Not triggered yet |
| `merge_daily.py` L46 | Snowfall unit assumed cm | Silent 10× error if the API unit changed | Low |
| `analyze_raw.py` L89, L94 | Missing file → bare `IndexError` | Unclear error message | Low |
| `analyze_raw.py` L77 | Stray second docstring | Cosmetic | Low |
| `build_features.py` | Events crossing Oct 1 / May 31 truncated | One case, unscored | Low |
| `correction_model.py` | Test scored every run | Risk of tuning on test by eye | Process |


