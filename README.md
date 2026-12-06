# Snow Depth Prediction — Anchorage

Model project predicting daily snowfall and snow depth for **Anchorage, Alaska** (down to a single yard),
to drive shovel and road-hazard advisories. Model first, plus a simple terminal 7-day forecast program (`forecast.py`).

The planned model has two parts that work in sequence:

1. **Snowfall-correction model** (`correction_model.py`). Open-Meteo weather is the only input that
   exists for future days and any coordinate, but its own snowfall is unreliable: it shows snow on many dry
   days, under-counts by about 10%, and uses a fixed 7:1 snow-to-water ratio. The correction model learns from
   the Forecast Office's snow-board records to turn Open-Meteo weather into **expected station snowfall** for
   each day: the chance of snow times the amount if it snows.
2. **Kalman filter on snow depth** (`kf_params.py`, `kalman_daily.py`). It tracks depth on undisturbed
   ground day by day: yesterday's depth + snowfall × a snowfall-to-depth factor (0.91, fit by `kf_params.py`) − settling − melt.
   Station snowfall feeds it for past days and the correction model for future days. Whenever a station depth
   reading exists, the filter moves its estimate toward it, weighted by how much it trusts each side. The
   output is depth with an error range that widens for forecast days.

Snowfall drives the shovel advisory (new snow on a cleared surface, 5 cm alert). Depth drives the yard-depth
and road-hazard side.

This document covers the data pipeline
(ingest → merge → features), the shared scoring, the baselines and the correction model.

---

## Contents

