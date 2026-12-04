# Changelog — 2026-11-27 session

Snow depth prediction app (Anchorage) — data pipeline work ahead of the Kalman filter.

Scope: changes applied up to and including `merge_daily.py`. Items discussed but not applied are listed under [Pending](#pending).

---

## Summary

- Ingest scripts now **update saved files by default** instead of re-downloading from 2000. Added `--full` for a complete re-fetch.
- `merge_daily.py` **rebuilt** for the current raw-file layout (source field names, Open-Meteo subfolders). It was broken before this session.
- Added **GHCNh hourly snow-depth cleaning** (`hourly_clean_depth.py`), applied in `merge_daily.py`.
- Added **WESD** (snowpack water equivalent) to the GHCN-Daily fetch and the merged output.
- Recovered from two data incidents: raw files cut down to 2026 only, and misnamed historical-forecast files.
- Removed `data/manually_obtained/`.

---

## Added

### `ingest_update.py` (new, project root)
Shared update logic for every ingest script that fetches from an earliest year.

| Function | Purpose |
|---|---|
| `add_args(p)` | Adds `--start-year` (default `None`, i.e. resume from the saved file) and `--full` |
| `plan(args, out_path, time_col)` | Chooses update or full mode and the first year to fetch; prints the mode |
| `resume_year(out_path, time_col)` | Year of (last saved timestamp − `OVERLAP_DAYS`); `None` when there's no file |
| `merge_saved(out_path, new, time_col, value_cols, freq)` | Saved rows + fetched rows. Fetched rows win on the same timestamp, and empty fetched rows never overwrite saved values. Keeps the gap-free timeline, column order and nullable types. Never drops a saved row. |

Settings: `DEFAULT_START_YEAR = 2000`, `OVERLAP_DAYS = 30` (late reports and quality-check revisions land in the recent month).

### `hourly_clean_depth.py` (new, project root)
`clean_snow_depth(h, daily_snwd)` adds `snow_depth_clean` and `depth_flag` to the GHCNh airport table, keeping the original `snow_depth`. Rules, in order:

| Flag | Rule | Setting |
|---|---|---|
| `early` | Before 2013: whole winters off by a steady factor | `FIRST_RELIABLE_YEAR = 2013` |
| `impossible` | < 0 or > 2,000 mm (e.g. 9,960 mm on 2012-04-23) | `MAX_DEPTH_MM = 2000` |
| `spike` | One reading jumps > 75 mm from both neighbours, the neighbours agree, and both are within 12 h | `SPIKE_MM = 75`, `MAX_GAP_H = 12` |
| `off_daily` | Day median > 150 mm from the daily airport depth on that day **and** the next | `DISAGREE_MM = 150` |
| `bad_month` | ≥ 50% of a month's checked days are `off_daily` | `BAD_MONTH_SHARE = 0.5` |

Hours without a reading stay blank and are never carried forward. The function works on row positions internally, because local-time indexes repeat an hour at the DST change.

Result on the airport file: 14,724 kept, 5,275 `early`, 23 `off_daily`, 2 `spike`. From 2013 on, 99.8% of readings are kept, and end-of-day depth vs daily depth has a 6.7 mm average error (r = 0.998).

### WESD in the GHCN-Daily fetch
`ingest_ghcnd.py` `DATATYPES` now includes `WESD` (water equivalent of snow on the ground, mm). History was backfilled with `--full`.

| Station | Days with WESD |
|---|---|
| Forecast Office `USC00500275` | 3,574 |
| Airport `USW00026451` | 2,672 |
| CoCoRaHS `US1AKAB0052` | 5 |

### New outputs
- `data/processed/ghcnh_airport_depth_clean.csv`: `ts_utc`, `ts_local`, `snow_depth`, `snow_depth_clean`, `depth_flag`. Written by `merge_daily.py`.
- New columns in `data/processed/daily_<area>.csv`:

| Column | Meaning |
|---|---|
| `obs_snwd_swe_mm` | Forecast Office WESD (59% coverage from 2015) |
| `ap_snwd_mm` | Last clean GHCNh reading of the day (end-of-day depth) |
| `ap_snwd_readings` | Number of clean hourly readings that day |
| `ap_snwd_removed` | Number of readings removed that day |

---

## Changed

### Ingest scripts: update mode by default
Applies to `ingest_ghcnd.py`, `ingest_ghcnh.py`, `ingest_openmeteo/ingest_om_archive.py` and `ingest_openmeteo/ingest_om_hist_forecast.py`. `ingest_openmeteo/openmeteo_common.py` gets shared support.

| Command | Saved file exists | No saved file |
|---|---|---|
| no flags | **Update**: fetch from the year of (last date − 30 days), merge | Full fetch from 2000 |
| `--start-year YYYY` | Update from YYYY, older rows kept | Full fetch from YYYY |
| `--full` | Fetch from `--start-year` (default 2000) and **replace** the file | Same |

Per-script changes:
- `out_path` is set before fetching; `upd.plan(...)` picks the mode; `upd.merge_saved(...)` runs before saving in update mode.
- `openmeteo_common.py`: adds the project root to `sys.path` and imports `ingest_update`; `save()` gains a `merge=False` parameter.
- If a fetch fails, nothing is written and the saved file is unchanged.
- `ingest_om_forecast.py` is unchanged: a rolling window, overwritten by design. `ingest_om.py` now runs updates by default; for a full re-fetch, run each script with `--full`.

### `merge_daily.py`: rebuilt for the current raw data
The previous version expected the old unit-suffixed raw column names and a flat Open-Meteo folder, and crashed on its first read.

| Change | Detail |
|---|---|
| Field-name maps | `GHCND_NAMES`, `GHCNH_NAMES` and `OM_NAMES` rename source names (`SNWD`, `temperature`, `temperature_2m`, …) to the existing output names. **Output schema unchanged**, so `build_features.py` runs as before. |
| Snowfall units | `OM_SNOWFALL_CM_TO_MM = 10.0`: raw Open-Meteo `snowfall` is in cm |
| Open-Meteo paths | `OM_FILES`: `openmeteo/archive/archive_<area>_hourly.csv` → `om_arch_*`; `openmeteo/historical_forecast/historical_forecast_<area>_hourly.csv` → `om_fc_*` |
| `load_daily` | Parses `DATE`, then renames |
| `load_hourly(path, time_col)` | GHCNh uses `ts_utc`, Open-Meteo uses `time` |
| `airport_hourly_block(ap_daily_snwd)` | Runs `clean_snow_depth`, saves the cleaned hourly file, prints flag counts, adds the `ap_snwd_*` columns |
| `station_block` | Adds `obs_snwd_swe_mm` (Forecast Office WESD) |
| `pd.concat(..., sort=True)` | Silences the pandas 4 deprecation warning |
| `obs_filled` | `.astype("boolean").fillna(False)` removes a FutureWarning |

Verified output: 2015-01-01 → 2026-11-26 (4,348 days). Per-winter snowfall matches the README findings (e.g. winter 2015 archive 285 cm vs station 90 cm; archive about 80% of station on average).

---

## Fixed

| Issue | Cause | Resolution |
|---|---|---|
| Raw GHCN-Daily and Open-Meteo archive files cut down to 2026 only | The old scripts replaced the whole file; running with `--start-year 2026` overwrote 26 years of history | Files restored and re-fetched. Update mode now prevents this: `--start-year` merges instead of replacing. |
| Stray `archive_*_hourly.csv` files in `historical_forecast/` | `ingest_om_hist_forecast.py` was given the archive file name; with no matching file it ran full fetches under the wrong name | File name corrected to `historical_forecast_{point}_hourly.csv`; stray files deleted. The real historical-forecast files were never touched. |
| `merge_daily.py` failed to run | Ingest switched to source field names and Open-Meteo moved into subfolders | Rebuilt (see [Changed](#changed)) |
| Historical-forecast columns missing from the merge (README pending item) | Old forecast path | Covered by the `OM_FILES` paths |

---

## Removed

- `data/manually_obtained/`: hand-downloaded reference copies (CoCoRaHS exports, NCEI CSV, GHCNh `.psv`). No script read it.
  - The four git-tracked files can be restored with `git restore data/manually_obtained` until the deletion is committed.
  - The 693 MB `.psv` was never in git; it's re-downloadable from NCEI if ever needed.

---

## Data findings

| Finding | Evidence | Decision |
|---|---|---|
| GHCNh hourly depth has whole bad periods, not just isolated glitches | Hourly vs daily: 13–37% in 2000–02, ~65% in Jan–Feb 2010, ~1.5× in Dec 2011–Apr 2012; 88% of days within 30 mm from 2013 | Drop before 2013, check the rest against daily depth |
| Big within-day hourly depth jumps are real storms | Hours flagged snowing; daily snowfall matches | Kept |
| GHCNh depth values are rounded inches stored as cm | Steps of 30, 50, 80, 130, 150, 180 mm | Account for in measurement noise `R` |
| Open-Meteo `snow_depth` can't usefully be corrected | Winter bias 0 to +34 cm; 2024 r = 0.03; 2025 all zero; a fixed rescale cut test error only 25.8 → 24.9 cm; daily-change r = 0.45 | Kept out of the model; use as an evaluation baseline |
| **Airport reports WESD** (corrects `DATA_SOURCES.md`, which lists it as not reported) | 2,672 days | Could fill Forecast Office WESD gaps, as done for depth |
| Starting values for the filter, from the raw data | New snow → depth ≈ 0.84 × snowfall (r = 0.91); melt ≈ 4 mm per °C of TMAX above 0; settling ≈ 6 mm/day on cold days; station snow-to-water ratio ≈ 13.7:1 vs Open-Meteo's fixed 7:1 | Starting values for `kf_params.py` |

---

## Pending

### Not applied yet
- **`build_features.py`**: add snow water (`om_swe_mm` = precipitation − rain) and station `obs_tmax_c` for the filter's predict step.
- **`plots.py`, `tests/d.py`**: point at `data/raw/openmeteo/historical_forecast/`.
- **`build_features.py`, `plots.py`, Open-Meteo script docstrings**: update the "run …" hints to `python ingest_openmeteo/<script>.py`.

### Docs to update
- `README.md`: update mode and `--full` (ingest sections, "Default date ranges"); the `merge_daily.py` module section (WESD, depth cleaning, new columns); `hourly_clean_depth.py`; the roadmap.
- `README.md`: remove the `data/manually_obtained/` references (lines ~81, 370–371, 403, 592) and pick a home for hand-collected yard measurements (e.g. `data/yard_measurements/`).
- `data/DATA_SOURCES.md`: mark WESD ✅ and record that the airport reports it; repoint the line-92 coverage source to `data/raw/ghcnd/USC00500275_anchorage_forecast_office.csv`; add update mode to "Default date ranges".

### Proposed next work
- **Open-Meteo Previous Runs API** ingest (`ingest_om_previous_runs.py`): forecasts at fixed 1–7 day lead times from Jan 2024, for real forecast accuracy. Merge as `om_d1_*`, `om_d2_*`, `om_d3_*`.
- **`eval_openmeteo.py`**: snowfall error, bias, false-alarm and miss rates, 5 cm alert hit and false-alarm rates, temperature error, by source, lead time, winter and month.
- **`kf_params.py`**: fit the snow-to-depth factor, melt and settling rates on train winters; starting `Q` and `R`; save to JSON.
- **`kalman_daily.py`**: a standard Kalman filter on daily depth, first run with station snowfall to validate the equations, then with Open-Meteo input.
- **Correction model**: two parts (does it snow; how much); its output becomes the filter's snowfall input and feeds `Q`.
