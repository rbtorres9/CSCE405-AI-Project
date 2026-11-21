# Snow Depth Prediction — Data Pipeline

Data pipeline for a snow-depth prediction app targeting **Anchorage, Alaska**.

The planned model is a **Kalman filter** fed by a **learned snowfall-correction model**.
This document covers the **data pipeline** (Modules 1–6: ingestion, merging and feature building) plus helper tools.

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
| `pandas` | every module | tables, time series, CSV I/O |
| `matplotlib` | `plots.py` | charts |

No API keys needed. All sources are free/public (Open-Meteo free tier is non-commercial).

---

## Project layout

```
base_dir/
├── requirements.txt
├── README.md
├── .gitignore                   # see "Version control"
├── ingest_ghcnd.py              # Module 1  – GHCN-Daily stations (incl. CoCoRaHS AK-AB-52)
├── ingest_ghcnh.py              # Module 1b – GHCN-Hourly airport obs
├── ingest_openmeteo/            # Module 2  – Open-Meteo (run as python ingest_openmeteo/<script>.py)
│   ├── ingest_om.py             #   runs all three scripts below in one go
│   ├── ingest_om_archive.py     #   2a – Historical Weather API (training inputs)
│   ├── ingest_om_hist_forecast.py #  2b – Historical Forecast API (comparison only)
│   ├── ingest_om_forecast.py    #   2c – Forecast API (live, for prediction time)
│   └── openmeteo_common.py      #   shared requests, cleaning, area selection (reads config/), saving
├── merge_daily.py               # Module 5  – all sources on one daily timeline
├── build_features.py            # Module 6  – modeling table (features, target, splits)
├── manual_location_input.py     # helper   – named coordinates
├── plots.py                     # helper   – quick-look charts
├── tests/                       # one-off check scripts (run from base_dir/, e.g. python tests/c.py)
│   ├── a.py                     #   GHCN-Hourly availability probe
│   ├── b.py                     #   Forecast Office vs airport daily snow depth
│   ├── c.py                     #   CoCoRaHS vs Forecast Office, incl. one-day shift test
│   └── d.py                     #   Open-Meteo snow-depth bias per winter
├── config/
│   ├── default_locations.json   # station points (airport, Forecast Office, CoCoRaHS); edit by hand
│   ├── locations.json           # your shareable areas; written by manual_location_input.py
│   └── locations_private.json   # your private areas (e.g. home); gitignored
└── data/
    ├── raw/
    │   ├── ghcnd/               # daily station CSVs
    │   ├── ghcnh/               # hourly station CSVs
    │   └── openmeteo/           # archive_<area>_hourly.csv
    │       ├── historical_forecast/   # historical_forecast_<area>_hourly.csv
    │       └── live_forecast/         # live_forecast_<area>_hourly.csv
    ├── processed/               # daily_<area>.csv and features_<area>.csv
    ├── manually_obtained/       # hand-downloaded reference files (CoCoRaHS exports, NCEI files)
    └── plots/                   # PNGs from plots.py --save
```

`base_dir/` is the project's root folder (the one holding this README). All paths are relative:
**run every script from `base_dir/`**, including the Open-Meteo scripts in their subfolder
(`python ingest_openmeteo/ingest_om.py`)

---

## Quick start

```bash
# 1. Add your own areas (optional; the station points in config/default_locations.json are always used)
python manual_location_input.py        # prompts for name, coordinates and "Private area?"

# 2. Download data
python ingest_ghcnd.py                 # daily stations, 2000 → now
python ingest_ghcnh.py                 # hourly airport obs, 2015 → now
python ingest_openmeteo/ingest_om.py   # Open-Meteo archive + historical + live forecast, shareable areas
python ingest_openmeteo/ingest_om.py --private   # same, for private areas only

# 3. Merge onto one daily timeline
python merge_daily.py                  # writes data/processed/daily_airport.csv

# 4. Build the modeling table
python build_features.py               # writes data/processed/features_airport.csv

# 5. Look at it
python plots.py coverage
python plots.py season --season 2024
python plots.py compare
```

---

## Modules

### Module 1 — `ingest_ghcnd.py` (GHCN-Daily)

Daily station observations from the NCEI Access Data Service.

