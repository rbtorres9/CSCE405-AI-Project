# Snow Depth Prediction — Data Pipeline

Data pipeline for a snow-depth prediction app targeting **Anchorage, Alaska**.
The app's goal: advise when to shovel/clear snow at home.
The planned model is a **Kalman filter** fed by a **learned snowfall-correction model**.

This document covers the **data ingestion stage** (Modules 1–2) plus helper tools.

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
ai/
├── requirements.txt
├── README.md
├── .gitignore                   # see "Version control"
├── ingest_ghcnd.py              # Module 1  – GHCN-Daily stations
├── ingest_ghcnh.py              # Module 1b – GHCN-Hourly airport obs
├── ingest_openmeteo.py          # Module 2  – Open-Meteo reanalysis + forecasts
├── manual_location_input.py     # helper   – named coordinates
├── plots.py                     # helper   – quick-look charts
├── config/
│   └── locations.json           # created by manual_location_input.py
└── data/
    ├── raw/
    │   ├── ghcnd/               # daily station CSVs
    │   ├── ghcnh/               # hourly station CSVs
    │   └── openmeteo/           # <source>_<area>_hourly.csv
    └── plots/                   # PNGs from plots.py --save
```

All paths are relative: **run every script from the `ai/` folder.**

---

## Quick start

```bash
# 1. Name your locations (airport is added automatically)
python manual_location_input.py add "yard" 61.1897 -149.8247

# 2. Download data
python ingest_ghcnd.py                 # daily stations, 2000 → now
python ingest_ghcnh.py                 # hourly airport obs, 2015 → now
python ingest_openmeteo.py             # model data for every saved area