1. [Setup](#setup)
2. [Project layout](#project-layout)
3. [Quick start](#quick-start)
4. [Modules](#modules)
5. [Helpers](#helpers)
6. [Version control](#version-control)
7. [Output schemas](#output-schemas)
8. [Data findings & decisions](#data-findings--decisions)
9. [Troubleshooting](#troubleshooting)
10. [Roadmap](#roadmap)
11. [Data sources](#data-sources)

---

## Setup

**Requirements:** Python 3.10+

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

| Package | Used by | Purpose |
|---|---|---|
| `requests` | all ingest scripts | HTTP downloads |
| `pandas` (≥ 2.2) | every module | tables, time series, CSV I/O (`evaluate.py` needs 2.2+) |
| `scikit-learn` | `correction_model.py` | classifiers and regressors |
| `matplotlib` | — | kept for charts; no plotting script at the moment |

No API keys needed. All sources are free/public (Open-Meteo free tier is non-commercial).

---

## Project layout

```
base_dir/
├── README.md
├── requirements.txt
├── .gitignore                     # see "Version control"
├── changelogs/                    # CHANGELOG_<date>.md per work session
│
├── ingest_update.py               # shared update mode (--start-year / --full) for the ingest scripts
├── ingest_ghcnd.py                # Module 1  – GHCN-Daily stations (incl. CoCoRaHS AK-AB-52)
├── ingest_ghcnh.py                # Module 1b – GHCN-Hourly airport obs
├── ingest_openmeteo/              # Module 2  – Open-Meteo (run as python ingest_openmeteo/<script>.py)
│   ├── ingest_om.py               #   runs the three scripts below in one go
│   ├── ingest_om_archive.py       #   2a – Historical Weather API
│   ├── ingest_om_hist_forecast.py #   2b – Historical Forecast API (current model input)
│   ├── ingest_om_forecast.py      #   2c – Forecast API (live, for prediction time)
│   └── openmeteo_common.py        #   shared requests, cleaning, area selection (reads config/), saving
│
├── hourly_clean_depth.py          # GHCNh hourly snow-depth cleaning (used by merge_daily.py)
├── merge_daily.py                 # Module 5  – all sources onto daily timelines
├── build_features.py              # Module 6  – modeling table (target, features, events, splits)
├── evaluate.py                    # Module 7  – shared scoring for every model
├── baselines.py                   # Module 7  – baselines every model must beat
├── correction_model.py            # Module 8  – two-part snowfall correction model
├── kf_params.py                   # Module 9  – fit Kalman depth model (A, melt, settling, Q, R)
├── kalman_daily.py                # Module 10 – standard Kalman filter on daily depth (station / gbm runs)
├── forecast.py                    # Module 11 – 7-day forecast for one location (terminal, daily + hourly)
├── season_demo.py                 # Evaluation – out-of-time replay of the current winter (evaluation)
├── manual_location_input.py       # helper – named coordinates
├── manual_location_input.py       # helper – named coordinates
├── analyze_raw.py                 # helper – read-only raw data checks
│
├── config/
│   ├── default_locations.json     # station points (airport, Forecast Office, CoCoRaHS); edit by hand
│   ├── locations.json             # shareable areas; written by manual_location_input.py
│   └── locations_private.json     # private areas (e.g. home); gitignored
│
└── data/
    ├── DATA_SOURCES.md            # fetched fields vs what each source offers
    ├── source_docs/               # GHCN-Daily, GHCNh and Open-Meteo reference PDFs
    ├── raw/
    │   ├── ghcnd/                 # <station_id>_<name>.csv
    │   ├── ghcnh/                 # <station_id>_<name>_hourly.csv
    │   └── openmeteo/
    │       ├── archive/               # archive_<area>_hourly.csv
    │       ├── historical_forecast/   # historical_forecast_<area>_hourly.csv
    │       └── live_forecast/         # live_forecast_<area>_hourly.csv
    └── processed/
        ├── daily_stations.csv                 # merge_daily.py
        ├── ghcnh_airport_depth_clean.csv      # merge_daily.py (hourly depth with flags)
        ├── om/<area>/daily_om_archive_<area>.csv
        ├── om/<area>/daily_om_forecast_<area>.csv
        ├── features.csv                       # build_features.py (features_<area>.csv for other areas)
        ├── predictions/correction_<family>.csv
        └── reports/
            ├── station_vs_om_comparison/      # merge_daily.py
            ├── baselines/                     # baselines.py
            └── correction/                    # correction_model.py
```

`base_dir/` is the project's root folder (the one holding this README). All paths are relative:
**run every script from `base_dir/`**, including the Open-Meteo scripts in their subfolder
(`python ingest_openmeteo/ingest_om.py`).

---

## Quick start

The raw and processed CSVs are committed, so after cloning you can start at step 3.
Steps 1–2 only refresh the data.

```bash
# 1. Add your own areas (optional; the station points in config/default_locations.json are always used)
python manual_location_input.py

# 2. Update the data (update mode: only fetches the recent month and merges)
python ingest_ghcnd.py
python ingest_ghcnh.py
python ingest_openmeteo/ingest_om.py              # shareable areas
python ingest_openmeteo/ingest_om.py --private    # private areas only
python analyze_raw.py                             # optional sanity checks

# 3. Daily timelines
python merge_daily.py

# 4. Modeling table
python build_features.py

# 5. Models
python baselines.py
python correction_model.py
python kf_params.py                               # -> data/processed/kf_params.json
python kalman_daily.py                            # -> predictions/kalman_*.csv, reports/kalman/

# 6. 7-day forecast (refresh station data first: ingest_ghcnd.py + merge_daily.py)
python forecast.py                                # menu: day no., a = all, b = back, q = quit
                                                  # --location <key>; --depth <cm> start from a measurement;
                                                  # --file <csv> --today <date> offline

# 7. Season replay (refresh first: ingest_ghcnd.py + ingest_om_hist_forecast.py + merge_daily.py)
python season_demo.py                             # -> reports/season_demo/ (CSVs + season_demo.png)
---

## Modules

### Update mode — `ingest_update.py`

Shared by `ingest_ghcnd.py`, `ingest_ghcnh.py`, `ingest_om_archive.py` and `ingest_om_hist_forecast.py`.
The live forecast (`ingest_om_forecast.py`) is a rolling window and always overwrites its file.

| Command | Saved file exists | No saved file |
|---|---|---|
| no flags | **Update**: fetch from the year of (last date − 30 days), merge | Full fetch from 2000 |
| `--start-year YYYY` | Update from YYYY, older rows kept | Full fetch from YYYY |
| `--full` | Fetch from `--start-year` (default 2000) and **replace** the file | Same |

- On the same timestamp, fetched rows win; empty fetched rows never overwrite saved values; saved rows are never dropped.
- The 30-day overlap (`OVERLAP_DAYS`) picks up late reports and quality-check revisions.
- If a fetch fails, nothing is written and the saved file is unchanged.

---

### Module 1 — `ingest_ghcnd.py` (GHCN-Daily)

Daily station observations from the NCEI Access Data Service.

| Station | ID | Role |
|---|---|---|
| Anchorage Forecast Office | `USC00500275` | **Primary** ground truth |
| Ted Stevens Intl Airport | `USW00026451` | Gap-filler for the primary |
| Anchorage 4.7 SSW (CoCoRaHS AK-AB-52) | `US1AKAB0052` | Independent held-out test site, 30 Sep 2015 → now; no temperature |

- Elements (saved under their GHCN names, metric units): `SNWD` snow depth, `SNOW` new snowfall,
  `PRCP` precipitation, `WESF` water equivalent of new snowfall, `WESD` water equivalent of snow on
  the ground, `TMAX`, `TMIN`.
- Values with a non-blank NOAA quality flag are set to NaN.
- Every calendar day gets a row; missing days are explicit NaN.
- Downloads year by year to avoid timeouts.

```bash
python ingest_ghcnd.py [--start-year 2000] [--end-year 2026] [--full]
```

**Output:** `data/raw/ghcnd/<station_id>_<name>.csv`

---

### Module 1b — `ingest_ghcnh.py` (GHCN-Hourly)

Hourly airport observations (successor to NOAA's ISD). Used for **storm timing**, **hourly temperature**,
the **freezing-precipitation flag** and **hourly snow depth**.

| Station | ID | Role |
|---|---|---|
| Ted Stevens Intl Airport | `USW00026451` | Only hourly source |

- **Quality control:** keeps legacy ISD pass/accepted codes `"", 0, 1, 4, 5, 9, A, I, P`; masks everything else.
  `'5.0'` and `'5'` are normalized to the same code. Prints the codes it finds before masking.
- **Duplicate reports** at the same timestamp are merged (first non-null value; worst weather wins).
- **Weather flags** from present-weather codes (`METAR:WMO`, e.g. `-SN:03`):
  - `snow_intensity`: 0 none · 1 light (`-SN`) · 2 moderate (`SN`) · 3 heavy (`+SN`). Blowing/drifting snow excluded.
  - `freezing_precip`: `FZRA`, `FZDZ`, `PL`.
- **Hourly collapse:** routine reports come at ~:53 with specials in between carrying *accumulated* precip.
  Each window (prev :53, this :53] is labeled with the next top of the hour; **max** precip in the window
  = hourly total. Labels are *hour-ending*.

```bash
python ingest_ghcnh.py [--start-year 2000] [--end-year 2026] [--full]
```

**Output:** `data/raw/ghcnh/USW00026451_ted_stevens_airport_hourly.csv`

---

### Module 2 — `ingest_openmeteo/` (Open-Meteo)

Hourly model data, one script per API. All three share `openmeteo_common.py`, so their outputs have
identical columns (the API's own variable names and units).

| Script | API | Default period | Output |
|---|---|---|---|
| `ingest_om_archive.py` (2a) | Historical Weather — `archive-api.open-meteo.com/v1/archive` | 2000 → 6 days ago | `data/raw/openmeteo/archive/archive_<area>_hourly.csv` |
| `ingest_om_hist_forecast.py` (2b) | Historical Forecast — `historical-forecast-api.open-meteo.com/v1/forecast` | 2000 → yesterday (data only exists from 2016, full from 2017) | `data/raw/openmeteo/historical_forecast/historical_forecast_<area>_hourly.csv` |
| `ingest_om_forecast.py` (2c) | Forecast (live) — `api.open-meteo.com/v1/forecast` | 1 day back + 7 days ahead | `data/raw/openmeteo/live_forecast/live_forecast_<area>_hourly.csv` |
| `ingest_om.py` | runs 2a → 2b → 2c | — | — |

- **Historical forecast (2b)** is the current model input (`build_features.py`, `OM = "om_fc"`). At the station
  points it is identical to the archive every day from 2017, so the two are interchangeable there.
- **Live forecast (2c)** is what the model reads at prediction time. Each run overwrites the file and adds
  `fetched_utc` (when the forecast was pulled).

**Which areas are fetched**

| Run | Areas |
|---|---|
| no option | `config/default_locations.json` + `config/locations.json` |
| `--private` | `config/locations_private.json` only |
| `--areas a b` | only those names, from the set above; a private name is rejected without `--private`, and a shareable one with it |

Default station points: `airport`, `forecast_office`, `anchorage_4_7_ssw`. A name in `locations.json` or
`locations_private.json` that matches a default is ignored. `openmeteo_common.py` reads these files itself,
so if a location file is renamed, update its path in both `openmeteo_common.py` and `manual_location_input.py`.

**Processing (all three scripts)**

- Variables: `temperature_2m`, `dew_point_2m`, `relative_humidity_2m`, `precipitation`, `rain`, `snowfall` (cm),
  `snow_depth` (m), `weather_code`, `cloud_cover`. Units are converted later, in `merge_daily.py`.
- WMO weather codes mapped to the GHCNh `snow_intensity` scale (71/77/85 → 1, 73 → 2, 75/86 → 3);
  freezing codes 56/57/66/67.
- Archive and historical forecast are requested one calendar year at a time, with a 10 s pause between years.
- **Rate limiting:** on HTTP 429 waits 65 s × attempt, 3 attempts in total.
- **Failures are skipped, not fatal:** a failed year prints `skipped: …`; an area with no data prints
  `skipping area: …`; the run continues.
- **Snow depth is saved but not used downstream** (see "Data findings & decisions").

```bash
python ingest_openmeteo/ingest_om.py                          # all three scripts, shareable areas
python ingest_openmeteo/ingest_om.py --private                # all three scripts, private areas
python ingest_openmeteo/ingest_om_archive.py --areas airport --start-year 2016
python ingest_openmeteo/ingest_om_archive.py --full           # full re-fetch
python ingest_openmeteo/ingest_om_forecast.py --forecast-days 3 --past-days 2   # 1–16 / 0–92
python ingest_openmeteo/ingest_om_forecast.py --private --areas my_yard
```

`ingest_om.py` accepts only `--private` and runs updates by default; for a full re-fetch, run each script
with `--full`. It runs each script in its own process, prints a summary (status and minutes per script),
and exits with code 1 if any failed. A script still reports `ok` when it skipped years or areas, so check
its output for `skipped` lines.

---

### Hourly depth cleaning — `hourly_clean_depth.py`

`clean_snow_depth(h, daily_snwd)` adds `snow_depth_clean` and `depth_flag` to the GHCNh airport table,
keeping the original `snow_depth`. Called by `merge_daily.py`. Rules, in order:

| Flag | Rule | Setting |
|---|---|---|
| `early` | Before 2013: whole winters off by a steady factor | `FIRST_RELIABLE_YEAR = 2013` |
| `impossible` | < 0 or > 2,000 mm | `MAX_DEPTH_MM = 2000` |
| `spike` | One reading jumps > 75 mm from both neighbours, the neighbours agree, both within 12 h | `SPIKE_MM = 75`, `MAX_GAP_H = 12` |
| `off_daily` | Day median > 150 mm from the daily airport depth on that day **and** the next | `DISAGREE_MM = 150` |
| `bad_month` | ≥ 50% of a month's checked days are `off_daily` | `BAD_MONTH_SHARE = 0.5` |

Hours without a reading stay blank and are never carried forward. From 2013 on, 99.8% of readings are
kept, and end-of-day depth vs daily depth has a 6.7 mm average error (r = 0.998).

---

### Module 5 — `merge_daily.py` (daily timelines)

Puts every source on **Anchorage local calendar days** from 2015-01-01, in one file per source group.
All files share the `date` index, so they join on it.

| File | Contents |
|---|---|
| `data/processed/daily_stations.csv` | GHCN-Daily (Forecast Office + airport fill, CoCoRaHS) + GHCNh airport daily rollups |
| `data/processed/om/<area>/daily_om_archive_<area>.csv` | Open-Meteo archive, one folder per area |
| `data/processed/om/<area>/daily_om_forecast_<area>.csv` | Open-Meteo historical forecast, one folder per area |
| `data/processed/ghcnh_airport_depth_clean.csv` | Hourly airport depth with cleaning flags |
| `data/processed/reports/station_vs_om_comparison/` | `report_<area>.txt`, `snowfall_per_winter_<area>.csv`, `temp_per_winter_<area>.csv` |

- **Ground truth (`obs_*`):** Forecast Office, gaps filled from the airport; `obs_filled` marks filled
  depth days. `obs_snwd_swe_mm` is Forecast Office WESD only.
- **CoCoRaHS (`cc_*`):** held-out test site. 24-hour totals (snowfall, precipitation, snowfall water)
  are **moved back one day** (07:00 readings describe mostly the day before). Depth is not shifted.
- **Airport hourly (`ap_*`):** temperature, precipitation, hours of snow, strongest snow intensity,
  hours of freezing precipitation, hours reported, and cleaned end-of-day depth.
- **Open-Meteo (`om_arch_*`, `om_fc_*`):** daily snowfall (cm → mm), precipitation, rain, temperature and
  hours of snow. **Snow depth is deliberately excluded.**
- **Hour-ending fix:** hourly timestamps step back one hour before grouping by day.
- **Hour counts** (`*_snow_hours`, `ap_freezing_hours`) are blank, not 0, on days with no reported hours.
- Each file is trimmed to its own first/last day with data. The first and last Open-Meteo day can hold only
  some hours (`build_features.py` drops them).
- `winter` (only in `daily_stations.csv`) labels each day by the year its winter started (Jan 2025 → 2024).
- The station-vs-Open-Meteo report (coverage, snowfall and temperature per winter) is printed and saved.

```bash
python merge_daily.py                    # stations + every area with raw files; report vs forecast_office
python merge_daily.py --area uaa_ecb     # stations + one area; report vs that area
python merge_daily.py --compare airport  # report against another area
```

---

### Module 6 — `build_features.py` (modeling table)

Turns the daily files into the table every model reads. Other scripts import `TARGET`, `FEATURES`,
`SPLITS`, `FIRST_WINTER`, `OM` and `load_features` from here, so every model uses the same table and split.

- **Inputs:** `daily_stations.csv` left-joined with `om/<area>/daily_om_forecast_<area>.csv`
  (`OM = "om_fc"`, renamed to `om_*`). First and last Open-Meteo day dropped (partial).
- **Rows:** October–May, winters 2016 onward.
- **Target (`y_snow_mm`):** station snowfall that day (`obs_snow_mm`, snow-board measurement). Switched from
  daily depth change on 2026-12-03; see `changelogs/CHANGELOG_2026-12-03_snowfall_target.md`.
- **Features (`FEATURES`, 15 columns, Open-Meteo only):** snowfall, precipitation, rain, snow water
  (`om_swe_mm` = precip − rain), rain share, temperature (mean/min/max/range), hours of snow, previous and
  next day's snowfall, previous day's temperature, and `season_sin` / `season_cos` (position in the calendar year).
- **Events (`event_id`):** consecutive days with station snowfall; up to `MAX_GAP_DAYS = 1` dry day inside
  keeps the event going. Used for per-event scoring.
- **Kept for testing only (never features):** `obs_snwd_mm`, `obs_snow_mm`, `obs_tmax_c`, `obs_filled`,
  `cc_snwd_mm`, `cc_snow_mm`.
- **Split by whole winters**, so no storm is divided between sets:

| Split | Winters | Rows | Usable | Events | Snow days | Total snowfall |
|---|---|---|---|---|---|---|
| `train` | 2016–2021 | 1,459 | 1,367 | 117 | 283 | 1,155 cm |
| `val` | 2022–2023 | 487 | 487 | 42 | 118 | 607 cm |
| `test` | 2024–2025 | 486 | 486 | 32 | 72 | 349 cm |
| `other` | current winter | — | — | — | — | — |

- `usable` = target and every feature present. Most unusable train rows are Oct–Dec 2016, before the
  historical forecast starts.

```bash
python build_features.py                  # forecast_office point (training; matches obs_*)
python build_features.py --area uaa_ecb   # Open-Meteo inputs at another area (prediction only)
```

**Output:** `data/processed/features.csv` (default area) or `data/processed/features_<area>.csv`

---

### Module 7 — `evaluate.py` + `baselines.py` (scoring and baselines)

`evaluate.py` is the shared scoreboard. Only usable rows are scored, and an event only if all its days are usable.

| Metric | Meaning |
|---|---|
| `daily_mae_mm`, `daily_bias_mm` | Daily snowfall error on event days |
| `event_mae_mm`, `event_bias_mm` | Error of each event's total snowfall |
| `alert_hits / misses / false`, `alert_pod`, `alert_far` | 5 cm alert (`ALERT_MM = 50`) on event totals |
| `dry_days`, `dry_mae_mm` | Usable days outside every event (no station snow) and the error there |
| `dry_false_days` | Dry days predicted ≥ 1 cm (`DRY_SNOW_MM = 10`) |
| `all_bias_mm` | Bias over every usable day |

Event-day bias is always negative for an expected-value prediction, because event days are picked by the
station having seen snow. Use `all_bias_mm` for the overall under- or over-count.

`baselines.py` scores three baselines on train, val and test:

| Baseline | Prediction |
|---|---|
| `zero` | No snowfall every day |
| `om_raw` | Open-Meteo snowfall taken as station snowfall |
| `om_scaled` | k × Open-Meteo snowfall, k fit on train (least squares through 0) |

```bash
python baselines.py
```

**Output:** `data/processed/reports/baselines/metrics.csv`, `events.csv`

---

### Module 8 — `correction_model.py` (snowfall correction)

Open-Meteo inputs → expected daily station snowfall. Two parts, fit on usable train rows:

1. **Classifier:** does it snow today? (`y_snow_mm > 0`) → `p_snow`
2. **Regressor:** how much, fit on snow days only → `amount_mm` (clipped at 0)

Prediction `pred_mm = p_snow × amount_mm`.
Then × a scale fit on val event days (least squares through 0; `gbm` 1.206, `simple` 1.231). The product
`p_snow × amount_mm` shrinks big storms because it's an expected value; the scale removes that average
under-prediction. The unscaled value is kept as `pred_raw_mm`. Val now both picks the settings and fits
the scale, so test is the only independent result.

| Family | Parts | Settings grid | Chosen on val |
|---|---|---|---|
| `simple` | logistic regression + ridge (standardized inputs) | `C` 0.01–10, `alpha` 0.01–100 | `C` 0.1, `alpha` 0.1 |
| `gbm` | HistGradientBoosting classifier + regressor | `learning_rate` 0.03–0.2, `max_depth` 2–4, `min_samples_leaf` 5–40 | lr 0.2, depth 3, leaf 5 |

Settings are chosen on val (daily MAE + event MAE); train, val and test are all reported next to `om_raw`.
`gbm` has the best val score and is the model carried forward.

```bash
python correction_model.py
```

**Output:** `data/processed/reports/correction/metrics.csv`, `events.csv`, `settings.csv`, and
`data/processed/predictions/correction_<family>.csv` (`p_snow`, `amount_mm`, `pred_mm`; snowfall input to the Kalman filter)

---

## Helpers

### `manual_location_input.py` — named coordinates

Adds, lists and removes **your own** areas:

```bash
python manual_location_input.py               # add or overwrite an area
python manual_location_input.py list          # your areas, with a "private" column
python manual_location_input.py remove my_yard
```

The interactive run asks, in order:

1. **Area name**: lowercase letters, numbers and single underscores (`my_yard`, `lot_2`). The name goes
   straight into file names (`archive/archive_lot_2_hourly.csv`; private areas get `_private`, e.g.
   `archive_my_yard_private_hourly.csv`).
2. **Overwrite?**: only if the name already exists. Anything but `y` saves nothing.
3. **Coordinates**: paste `lat, lon` from Google Maps (`61.1897, -149.8247` or `61.1897 -149.8247`).
4. **Private area? [Y/n]**: Enter or `y` saves to `config/locations_private.json`; `n` to `config/locations.json`.
   Overwriting with the other answer moves the area.

- Station points in `config/default_locations.json` are **not** managed here (edit by hand).
- Private areas are fetched only with the Open-Meteo scripts' `--private` option.

### `analyze_raw.py` — raw data checks (read-only)

```bash
python analyze_raw.py
```

Steps: file inventory (headers only) → completeness and duplicates → per-winter coverage and snowfall →
plausibility ranges and depth-rise-without-snow days → cross-station agreement → CoCoRaHS day alignment →
hourly vs daily consistency (airport) → snow-to-liquid ratio (CoCoRaHS). The module docstring lists each
step's result.

---

## Version control

The repo tracks **code, docs and the data CSVs**. The raw and processed CSVs are committed on purpose,
because a full fetch from scratch takes too long. Only personal data and over-size files stay out.

| Path | Tracked? | Why |
|---|---|---|
| `*.py`, `requirements.txt`, `README.md`, `changelogs/`, `.gitignore` | ✅ | Source and docs |
| `data/raw/`, `data/processed/` | ✅ | Saves teammates a full re-fetch; refresh with update mode |
| `data/DATA_SOURCES.md`, `data/source_docs/` | ✅ | Reference |
| `config/default_locations.json`, `config/locations.json` | ✅ | Public station points and shareable areas |
| `config/locations_private.json` | ❌ | Private areas (e.g. home coordinates) |
| `*.psv` | ❌ | Raw GHCNh period-of-record files are over GitHub's 100 MB limit |
| `venv/`, `.venv/`, `__pycache__/`, `.vscode/`, `.idea/` | ❌ | Local environment / editor files |
| `Thumbs.db`, `desktop.ini`, `.DS_Store`, `~$*` | ❌ | OS and OneDrive/Office temp files |

**Private areas:** files fetched with `--private` get `_private` added to the area name
(e.g. `live_forecast_my_yard_private_hourly.csv`, `om/my_yard_private/`), and `data/**/*_private*` is
gitignored, so they are never committed. `forecast.py` writes nothing to disk.

**Large files:** keep every committed file under 100 MB. The biggest current CSVs are about 24 MB
(Open-Meteo archive, GHCNh airport).

**New teammate setup:**

```bash
pip install -r requirements.txt
python manual_location_input.py               # optional: add private areas
python ingest_openmeteo/ingest_om.py --private   # only if you added private areas
# everything else is already in data/; refresh with the Quick start steps when needed
```

**Adding a new data source:** put its fetch script in the project root (or a subfolder like
`ingest_openmeteo/`), save to `data/raw/<source>/`, and use `ingest_update.py` if it fetches by year.

---

## Output schemas

### `data/raw/ghcnd/*.csv` — one row per day

| Column | Unit | Notes |
|---|---|---|
| `DATE` | local date | |
| `station` | — | GHCN ID |
| `SNWD` | mm | snow depth (inch-converted, so 25.4 mm steps) |
| `SNOW` | mm | new snowfall |
| `PRCP` | mm | liquid-equivalent precip |
| `WESF` | mm | water equivalent of new snowfall (mostly CoCoRaHS) |
| `WESD` | mm | water equivalent of snow on the ground (Forecast Office, airport) |
| `TMAX`, `TMIN` | °C | empty for CoCoRaHS |

### `data/raw/ghcnh/*_hourly.csv` — one row per hour (hour-ending)

| Column | Unit | Notes |
|---|---|---|
| `ts_utc`, `ts_local` | UTC / America/Anchorage | |
| `station` | — | |
| `temperature`, `dew_point_temperature` | °C | hourly mean |
| `relative_humidity` | % | |
| `precipitation` | mm/h | max within window (see Module 1b) |
| `snow_depth` | mm | last reading in the hour; sparse |
| `snow_intensity` | 0–3 | `<NA>` = no report that hour |
| `snowing`, `freezing_precip` | bool | |

### `data/raw/openmeteo/**/*_hourly.csv` — one row per hour

| Column | Unit |
|---|---|
| `time`, `ts_local` | UTC / local |
| `fetched_utc` | UTC, **live forecast only**: when the forecast was pulled |
| `temperature_2m`, `dew_point_2m` | °C |
| `relative_humidity_2m`, `cloud_cover` | % |
| `precipitation`, `rain` | mm |
| `snowfall` | cm |
| `snow_depth` | m (not used downstream) |
| `weather_code` | WMO code |
| `snow_intensity`, `snowing`, `freezing_precip` | 0–3 / bool / bool |

### `data/processed/daily_stations.csv` — one row per local day, 2015 → now

| Columns | Unit | Notes |
|---|---|---|
| `date`, `winter` | — | `winter` = year the winter started |
| `obs_snwd_mm`, `obs_snow_mm`, `obs_prcp_mm` | mm | ground truth: Forecast Office, airport-filled |
| `obs_tmax_c`, `obs_tmin_c` | °C | |
| `obs_filled` | bool | snow depth came from the airport that day |
| `obs_snwd_swe_mm` | mm | Forecast Office WESD (~59% coverage) |
| `cc_snwd_mm` | mm | CoCoRaHS snow depth (not shifted) |
| `cc_snow_mm`, `cc_prcp_mm`, `cc_snow_swe_mm` | mm | CoCoRaHS 24-h totals, shifted back one day |
| `ap_temp_mean_c`, `ap_temp_min_c`, `ap_temp_max_c` | °C | airport hourly |
| `ap_prcp_mm` | mm | |
| `ap_snow_hours`, `ap_freezing_hours` | hours | blank on days with no reports |
| `ap_snow_intensity_max` | 0–3 | |
| `ap_hours_reported` | hours | |
| `ap_snwd_mm` | mm | last clean hourly depth of the day |
| `ap_snwd_readings`, `ap_snwd_removed` | count | clean / removed hourly depth readings |

### `data/processed/om/<area>/daily_om_{archive,forecast}_<area>.csv` — one row per local day

Prefix `om_arch_` (archive) or `om_fc_` (historical forecast):

| Columns | Unit |
|---|---|
| `date` | — |
| `*_snowfall_mm`, `*_prcp_mm`, `*_rain_mm` | mm |
| `*_temp_mean_c`, `*_temp_min_c`, `*_temp_max_c` | °C |
| `*_snow_hours` | hours (blank on days with no data) |

### `data/processed/features.csv` — one row per day, Oct–May, winter 2016 → now

| Columns | Unit | Notes |
|---|---|---|
| `date`, `winter` | — | |
| `split` | — | `train` / `val` / `test` / `other` |
| `usable` | bool | target and all features present |
| `y_snow_mm` | mm | **target**: station snowfall that day |
| `om_snowfall_mm`, `om_prcp_mm`, `om_rain_mm`, `om_swe_mm` | mm | features |
| `om_rain_frac` | 0–1 | rain share of the day's precipitation |
| `om_temp_mean_c`, `om_temp_min_c`, `om_temp_max_c`, `om_temp_range_c` | °C | features |
| `om_snow_hours` | hours | feature |
| `om_snowfall_prev_mm`, `om_snowfall_next_mm`, `om_temp_mean_prev_c` | mm / °C | neighbouring-day features |
| `season_sin`, `season_cos` | −1 to 1 | position in the calendar year |
| `event_id` | — | snowfall event number, blank outside events |
| `obs_snwd_mm`, `obs_snow_mm`, `obs_tmax_c`, `obs_filled` | mm / °C / bool | testing and Kalman validation only |
| `cc_snwd_mm`, `cc_snow_mm` | mm | held-out CoCoRaHS; not features |

### `data/processed/predictions/correction_<family>.csv`

| Columns | Notes |
|---|---|
| `date` | |
| `p_snow` | probability that it snows |
| `amount_mm` | predicted snowfall if it snows |
| `pred_mm` | `p_snow × amount_mm` (expected snowfall) |
| `split`, `event_id`, `y_snow_mm` | for scoring |

---

## Data findings & decisions

### Stations

| Finding | Evidence | Decision |
|---|---|---|
| Forecast Office and airport daily records are effectively the **same measurement** | Snow depth 2000–26: 83.7% identical days, r = 0.998, mean diff 0 mm. Snowfall ~100% identical | Use Forecast Office; fill gaps from the airport. **Never** feed both to the Kalman filter as independent observations |
| Forecast Office is **not** in GHCN-Hourly | HTTP 404 | Hybrid: daily truth from GHCN-Daily, hourly timing from GHCNh airport |
| Airport hourly data is strong | temp 99.9%, precip 89.6%, depth ~7 readings/day with snow on the ground | Main hourly source |
| Elmendorf is weak | precip 17%, depth 3/day | Dropped from `ingest_ghcnh.py` |
| GHCNh hourly depth has whole bad periods | 13–37% of daily depth in 2000–02, ~65% in early 2010, ~1.5× in winter 2011–12; from 2013 88% of days within 30 mm | `hourly_clean_depth.py`: drop before 2013, check the rest against daily depth |
| GHCNh depth values are rounded inches | Steps of 30, 50, 80, 130 mm … | Account for in measurement noise `R` |
| The airport reports WESD | 2,672 days (Forecast Office 3,574) | Could fill Forecast Office WESD gaps |
| Recent winters were much snowier than the long-term record | Median winter depth 305 mm (2000–26) vs ~580 mm (2023–26) | Always compare sources over matching dates |

### CoCoRaHS AK-AB-52

| Finding | Evidence | Decision |
|---|---|---|
| 11 winters of data | 30 Sep 2015 → now, ~89% coverage | Held-out test site |
| Snow depth differs from the Forecast Office by a real amount | 2023–26 snow days: r = 0.963, typical gap 48 mm, offset −9 mm | ~5 cm starting uncertainty for yard predictions |
| Snowfall is dated one day later | 07:00 readings; correlation 0.47 same day vs 0.84 shifted back one day | Shifted back one day in `merge_daily.py` |
| Real snow-to-liquid ratio ~13:1 | Median 13:1; ~15:1 in deep cold, ~10:1 above freezing | Open-Meteo's fixed 7:1 is too low |
| Winter snowfall totals run 10–15% below the station | Per-winter totals | Partly missing days; not yet a confirmed site difference |

### Open-Meteo

| Finding | Evidence | Decision |
|---|---|---|
| Snow depth is unusable | Archive bias +0 to +43 cm by winter; near zero all of 2025–26; a fixed rescale barely helps (25.8 → 24.9 cm) | Excluded in `merge_daily.py`; evaluation baseline only |
| The three station points share one grid cell | Archive identical; forecast files byte-identical | One Open-Meteo point covers all three stations |
| UAA points get different data | Different raw files | Per-area files still needed for farther points |
| Historical forecast = archive at the station points **from 2017** | `forecast_office`: snowfall, precip, temperature and snow hours identical on 100% of days 2017–2025 | Interchangeable from 2017; `om_fc` chosen as the model input |
| Open-Meteo under-counts snowfall | ~80% of station per winter on average (2016–2025); best-fit scale on train k = 1.108 | Correction-model target |
| Snowfall is a fixed 7:1 conversion of frozen precip | Ratio exactly 7.0 on most snow days | Snowfall adds little beyond precip − rain (`om_swe_mm`) |
| Open-Meteo shows snowfall on many days with none | False alarms on 18–22% of days; missed snow ~1% | Correction model in two parts: does it snow, then how much |
| Winter temperature within ~1 °C of the airport | Nov–Mar means, every winter | Usable as-is |
| Models over-count snowing hours | ~670/yr vs ~430/yr observed | Correction-model input, not truth |
| Models never produce freezing-rain codes | 0 hours in all pulls | Freezing-precip flag comes **only** from GHCNh airport |
| Model grid elevations are fine | UAA point 47 m, airport 32 m | No elevation correction |
| Archive / historical forecast are short-range model output | Open-Meteo method | Forecasts 1–3 days ahead will be less accurate than training suggests; note in evaluation |

### Model results so far (target: daily station snowfall)

| Model | Val daily / event MAE (mm) | Test daily / event MAE (mm) | Test hits / misses / false | Test dry-day MAE / false days |
|---|---|---|---|---|
| `zero` | 45.3 / 144.5 | 44.2 / 109.2 | 0 / 12 / 0 | 0.00 / 0 |
| `om_raw` | 27.5 / 66.6 | 27.5 / 58.5 | 10 / 2 / 2 | 1.61 / 20 |
| `om_scaled` (k = 1.108) | 26.8 / 60.2 | 26.2 / 54.7 | 10 / 2 / 3 | 1.78 / 25 |
| `simple` (C 0.1, α 0.1, × 1.231) | 26.9 / 49.2 | 21.2 / 46.1 | 11 / 1 / 3 | 1.13 / 10 |
| **`gbm`** (lr 0.2, depth 3, leaf 5, × 1.206) | **25.3 / 46.3** | **22.0 / 41.6** | 12 / 0 / 2 | 1.06 / 11 |

- `gbm` is chosen by val. On test it cuts event error vs `om_raw` by ~29% and catches all 12 test 5 cm events.
- Both models roughly halve dry-day false snow days compared with the baselines.
- Over all usable test days the remaining bias is near zero (`gbm` +0.1 mm/day).
- `gbm` overfits the training winters, and the scale makes train look worse (event bias +17.8); ignore train.
- Tried and dropped: a `max_iter` grid, dry days in the val score, Poisson loss, a `p_snow` gate. None
  beat the current model on test by more than noise (±2 mm with 32 test events).
- Depth-gain results from before 2026-12-03 measured a different target and aren't comparable.

### Kalman filter results (test, open-loop depth gain)

| Run | Daily / event gain MAE (mm) | Event gain bias (mm) | Alert POD / FAR |
|---|---|---|---|
| Station snowfall + station temperature (upper bound) | 35.5 / 26.2 | +11.2 | 0.77 / 0.09 |
| **`gbm` snowfall + Open-Meteo temperature** | **58.4 / 41.7** | **+1.7** | 0.77 / 0.17 |
| Baseline: A × `gbm` snowfall (no settling or melt) | 67.6 / 49.6 | +21.1 | 0.85 / 0.15 |

- Settling and melt make the filter beat simply scaling snowfall: −14% daily, −16% per event.
- Most of the remaining gap to the station run comes from the snowfall input; temperature source barely
  matters (station temperature instead of Open-Meteo changes it by under 2 mm).
- Even with station snowfall, gain is over-predicted by ~11 mm: fresh snow likely compacts faster than
  the fitted settling rate.

### Starting values for the Kalman filter (from the raw data)

New snow → depth ≈ 0.84 × snowfall (r = 0.91); melt ≈ 4 mm per °C of TMAX above 0; settling ≈ 6 mm/day
on cold days; station snow-to-water ratio ≈ 13.7:1.

**Fitted by `kf_params.py` (train winters, 934 days, all terms fit together):** A = 0.91; melt 3.5 mm/°C;
settling 0.6 mm + 1.5% of depth per day; Q = 190 mm² (station snowfall) / 1442 mm² (model snowfall ≥ 2.5 mm);
R = 54 mm² (inch rounding). The raw 0.84 was lower because snow days also settle.


### Evaluation — out-of-time season replay, winter 2026-27 (`season_demo.py`, 1 Oct – 3 Dec)
Models that never saw this winter: `current` (fit 2016–21) and `refit` (same settings, fit 2016–25).

| Depth MAE, days with snow on the ground | 1 day ahead | 7 days ahead | Season snowfall |
|---|---|---|---|
| `current` | 15.4 mm | 54.6 mm | 22.5 cm |
| `refit` | 16.0 mm | 58.0 mm | 20.7 cm |
| Persistence (depth stays the same) | 18.8 mm | 84.3 mm | — |
| Station | — | — | 39.3 cm |

- Out-of-time check: no modelling decision used this winter. Small sample (3 storms), so it complements
  the test-winter results rather than replacing them.
- Both models beat persistence at every lead (−35% at 7 days); more training winters didn't help.
- Open-Meteo's false October snow was suppressed; the cold 15 Nov storm was close (112 vs 140 mm).
- Warm-day snow was badly under-predicted (19 Nov: 0 vs 94 mm at +3.9 °C). This winter is ~4 °C warmer than
  most training winters, and the model treats warm days as rain.
- Weather is the historical forecast (about 1 day ahead), so longer-lead errors are optimistic.

### Modeling decisions so far

- **Training data:** winters 2016 onward, Open-Meteo historical forecast at `forecast_office`, station ground truth.
- **Target:** daily station snowfall (`y_snow_mm`). A snow board is cleared after each reading, like a
  shoveled surface, so snowfall answers "how much will I shovel". Total depth is the Kalman filter's job.
- **Features:** Open-Meteo only (`snwd_start_mm` removed with the target switch).
- **Split:** by whole winters. Train 2016–2021, validate 2022–2023, test 2024–2025.
- **Testing:** CoCoRaHS AK-AB-52 held out, and whole winters held out.
- **Evaluation layers:** test winters 2024–25 (headline), the current winter replayed out-of-time
  (`season_demo.py`; never used for decisions), and manual yard spot checks (qualitative).
- **Yard predictions:** station-based estimates with Open-Meteo inputs at the yard's coordinates and ~5 cm
  uncertainty. No yard observations go into the model.
- **Manual yard measurements:** spot check of final predictions only (the model can't learn a yard offset).
- **Correction model:** two parts (does it snow; how much), `gbm` chosen. Its output, × the snowfall-to-depth
  factor (0.91), becomes the filter's new-snow input and sets `Q` on days it predicts ≥ 2.5 mm (`SNOW_DAY_MM`).
- **Kalman evaluation:** open-loop depth gain per event (from the filtered depth the day before), scored with
  `evaluate.score_depth_splits`; A × snowfall is the baseline. Agreed contract: `docs/kalman_handoff.md`.
- **5 cm alert:** on predicted event snowfall totals ("about 5 cm to shovel").
- **Filters:** standard Kalman filter on depth (built). UKF, Previous Runs lead times and the shovel-window
  advisory were dropped for time.
- **Forecast program (`forecast.py`):** starts from the last station depth (or a measured depth, `--depth`),
  rolls the filter forward with Open-Meteo weather at the chosen location, and splits each day into hours
  by Open-Meteo's hourly snowfall and temperature. The hourly split is for display only; the model is
  evaluated per day.
- **Known limitation:** snow on days near or above 0 °C is under-predicted (season replay). Future work:
  dew point / wet-bulb features; `dew_point_2m` is already fetched.
- **Settings:** 5 cm alert threshold; wind excluded for now; manual measurements up to ~24 cm.
---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Skipping …/archive_<area>_hourly.csv (not found)` | No Open-Meteo files for that area | Check the name with `python manual_location_input.py list` or `config/default_locations.json`, then `python ingest_openmeteo/ingest_om_archive.py --areas <name>` |
| `No file data/processed/om/<area>/daily_om_forecast_<area>.csv. Run merge_daily.py first.` | `build_features.py --area` before merging that area | `python merge_daily.py --area <name>` |
| `FileNotFoundError: data/processed/features.csv` | `baselines.py` / `correction_model.py` before Module 6 | `python build_features.py` |
| `TypeError: … unexpected keyword argument 'include_groups'` | pandas older than 2.2 | `pip install -U -r requirements.txt` |
| `Unknown area(s): <name>. Available: …` | Name not in the chosen set (private names need `--private`) | Use a name from the list, or add/remove `--private` |
| `No areas saved in config/locations_private.json` | `--private` with no private areas | Add one with `python manual_location_input.py` |
| `ModuleNotFoundError: No module named 'openmeteo_common'` | Open-Meteo script run with `python -m …` | Run it as a file: `python ingest_openmeteo/<script>.py` |
| `FileNotFoundError: … config/default_locations.json` | Script run from inside `ingest_openmeteo/` | `cd` into `base_dir/` |
| `Invalid area name '…'` | Uppercase, spaces, dashes or double underscores | Use e.g. `my_yard` |
| A raw file lost its older years | Old scripts replaced files; current ones merge | Restore it from git (`git restore data/raw/...`) or re-fetch with `--full` |
| `HTTP 429 - Minutely API request limit exceeded` | Open-Meteo counts a 1-year request as ~26 calls (600/min) | Built-in retry handles it. If years were `skipped`, wait and rerun (update mode fetches only what's missing) |
| `GH001: Large files detected` on `git push` | A file over 100 MB was committed | Add it to `.gitignore`, `git reset --soft origin/main`, `git rm --cached <file>`, commit again |
| `No file matching data/raw/ghcnd/...` | Wrong folder, or Module 1 not run | `cd` into `base_dir/`; run `ingest_ghcnd.py` |
| `PerformanceWarning: DataFrame is highly fragmented` | Many-column PSV read | Harmless |

---

## Roadmap

- [x] Module 1 — GHCN-Daily ingest (incl. CoCoRaHS AK-AB-52, WESF, WESD)
- [x] Module 1b — GHCN-Hourly ingest (Elmendorf removed)
- [x] Module 2 — Open-Meteo ingest in `ingest_openmeteo/` (archive, historical forecast, live forecast, runner)
- [x] Location files split: default / shareable / private (`--private`)
- [x] Update mode for all date-range ingests (`ingest_update.py`, `--full`)
- [x] Raw data checks (`analyze_raw.py`)
- [x] GHCNh hourly depth cleaning (`hourly_clean_depth.py`)
- [x] ~~Module 3 — CoCoRaHS ingest~~ → covered by Module 1
- [x] ~~Module 4 — Manual yard log as model input~~ → post-result spot checks only
- [x] Module 5 — Daily timelines, one file per source group and area, saved comparison report
- [x] Module 6 — Modeling table (snowfall target, events, whole-winter splits)
- [x] Module 7 — Shared scoring and baselines (incl. dry-day metrics)
- [x] Module 8 — Two-part correction model (`simple`, `gbm`); `gbm` chosen on val
- [x] Target switched from daily depth change to daily snowfall
- [x] Open-Meteo input: historical forecast (`om_fc`) chosen
- [x] Ignore patterns for private-area data files
- [x] `kf_params.py` — fit snow-to-depth factor, melt and settling on train winters; starting `Q` and `R`
- [x] Kalman handoff contract (`docs/kalman_handoff.md`) and depth-gain scoring (`evaluate.score_depth`)
- [x] `kalman_daily.py` — standard Kalman filter on daily depth (station snowfall first, then correction model)
- [x] Correction model output × val-fitted scale (`gbm` 1.206)
- [x] `forecast.py` — 7-day forecast for one location (daily + hourly, terminal)
- [x] ~~Unscented Kalman filter (depth + settling rate) vs the standard filter~~ → dropped
- [x] ~~Open-Meteo Previous Runs API ingest and `eval_openmeteo.py`~~ → dropped
- [x] ~~Shovel-window advisory~~ → dropped (the forecast program's SHOVEL flag covers the 5 cm alert)
- [x] `season_demo.py` — winter 2026-27 replay (daily 7-day runs + filtered season, two models)
- [ ] Evaluation — test winters 2024–25 ✅, out-of-time season replay 2026-27 ✅, yard spot checks (1 so far),
  CoCoRaHS AK-AB-52 (independent site)
- [ ] Update `data/DATA_SOURCES.md` (WESD ✅, airport reports WESD, update mode)

---

## Data sources

- NOAA NCEI — GHCN-Daily (Access Data Service), including CoCoRaHS station AK-AB-52 (Anchorage 4.7 SSW)
- NOAA NCEI — GHCN-Hourly (GHCNh v1)
- Open-Meteo — Historical Weather API, Historical Forecast API and Forecast API