| Station | ID | Role |
|---|---|---|
| Anchorage Forecast Office | `USC00500275` | **Primary** snow-depth ground truth |
| Ted Stevens Intl Airport | `USW00026451` | Gap-filler for the primary |
| Anchorage 4.7 SSW (CoCoRaHS AK-AB-52) | `US1AKAB0052` | Independent held-out test site, 30 Sep 2015 → now; no temperature |

- Elements: `SNWD` (snow depth), `SNOW` (new snowfall), `PRCP`, `WESF` (water equivalent of new snowfall), `TMAX`, `TMIN`, metric units.
- Values with a non-blank NOAA quality flag are set to NaN.
- Every calendar day gets a row; missing days are explicit NaN.
- Downloads year by year to avoid timeouts. Years before a station existed return 0 rows and are skipped.
- `--start-year` applies to **every** station and overwrites the saved files, so a short test run shortens all three.

```bash
python ingest_ghcnd.py [--start-year 2000] [--end-year 2026]
```

**Output:** `data/raw/ghcnd/<station_id>_<name>.csv`

---

### Module 1b — `ingest_ghcnh.py` (GHCN-Hourly)

Hourly airport observations (the successor to NOAA's ISD dataset). Used for **storm timing**,
**hourly temperature**, and the **freezing-precipitation flag**.

| Station | ID | Role |
|---|---|---|
| Ted Stevens Intl Airport | `USW00026451` | Only hourly source |


Processing:

- **Quality control:** keeps legacy ISD pass/accepted codes
  `"", 0, 1, 4, 5, 9, A, I, P`; masks everything else (e.g. `2/6` suspect, `7` erroneous, `o/f` GHCNh failures).
  `'5.0'` and `'5'` are normalized to the same code.
- **Duplicate reports** at the same timestamp are merged (first non-null value; worst weather wins).
- **Weather flags** from present-weather codes (format `METAR:WMO`, e.g. `-SN:03`):
  - `snow_intensity`: 0 none · 1 light (`-SN`) · 2 moderate (`SN`) · 3 heavy (`+SN`).
    Blowing/drifting snow (`BLSN`, `DRSN`) is **excluded**.
  - `freezing_precip`: `FZRA`, `FZDZ`, `PL` (freezing fog `FZFG` excluded).
- **Hourly collapse:** airport routine reports come at ~:53, with specials in between that carry
  *accumulated* precip since the last routine report. Each window (prev :53, this :53] is labeled
  with the next top of the hour; **max** precip in the window = hourly total (avoids double counting).
  Labels are therefore *hour-ending*.

```bash
python ingest_ghcnh.py [--start-year 2015] [--end-year 2026]
```

**Output:** `data/raw/ghcnh/<station_id>_<name>_hourly.csv`

---

### Module 2 — `ingest_openmeteo/` (Open-Meteo)

Hourly model data, one script per Open-Meteo API. All three share `openmeteo_common.py`, so their
output files have identical columns.

| Script | API | Default period | Output |
|---|---|---|---|
| `ingest_om_archive.py` (2a) | Historical Weather — `archive-api.open-meteo.com/v1/archive` | 2015 → 6 days ago | `data/raw/openmeteo/archive_<area>_hourly.csv` |
| `ingest_om_hist_forecast.py` (2b) | Historical Forecast — `historical-forecast-api.open-meteo.com/v1/forecast` | 2022 → yesterday | `data/raw/openmeteo/historical_forecast/historical_forecast_<area>_hourly.csv` |
| `ingest_om_forecast.py` (2c) | Forecast (live) — `api.open-meteo.com/v1/forecast` | 1 day back + 7 days ahead | `data/raw/openmeteo/live_forecast/live_forecast_<area>_hourly.csv` |
| `ingest_om.py` | runs 2a → 2b → 2c | — | — |

- **Archive (2a)** is the model input for training.
- **Historical forecast (2b)** stitches the first hours of successive model runs. At the airport point it is
  **identical to the archive from winter 2022 on**, so it carries no extra information; it is kept for comparison.
- **Live forecast (2c)** is what the app reads at prediction time. One request per area; each run
  overwrites the file. It adds a `fetched_utc` column (when the forecast was pulled).

**Which areas are fetched**

| Run | Areas |
|---|---|
| no option | `config/default_locations.json` + `config/locations.json` |
| `--private` | `config/locations_private.json` only |
| `--areas a b` | only those names, from the set above; a private name is rejected without `--private`, and a shareable one with it |

Default station points (`default_locations.json`): `airport`, `forecast_office`, `anchorage_4_7_ssw`.
A name in `locations.json` or `locations_private.json` that matches a default is ignored.
`openmeteo_common.py` reads these three files itself (it doesn't import `manual_location_input.py`), so
if a location file is ever renamed, update its path in both `openmeteo_common.py` and `manual_location_input.py`.

**Processing (all three scripts)**

- Units read from the API response and converted to mm / °C / % (snowfall arrives in cm, snow depth in m).
- WMO weather codes mapped to the same `snow_intensity` scale as GHCNh
  (71/77/85 → 1, 73 → 2, 75/86 → 3); freezing codes 56/57/66/67.
- Archive and historical forecast are requested one calendar year at a time, with a 10 s pause between years.
- **Rate limiting:** on HTTP 429 waits 65 s × attempt, 3 attempts in total.
- **Failures are skipped, not fatal:** a year that still fails (HTTP error, timeout, no connection) is
  skipped with `skipped: …`; an area with no data at all is skipped with `skipping area: …`, and the
  run continues with the next area.
- **Snow depth (`snwd_mm`) is saved but not used downstream.** See "Data findings & decisions".

```bash
python ingest_openmeteo/ingest_om.py                          # all three scripts, shareable areas
python ingest_openmeteo/ingest_om.py --private                # all three scripts, private areas
python ingest_openmeteo/ingest_om_archive.py                  # one script, shareable areas
python ingest_openmeteo/ingest_om_archive.py --areas airport --start-year 2016
python ingest_openmeteo/ingest_om_hist_forecast.py --start-year 2023
python ingest_openmeteo/ingest_om_forecast.py --forecast-days 3 --past-days 2   # 1–16 / 0–92
python ingest_openmeteo/ingest_om_forecast.py --private --areas my_yard
python ingest_openmeteo/ingest_om_archive.py --help
```

`ingest_om.py` accepts only `--private`. It runs each script in its own process, so one failing doesn't
stop the others, then prints a summary (status and minutes per script) and exits with code 1 if any failed.
A script still reports `ok` when it skipped years or areas, so check its output for `skipped` lines.
A full archive download takes about 2–3 minutes per area.

---

### Module 5 — `merge_daily.py` (align & merge) - ANALYSIS IN PROGRESS

Puts every source on one timeline: **one row per Anchorage local calendar day**, from 2015-01-01.

- **Ground truth (`obs_*`):** Forecast Office values, gaps filled from the airport. `obs_filled` marks filled days.
- **CoCoRaHS (`cc_*`):** kept separate as the held-out test site. Its 24-hour totals (snowfall,
  precipitation, snowfall water content) are **moved back one day**, because readings are taken at
  07:00 and mostly describe the day before. Snow depth is an instant reading and is not shifted.
- **Airport hourly (`ap_*`):** daily temperature, precipitation, hours of snow, strongest snow
  intensity, hours of freezing precipitation, and number of hours reported.
- **Open-Meteo (`om_arch_*`, `om_fc_*`):** daily snowfall, precipitation, rain, temperature and
  hours of snow at the chosen area. **Snow depth is deliberately excluded.**
- **Hour-ending fix:** hourly timestamps are stepped back one hour before grouping by day, so the
  hour ending at local midnight counts toward the day it happened in.
- `winter` labels each day by the year its winter started (Jan 2025 → winter 2024).
- Prints coverage per column, and snowfall and mean temperature per winter from each source.

```bash
python merge_daily.py                 # Open-Meteo point: airport (use for training)
python merge_daily.py --area uaa_ecb  # Open-Meteo point: another saved area (use for prediction)
```

The default area is `airport`, because training compares model inputs with the station at the same place.

**Output:** `data/processed/daily_<area>.csv`

---

### Module 6 — `build_features.py` (modeling table) - ANALYSIS IN PROGRESS

Turns the merged daily table into the table the models read. This is the last pipeline step.

- **Rows:** winters 2016 onward, October to May.
- **Target (`y_snow_mm`):** the station's measured daily snowfall.
- **Features (`om_*`, `season_*`):** Open-Meteo archive only, because that is all the app has at
  prediction time. Snowfall, precipitation, rain, rain share, temperature (mean/min/max/range),
  hours of snow, the previous and next day's snowfall, the previous day's temperature, and the
  position in the snow year. The list lives in `FEATURES` at the top of the script.
- **Kalman observations:** `obs_snwd_mm` and its day-to-day change.
- **CoCoRaHS columns (`cc_*`):** carried along for testing only, never used as features.
- **Split by whole winters**, so no storm is divided between sets:

| Split | Winters | Days | Days with snowfall | Total snowfall |
|---|---|---|---|---|
| `train` | 2016–2021 | 1,459 | 283 | 1,155 cm |
| `val` | 2022–2023 | 487 | 118 | 607 cm |
| `test` | 2024–2025 | 486 | 72 | 349 cm |
| `unused` | current winter | — | — | — |

- `usable` marks rows where every feature and the target are present (2,465 of 2,472).
- Prints the split sizes, baseline errors, and each feature's correlation with the target.

```bash
python build_features.py                # airport point (training)
python build_features.py --area uaa_ecb # Open-Meteo inputs at another saved area
```

**Output:** `data/processed/features_<area>.csv`

---


## Helpers

### `manual_location_input.py` — named coordinates

Adds, lists and removes **your own** areas. Areas are only added interactively:

```bash
python manual_location_input.py               # add or overwrite an area
python manual_location_input.py list          # your areas, with a "private" column
python manual_location_input.py remove my_yard
```

The interactive run asks, in order:

1. **Area name** — must already be file-safe: lowercase letters, numbers and single underscores
   (`my_yard`, `lot_2`). Anything else (`My Yard`, `my-yard`, `my__yard`) is rejected. The name goes
   straight into Open-Meteo file names (`archive_my_yard_hourly.csv`).
2. **Overwrite?** — only if the name already exists in either file. Shows the saved coordinates;
   anything but `y` saves nothing.
3. **Coordinates** — paste `lat, lon` from Google Maps (`61.1897, -149.8247` or `61.1897 -149.8247`).
4. **Private area? [Y/n]** — Enter or `y` saves to `config/locations_private.json`; `n` saves to
   `config/locations.json`. Overwriting with the other answer moves the area, so a name is only ever in one file.

- The station points in `config/default_locations.json` are **not** managed here (edit that file by
  hand) and don't appear in `list`.
- Private areas are fetched only by the Open-Meteo scripts' `--private` option (Module 2).

### `plots.py` — quick-look charts - ANALYSIS/FIX IN PROGRESS

| Command | Chart |
|---|---|
| `season --season YYYY` | Daily snow depth for one winter (Oct–May): stations vs Open-Meteo |
| `event --start D --end D` | Hourly storm close-up: depth / precip / temperature panels, snowing hours shaded, freezing precip marked |
| `compare` | Model vs station scatter with 1:1 line; prints bias and MAE |
| `coverage` | Monthly heatmap of % data present per source |

Common options: `--area <key>` (default `airport`), `--save` (PNG to `data/plots/`), `--dark`.

```bash
python plots.py coverage
python plots.py season --season 2024 --area uaa_ecb
python plots.py event --start 2024-12-01 --end 2024-12-07
python plots.py compare --save
```

Colors are fixed per source in every chart: Forecast Office blue · Airport orange ·
Open-Meteo archive green · Open-Meteo forecast yellow.
All times are shown in Anchorage local time.

The charts still draw Open-Meteo snow depth. That is useful for diagnosis, but the values are
not used by the model. The charts also don't show the CoCoRaHS station yet.

### `tests/` — one-off check scripts - NEEDS REVISIT

Small scripts that produced the numbers in "Data findings & decisions". Run them from `base_dir/`:

```bash
python tests/b.py     # Forecast Office vs airport
python tests/c.py     # CoCoRaHS vs Forecast Office, and the one-day shift test
python tests/d.py     # Open-Meteo snow-depth bias per winter
```

---

## Version control

The repo tracks **code, docs and hand-collected data**. Anything a script can re-create, and anything personal, stays out (see `.gitignore`).

| Path | Tracked? | Why |
|---|---|---|
| `*.py`, `tests/`, `requirements.txt`, `README.md`, `.gitignore` | ✅ | Source and docs |
| `data/manually_obtained/` | ✅ | Hand-downloaded files that no script re-creates (CoCoRaHS exports, NCEI reference CSV) |
| `*.psv` (e.g. `data/manually_obtained/ghcn-h/GHCNh_USW00026451_por.psv`, 693 MB) | ❌ | Over GitHub's 100 MB file limit; re-downloadable from NCEI |
| `data/raw/ghcnd/`, `data/raw/ghcnh/`, `data/raw/openmeteo/` | ❌ | Re-download anytime with the ingest scripts |
| `data/processed/` | ❌ | Rebuild with `merge_daily.py` and `build_features.py` |
| `data/plots/` | ❌ | Regenerate with `plots.py --save` |
| `config/default_locations.json`, `config/locations.json` | ✅ | Public station points and shareable areas |
| `config/locations_private.json` | ❌ | Private areas (e.g. home coordinates) |
| `venv/`, `.venv/`, `__pycache__/`, `.vscode/`, `.idea/` | ❌ | Local environment / editor files |
| `Thumbs.db`, `desktop.ini`, `.DS_Store`, `~$*` | ❌ | OS and OneDrive/Office temp files |

**New teammate setup:** after cloning, recreate the ignored parts locally:

```bash
pip install -r requirements.txt
python manual_location_input.py              # optional: add private areas (answer Enter at "Private area?")
python ingest_ghcnd.py
python ingest_ghcnh.py
python ingest_openmeteo/ingest_om.py
python ingest_openmeteo/ingest_om.py --private   # only if you added private areas
python merge_daily.py
python build_features.py
```

**If something ignored was committed earlier**, git keeps tracking it. Stop tracking it without deleting the local copy:

```bash
git rm -r --cached data/raw/ghcnd data/raw/ghcnh data/raw/openmeteo data/processed data/plots config/locations_private.json
```

Before committing `config/locations.json`, run `python manual_location_input.py list` and check that
nothing personal is marked `private: no`. Output files of private areas land in the (ignored)
`data/raw/openmeteo/` folders, but their file names contain the area name.

**Adding a new data source:** if its data comes from a script, add its `data/raw/<source>/` folder to `.gitignore`. If it's collected by hand, put it in `data/manually_obtained/` and commit it (keep single files under 100 MB).

---

## Output schemas

### `data/raw/ghcnd/*.csv` — one row per day

| Column | Unit | Notes |
|---|---|---|
| `date` | local date | |
| `station` | — | GHCN ID |
| `snwd_mm` | mm | snow depth (inch-converted, so 25.4 mm steps) |
| `snow_mm` | mm | new snowfall |
| `prcp_mm` | mm | liquid-equivalent precip |
| `snow_swe_mm` | mm | water equivalent of new snowfall; CoCoRaHS only (0% at the other two stations) |
| `tmax_c`, `tmin_c` | °C | empty for CoCoRaHS |

### `data/raw/ghcnh/*_hourly.csv` — one row per hour (hour-ending)

| Column | Unit | Notes |
|---|---|---|
| `ts_utc` | UTC | |
| `station` | — | |
| `ts_local` | America/Anchorage | |
| `temp_c`, `dewpt_c` | °C | hourly mean |
| `rh_pct` | % | |
| `prcp_mm` | mm/h | max within window (see Module 1b) |
| `snwd_mm` | mm | last reading in the hour; sparse (~12% of hours) |
| `snow_intensity` | 0–3 | `<NA>` = no report that hour |
| `snowing` | bool | `snow_intensity > 0` |
| `freezing_precip` | bool | |

### `data/raw/openmeteo/**/*_hourly.csv` — one row per hour

Same columns for `archive_*`, `historical_forecast/historical_forecast_*` and `live_forecast/live_forecast_*`.

| Column | Unit |
|---|---|
| `ts_utc`, `ts_local` | UTC / local |
| `fetched_utc` | UTC — **live forecast only**: when the forecast was pulled |
| `temp_c`, `dewpt_c` | °C |
| `rh_pct`, `cloud_pct` | % |
| `prcp_mm`, `rain_mm`, `snowfall_mm`, `snwd_mm` | mm (`snwd_mm` not used downstream) |
| `wx_code` | WMO code |
| `snow_intensity`, `snowing`, `freezing_precip` | 0–3 / bool / bool |

### `data/processed/daily_<area>.csv` — one row per local day, 2015 → now

| Columns | Unit | Notes |
|---|---|---|
| `date`, `winter` | — | `winter` = year the winter started |
| `obs_snwd_mm`, `obs_snow_mm`, `obs_prcp_mm` | mm | ground truth: Forecast Office, airport-filled |
| `obs_tmax_c`, `obs_tmin_c` | °C | |
| `obs_filled` | bool | snow depth came from the airport that day |
| `cc_snwd_mm` | mm | CoCoRaHS snow depth (not shifted) |
| `cc_snow_mm`, `cc_prcp_mm`, `cc_snow_swe_mm` | mm | CoCoRaHS 24-h totals, shifted back one day |
| `ap_temp_mean_c`, `ap_temp_min_c`, `ap_temp_max_c` | °C | airport hourly observations |
| `ap_prcp_mm` | mm | |
| `ap_snow_hours`, `ap_freezing_hours` | hours | 0 also on days with no reports; check `ap_hours_reported` |
| `ap_snow_intensity_max` | 0–3 | |
| `ap_hours_reported` | hours | |
| `om_arch_*`, `om_fc_*`: `snowfall_mm`, `prcp_mm`, `rain_mm` | mm | Open-Meteo daily sums at the chosen area |
| `om_arch_*`, `om_fc_*`: `temp_mean_c`, `temp_min_c`, `temp_max_c` | °C | |
| `om_arch_*`, `om_fc_*`: `snow_hours` | hours | |

### `data/processed/features_<area>.csv` — one row per day, Oct–May, winter 2016 → now

| Columns | Unit | Notes |
|---|---|---|
| `date`, `winter` | — | |
| `split` | — | `train` / `val` / `test` / `unused` |
| `usable` | bool | all features and target present |
| `y_snow_mm` | mm | **target**: station daily snowfall |
| `om_snowfall_mm`, `om_prcp_mm`, `om_rain_mm` | mm | features |
| `om_rain_frac` | 0–1 | rain share of the day's precipitation |
| `om_temp_mean_c`, `om_temp_min_c`, `om_temp_max_c`, `om_temp_range_c` | °C | features |
| `om_snow_hours` | hours | feature |
| `om_snowfall_prev_mm`, `om_snowfall_next_mm`, `om_temp_mean_prev_c` | mm / °C | neighbouring-day features |
| `season_sin`, `season_cos` | −1 to 1 | position in the snow year (1 Oct = start) |
| `obs_snwd_mm`, `obs_snwd_change_mm`, `obs_filled` | mm / bool | Kalman observations; not features |
| `cc_snwd_mm`, `cc_snow_mm` | mm | held-out CoCoRaHS; not features |


---

## Data findings & decisions

### Stations

| Finding | Evidence | Decision |
|---|---|---|
| Forecast Office and airport daily records are effectively the **same measurement** | Snow depth 2000–26: 83.7% identical days, r = 0.998, mean diff 0 mm, same peak date. Snowfall 2023–26: 95.9% identical | Use Forecast Office; fill its gaps from the airport. **Never** feed both to the Kalman filter as independent observations |
| Forecast Office is **not** in GHCN-Hourly | HTTP 404 | Hybrid: daily truth from GHCNd, hourly timing from GHCNh airport |
| Airport hourly data is strong | temp 99.9%, precip 89.6%, depth ~7 readings/day when snow is on the ground | Main hourly source |
| Elmendorf is weak | precip 17%, depth 3/day | Dropped from `ingest_ghcnh.py` |
| 2026 GHCNh file has ~6× normal rows | 70,332 vs ~12,000 | Duplicates merged in `tidy()` |
| Recent winters were much snowier than the long-term record | Median winter depth 305 mm (2000–26) vs ~580 mm (2023–26) | Always compare sources over matching dates |

### CoCoRaHS AK-AB-52

| Finding | Evidence | Decision |
|---|---|---|
| The station has 11 winters of data | 30 Sep 2015 → now, 95% coverage in GHCN-Daily | Long enough to train on, not only to test on |
| Snow depth differs from the Forecast Office by a real amount | 2023–26 snow days: r = 0.963, typical gap 48 mm, offset −9 mm (airport: 0.987, 22 mm) | Held-out test site; ~5 cm starting uncertainty for yard predictions |
| Snowfall is dated one day later | 07:00 readings on 339 of 344 days (2025–26); correlation 0.517 same day, 0.879 shifted back one day, 0.889 on 3-day totals | Shifted back one day in `merge_daily.py` |
| GHCN-Daily carries its snowfall water content | `snow_swe_mm` 94% coverage; snowpack water content is never reported | No separate CoCoRaHS ingest needed |
| Its winter snowfall totals run 10–15% below the station | Per-winter totals 2015–2025 | Partly its missing days (89% coverage); not yet a confirmed site difference |

### Open-Meteo

| Finding | Evidence | Decision |
|---|---|---|
| Snow depth is unusable from either source | Archive bias swings +0.4 to +43 cm by winter (overall +14.6 cm, MAE 22.6 cm, n = 2079). Both sources near zero for all of winter 2025–26 (126 days) while stations had snow. Forecast depth in winters 2022–24 matches the station within ~2 cm, too close to be independent | Snow depth excluded in `merge_daily.py` |
| Archive and forecast are identical from winter 2022 | Same snowfall and temperature in every shared winter | Use the archive only; forecast columns are redundant |
| Archive snowfall is ~3× the station in winters 2014–2015 | 285 vs 90 cm (winter 2015) | Train from winter 2016 |
| Open-Meteo under-counts snowfall | 65–113% of station per winter, ~80% on average (2016–2025) | Correction-model target |
| Winter 2025–26 inputs are usable | Snowfall 66% of station, temperature within 1 °C | Keep that winter for snowfall and temperature |
| Winter temperature is within about 1 °C of the airport | Nov–Mar means, every winter 2014–2025 | Usable as-is |
| Models over-count snowing hours | ~670/yr (forecast, airport point) vs ~430/yr observed | Correction-model target |
| Models never produce freezing-rain codes | 0 hours in all Open-Meteo pulls | Freezing-precip flag comes **only** from GHCNh airport (175 h; Elmendorf had 375 h before it was dropped) |
| Model grid elevations are fine | UAA-area point 47 m, airport 32 m | No elevation correction needed |
| Archive data is short-range model output, not day-ahead forecasts | Open-Meteo method | Forecasts 1–3 days ahead will be less accurate than training data suggests; note in evaluation |
| Open-Meteo snowfall is a fixed 7:1 conversion of its frozen precipitation | Ratio is exactly 7.0 on most snow days | Its snowfall column adds nothing beyond precipitation minus rain; the real ratio at CoCoRaHS is nearer 14:1 |
| Using Open-Meteo snowfall as-is is off by 17–20 mm on a typical snow day | MAE per split: 17.1 / 20.3 / 18.0 mm (snow days), 6.6 / 9.3 / 5.8 mm (all days) | Baseline the correction model must beat |
| Simple scaling does not help | × 1.21 fitted on train leaves MAE unchanged (17.1 → 17.7 mm) | The error is which days get snow, not the overall amount |
| Open-Meteo shows snowfall on many days with none | False alarms on 18–22% of days; missed snow on ~1% | Correction model in two parts: does it snow, then how much |

### Modeling decisions so far

- **Training data:** winters 2016 onward, Open-Meteo archive inputs at the airport point, station ground truth.
- **Testing:** CoCoRaHS AK-AB-52 held out, and/or whole winters held out.
- **Yard predictions:** station-based estimates with Open-Meteo inputs at the yard's coordinates and
  ~5 cm uncertainty. The model takes no yard observations.
- **Manual yard measurements:** kept out of training; used only as a spot check of final
  predictions (limitation: the model cannot learn a yard-specific offset).
- **Split:** by whole winters. Train 2016–2021, validate 2022–2023, test 2024–2025.
- **Correction model:** two parts, one deciding whether it snows that day and one predicting how much.
- **Filters:** a standard Kalman filter on snow depth first, then an unscented Kalman filter
  (depth plus settling rate) as a comparison.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Skipping archive_<area>_hourly.csv (not found...)` | No Open-Meteo files for that area name | Check the name in `config/default_locations.json` or `python manual_location_input.py list`, then run `python ingest_openmeteo/ingest_om_archive.py --areas <name>` |
| `Unknown area(s): <name>. Available: …` | Name not in the chosen set (private names need `--private`; shareable names must not use it) | Use a name from the `Available:` list, or add/remove `--private` |
| `No areas saved in config/locations_private.json` | `--private` with no private areas | Add one with `python manual_location_input.py` (Enter at "Private area?") |
| `ModuleNotFoundError: No module named 'openmeteo_common'` | Open-Meteo script run with `python -m ingest_openmeteo.<script>` | Run it as a file: `python ingest_openmeteo/<script>.py` |
| `FileNotFoundError: … config/default_locations.json` | Open-Meteo script run from inside `ingest_openmeteo/` (or another folder) | `cd` into `base_dir/` and run `python ingest_openmeteo/<script>.py` |
| `Invalid area name '…'` | Name with uppercase, spaces, dashes or double underscores | Use lowercase letters, numbers and single underscores, e.g. `my_yard` |
| Daily station files suddenly start in a recent year | `ingest_ghcnd.py --start-year` overwrites all stations | Rerun `python ingest_ghcnd.py` with no `--start-year` |
| `HTTP 429 - Minutely API request limit exceeded` | Open-Meteo counts a 1-year/9-variable request as ~26 calls (600/min limit) | Built-in retry handles it. If years were `skipped`, wait a minute and rerun that script (with `--areas` / `--start-year` to fetch only what's missing) |
| `GH001: Large files detected` on `git push` | A file over 100 MB was committed (e.g. a raw `.psv`) | Add it to `.gitignore`, `git reset --soft origin/main`, `git rm --cached <file>`, commit again |
| `No file matching data/raw/ghcnd/...` | Script run from the wrong folder, or Module 1 not run | `cd` into `base_dir/`; run `ingest_ghcnd.py` |
| `PerformanceWarning: DataFrame is highly fragmented` | Many-column PSV read | Harmless; `df.copy()` after reading silences it |

---

## Roadmap

- [x] Module 1 — GHCN-Daily ingest (includes CoCoRaHS AK-AB-52 as `US1AKAB0052`)
- [x] Module 1b — GHCN-Hourly ingest
- [x] Module 2 — Open-Meteo ingest, split into `ingest_openmeteo/` (archive, historical forecast, live forecast, `ingest_om.py` runner); failed years and areas are skipped
- [x] Location files split: `default_locations.json` (stations), `locations.json` (shareable), `locations_private.json` (private, `--private`)
- [x] Module 1b — Elmendorf AFB removed from GHCN-Hourly ingest
- [x] Location helper, plotting helper
- [x] ~~Module 3 — CoCoRaHS ingest~~ → covered by Module 1
- [x] ~~Module 4 — Manual yard measurement log~~ → not a model input; collected by hand for post-result evaluation only
- [x] Module 5 — Align & merge onto one daily timeline
- [x] Module 6 — Feature engineering (correction-model features and target, Kalman observations)
- [ ] Pending — point `merge_daily.py`, `plots.py` and `tests/d.py` at the moved historical-forecast files
  (`data/raw/openmeteo/historical_forecast/`); until then they skip it (`om_fc_*` columns and forecast chart series missing, `tests/d.py` fails)
- [ ] Pending — update the "run …" hints in `build_features.py` and `plots.py` to `python ingest_openmeteo/ingest_om_archive.py`
- [ ] Pending — module docstring run commands in the Open-Meteo scripts and `ingest_om.py` (should read `python ingest_openmeteo/<script>.py`)
- [ ] Modeling — snowfall correction model → standard Kalman filter (depth only) → shovel-window advisory
- [ ] Comparison — unscented Kalman filter (depth + settling rate) vs the standard filter
- [ ] Evaluation — CoCoRaHS / held-out winters, plus manual yard spot checks

**Settings carried into modeling:** 5 cm snowfall alert threshold; wind excluded for now;
manual measurements up to ~24 cm (half of average ground-to-knee height).

## Data sources

- NOAA NCEI — GHCN-Daily (Access Data Service), including CoCoRaHS station AK-AB-52 (Anchorage 4.7 SSW)
- NOAA NCEI — GHCN-Hourly (GHCNh v1)
- Open-Meteo — Historical Weather API, Historical Forecast API and Forecast API
- CoCoRaHS — Station Snow Summary and Water Year Summary exports (reference copies in `data/manually_obtained/`)