# 3. Look at it
python plots.py coverage --area yard
python plots.py season --season 2024 --area yard
python plots.py compare --area airport
```

---

## Modules

### Module 1 — `ingest_ghcnd.py` (GHCN-Daily)

Daily station observations from the NCEI Access Data Service.

| Station | ID | Role |
|---|---|---|
| Anchorage Forecast Office | `USC00500275` | **Primary** snow-depth ground truth |
| Ted Stevens Intl Airport | `USW00026451` | Gap-filler for the primary |

- Elements: `SNWD` (snow depth), `SNOW` (new snowfall), `PRCP`, `TMAX`, `TMIN`, metric units.
- Values with a non-blank NOAA quality flag are set to NaN.
- Every calendar day gets a row; missing days are explicit NaN.
- Downloads year by year to avoid timeouts.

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
| Ted Stevens Intl Airport | `USW00026451` | Main hourly source |
| Elmendorf AFB | `USW00026401` | Backup (temperature/humidity only; precip only 17% covered) |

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

### Module 2 — `ingest_openmeteo.py` (Open-Meteo)

Hourly model data for every area in `config/locations.json`.

| Source | Endpoint | Period | Meaning |
|---|---|---|---|
| `archive` | `archive-api.open-meteo.com/v1/archive` | 2015 → ~5 days ago | Reanalysis: what the weather *was* |
| `forecast` | `historical-forecast-api.open-meteo.com/v1/forecast` | 2022 → yesterday | Archived forecasts: what the app will *see* live |

Why both: the correction model must learn from forecasts, because that's what it gets at run time.
Training on reanalysis alone would be over-optimistic.

- Units read from the API response and converted to mm / °C / % (snowfall arrives in cm, snow depth in m).
- WMO weather codes mapped to the same `snow_intensity` scale as GHCNh
  (71/77/85 → 1, 73 → 2, 75/86 → 3); freezing codes 56/57/66/67.
- **Rate limiting:** retries on HTTP 429 (waits 65 s × attempt, 3 attempts) and pauses 10 s between chunks.

```bash
python ingest_openmeteo.py                                  # all sources, all areas
python ingest_openmeteo.py --sources forecast               # only re-download forecasts
python ingest_openmeteo.py --areas yard                     # only one area
python ingest_openmeteo.py --start-year 2015 --forecast-start 2022
```

**Output:** `data/raw/openmeteo/<source>_<area>_hourly.csv`

---

## Helpers

### `manual_location_input.py` — named coordinates

Stores area names and coordinates in `config/locations.json`. Names become file-safe keys
(`"My Yard"` → `my_yard`), and that key is used in Open-Meteo file names.

```bash
python manual_location_input.py                                  # interactive (paste "lat, lon" from Google Maps)
python manual_location_input.py add "My Yard" 61.1897 -149.8247
python manual_location_input.py add "My Yard" 61.19 -149.82 --force   # overwrite
python manual_location_input.py list
python manual_location_input.py remove my_yard
```

- `airport` (Ted Stevens) is seeded on first use. It's needed for the model-vs-station bias check.
- Warns if a point is >100 km from downtown Anchorage (usually a missing minus sign on longitude).

### `plots.py` — quick-look charts

| Command | Chart |
|---|---|
| `season --season YYYY` | Daily snow depth for one winter (Oct–May): stations vs Open-Meteo |
| `event --start D --end D` | Hourly storm close-up: depth / precip / temperature panels, snowing hours shaded, freezing precip marked |
| `compare` | Model vs station scatter with 1:1 line; prints bias and MAE |
| `coverage` | Monthly heatmap of % data present per source |

Common options: `--area <key>` (default `yard`), `--save` (PNG to `data/plots/`), `--dark`.

```bash
python plots.py coverage --area yard
python plots.py season --season 2024 --area yard
python plots.py event --start 2024-12-01 --end 2024-12-07 --area yard
python plots.py compare --area airport --save
```

Colors are fixed per source in every chart: Forecast Office blue · Airport orange ·
Open-Meteo archive green · Open-Meteo forecast yellow.
All times are shown in Anchorage local time.

---

## Version control

The repo tracks **code, docs and hand-collected data**. Anything a script can re-create, and anything personal, stays out (see `.gitignore`).

| Path | Tracked? | Why |
|---|---|---|
| `*.py`, `requirements.txt`, `README.md`, `.gitignore` | ✅ | Source and docs |
| `data/raw/ghcnd/`, `data/raw/ghcnh/`, `data/raw/openmeteo/` | ❌ | Re-download anytime with the ingest scripts |
| `data/plots/` | ❌ | Regenerate with `plots.py --save` |
| `config/locations.json` | ❌ | Contains home coordinates |
| Future `data/raw/cocorahs/`, manual yard log (Modules 3–4) | ✅ | Can't be re-downloaded; ignore rules name each download folder, not all of `data/raw/` |
| `.venv/`, `__pycache__/`, `.vscode/`, `.idea/` | ❌ | Local environment / editor files |
| `Thumbs.db`, `desktop.ini`, `.DS_Store`, `~$*` | ❌ | OS and OneDrive/Office temp files |

**New teammate setup:** after cloning, recreate the ignored parts locally:

```bash
pip install -r requirements.txt
python manual_location_input.py add "yard" <lat> <lon>   # creates config/locations.json (airport added automatically)
python ingest_ghcnd.py
python ingest_ghcnh.py
python ingest_openmeteo.py
```

**If something ignored was committed earlier**, git keeps tracking it. Stop tracking it without deleting the local copy:

```bash
git rm -r --cached data/raw/ghcnd data/raw/ghcnh data/raw/openmeteo data/plots config/locations.json
```

**Adding a new data source:** if its data comes from a script, add its `data/raw/<source>/` folder to `.gitignore`. If it's collected by hand, commit it.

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
| `tmax_c`, `tmin_c` | °C | |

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

### `data/raw/openmeteo/*_hourly.csv` — one row per hour

| Column | Unit |
|---|---|
| `ts_utc`, `ts_local` | UTC / local |
| `temp_c`, `dewpt_c` | °C |
| `rh_pct`, `cloud_pct` | % |
| `prcp_mm`, `rain_mm`, `snowfall_mm`, `snwd_mm` | mm |
| `wx_code` | WMO code |
| `snow_intensity`, `snowing`, `freezing_precip` | 0–3 / bool / bool |

---

## Data findings & decisions

| Finding | Evidence | Decision |
|---|---|---|
| Forecast Office and Airport daily snow depth are effectively the **same measurement** | 83.7% identical days, r = 0.998, mean diff 0 mm, same peak date | Use Forecast Office; fill its gaps from Airport. **Never** feed both to the Kalman filter as independent observations |
| Forecast Office is **not** in GHCN-Hourly | HTTP 404 | Hybrid: daily truth from GHCNd, hourly timing from GHCNh airport |
| Airport hourly data is strong | temp 99.9%, precip 89.6%, depth ~7 readings/day when snow is on the ground | Main hourly source |
| Elmendorf is weak | precip 17%, depth 3/day | Backup for temperature/humidity only |
| 2026 GHCNh file has ~6× normal rows | 70,332 vs ~12,000 | Duplicates merged in `tidy()` |
| Open-Meteo **reanalysis** snow depth is far too high | median 860 mm (yard) / 580 mm (airport) vs 305 mm station | Not ground truth; at most a feature (its changes, not its level) |
| Open-Meteo **forecast** snow depth is closer | median 370 mm (yard) / 270 mm (airport) | Different year ranges; compare matching years in Module 5 |
| Models over-count snowing hours | ~670/yr (forecast, airport) vs ~430/yr observed | Correction model target |
| Models never produce freezing-rain codes | 0 hours in all Open-Meteo pulls | Freezing-precip flag (ice under/over snow) comes **only** from GHCNh (175 h airport, 375 h Elmendorf) |
| Model grid elevations are fine | yard 47 m, airport 32 m | No elevation correction needed |
| Historical forecasts are built from early forecast hours | Open-Meteo method | 1–3 day forecasts will be less accurate than the archive suggests; note in evaluation |

Yard-specific variation must come from **CoCoRaHS AK-AB-52** and **manual yard measurements**,
since the two daily stations measure the same snowpack.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `Skipping archive_yard_hourly.csv (not found...)` | No Open-Meteo files for that area name | `python manual_location_input.py list`, then `--area <key>`, or run `ingest_openmeteo.py --areas <key>` |
| `HTTP 429 - Minutely API request limit exceeded` | Open-Meteo counts a 1-year/9-variable request as ~26 calls (600/min limit) | Built-in retry handles it; or wait a minute and use `--sources forecast` to resume |
| `ModuleNotFoundError: No module named 'locations'` | Helper was renamed | Import must be `from manual_location_input import load_locations` |
| `No file matching data/raw/ghcnd/...` | Script run from the wrong folder, or Module 1 not run | `cd` into `ai/`; run `ingest_ghcnd.py` |
| `PerformanceWarning: DataFrame is highly fragmented` | Many-column PSV read | Harmless; `df.copy()` after reading silences it |
| `UserWarning: pattern ... has match groups` | Capturing groups in regex | Use non-capturing `(?:...)` groups |

---

## Roadmap

- [x] Module 1 — GHCN-Daily ingest
- [x] Module 1b — GHCN-Hourly ingest
- [x] Module 2 — Open-Meteo ingest
- [x] Location helper, plotting helper
- [ ] Module 3 — CoCoRaHS AK-AB-52 ingest
- [ ] Module 4 — Manual yard measurement log
- [ ] Module 5 — Align & merge onto one timeline; bias analysis on matching years
- [ ] Module 6 — Feature engineering (correction-model features, Kalman observations)
- [ ] Modeling — snowfall correction model → Kalman filter → shovel-window advisory

**Settings carried into modeling:** 5 cm snowfall alert threshold; wind excluded for now;
manual measurements up to ~24 cm (half of average ground-to-knee height).

## Data sources

- NOAA NCEI — GHCN-Daily (Access Data Service)
- NOAA NCEI — GHCN-Hourly (GHCNh v1)
- Open-Meteo — Historical Weather API and Historical Forecast API
- CoCoRaHS — Station AK-AB-52 (Anchorage 4.7 SSW) *(Module 3, pending)*