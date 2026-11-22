# Data sources: fetched CSVs vs. what the sources offer

Cross-reference of every raw CSV the ingest scripts write against the fields each source makes
available. It reflects the scripts as of 22 Nov 2026, after the switch to source field names
(`ingest_ghcnd.py`, `ingest_ghcnh.py`, `ingest_openmeteo/openmeteo_common.py`).

**Legend**

| Mark | Meaning |
|---|---|
| ✅ | Fetched and saved under the source's name |
| 🔧 | Fetched and used by the script, but not saved (e.g. quality codes, raw weather codes) |
| ➕ | Created by the script; no source field of that name |
| ⬜ | Available from the source, not fetched |

## Summary

| Output file | Source | Saved source fields | Created by script | Notable fields not fetched |
|---|---|---|---|---|
| `data/raw/ghcnd/<station>_<name>.csv` | GHCN-Daily (NCEI Access Data Service) | 7 (`DATE` + 6 elements) | `station` | `WESD`, `TOBS`, `WT**` weather types, wind |
| `data/raw/ghcnh/USW00026451_ted_stevens_airport_hourly.csv` | GHCN-Hourly (PSV by year) | 5 | `ts_utc`, `ts_local`, `station`, 3 weather flags | wind, visibility, `wet_bulb_temperature`, `pres_wx_AW*`, multi-hour precipitation |
| `data/raw/openmeteo/archive/archive_<area>_hourly.csv` | Open-Meteo Historical Weather API | 10 (`time` + 9 variables) | `ts_local`, 3 weather flags | wind, pressure, `apparent_temperature`, soil |
| `data/raw/openmeteo/historical_forecast/historical_forecast_<area>_hourly.csv` | Open-Meteo Historical Forecast API | 10 | `ts_local`, 3 weather flags | as forecast below |
| `data/raw/openmeteo/live_forecast/live_forecast_<area>_hourly.csv` | Open-Meteo Forecast API | 10 | `ts_local`, `fetched_utc`, 3 weather flags | `showers`, `freezing_level_height`, `precipitation_probability`, wind |

### Default date ranges

What each script fetches when run with no options. All end dates move with today's date.

| Script | Default start | Default end | Option to change | Notes |
|---|---|---|---|---|
| `ingest_ghcnd.py` | 2000-01-01 | today | `--start-year`, `--end-year` | One request per year per station |
| `ingest_ghcnh.py` | 2000-01-01 | current year | `--start-year`, `--end-year` | Stations listed in `STATIONS` only; files from removed stations are not deleted |
| `ingest_om_archive.py` | 2000-01-01 | today − 6 days | `--start-year` | Archive reaches back to 1940; earlier than 2000 has no station truth to train against |
| `ingest_om_hist_forecast.py` | 2000-01-01 | yesterday | `--start-year` | API data only exists from 2021–2022, so earlier years come back empty |
| `ingest_om_forecast.py` | 1 day back | 7 days ahead | `--past-days` (0–92), `--forecast-days` (1–16) | Rolling window; each run overwrites the file |

`ingest_om.py` runs the three Open-Meteo scripts with these defaults and passes on only `--private`.
Run every ingest script from the project root: output and config paths are relative to the folder you run from.

---

## 1. GHCN-Daily (`ingest_ghcnd.py`)

Request: `dataset=daily-summaries`, `dataTypes=SNWD,SNOW,PRCP,WESF,TMAX,TMIN`, `units=metric`,
`includeAttributes=true`. One file per station: Forecast Office `USC00500275`, airport `USW00026451`,
CoCoRaHS AK-AB-52 `US1AKAB0052`.

### Columns in the CSV

| CSV column | Source field | Unit (`units=metric`) | Treatment |
|---|---|---|---|
| `DATE` | `DATE` | date | ✅ Every calendar day gets a row; missing days are empty |
| `station` | (`STATION`) | — | ➕ Station ID inserted by the script, not read from the response |
| `SNWD` | `SNWD` snow depth | mm | ✅ Blanked where the quality flag is set |
| `SNOW` | `SNOW` snowfall | mm | ✅ Same |
| `PRCP` | `PRCP` precipitation | mm | ✅ Same |
| `WESF` | `WESF` water equivalent of snowfall | mm | ✅ Same |
| `TMAX` | `TMAX` max temperature | °C | ✅ Same |
| `TMIN` | `TMIN` min temperature | °C | ✅ Same |
| — | `<ELEMENT>_ATTRIBUTES` (mflag, qflag, sflag, obs time) | — | 🔧 Quality flag used for masking, then dropped |

A requested element the station doesn't report still gets a column, filled with blanks.

### What each station actually reports

| Element | Definition | Forecast Office | Airport | CoCoRaHS | In CSV |
|---|---|---|---|---|---|
| `PRCP` | Precipitation | ● 100% | ● | ● | ✅ |
| `SNOW` | Snowfall | ● 98% | ● | ● | ✅ |
| `SNWD` | Snow depth | ● 98% | ● | ● | ✅ |
| `TMAX` / `TMIN` | Max / min temperature | ● 100% | ● | — | ✅ (blank at CoCoRaHS) |
| `WESF` | Water equivalent of snowfall | — | — | ● | ✅ (blank at the two NWS stations) |
| `WESD` | Water equivalent of snow on the ground | ● 37% | — | — | ⬜ |
| `TOBS` | Temperature at observation time | ● 100% | — | — | ⬜ |
| `MDPR` | Multiday precipitation total | ○ ~0% | — | — | ⬜ |
| `AWND` | Average daily wind speed | — | ● | — | ⬜ |
| `WSF2` / `WDF2` | Fastest 2-minute wind speed / direction | — | ● | — | ⬜ |
| `WSF5` / `WDF5` | Fastest 5-second wind speed / direction | — | ● | — | ⬜ |
| `PGTM` | Peak gust time | — | ● | — | ⬜ |
| `WT01` | Fog, ice fog or freezing fog | ● 3% | ● | — | ⬜ |
| `WT02` | Heavy fog | — | ● | — | ⬜ |
| `WT03` | Thunder | ● <1% | — | — | ⬜ |
| `WT04` | Ice pellets, sleet, snow pellets, small hail | ● <1% | — | — | ⬜ |
| `WT05` | Hail | ● <1% | ● | — | ⬜ |
| `WT06` | Glaze or rime | ● <1% | ● | — | ⬜ |
| `WT08` | Smoke or haze | — | ● | — | ⬜ |
| `WT11` | High or damaging winds | ○ ~0% | — | — | ⬜ |

● reported · ○ listed but almost never filled · — not seen.
How this was checked: Forecast Office from the manually downloaded full record
(`data/manually_obtained/ghcn-d/USC00500275.csv`, share of days with a value since 2000); airport
from January 2025; CoCoRaHS from Nov 2024–Mar 2025. The airport and CoCoRaHS columns are
samples, so an element missing there may still appear in other months.

**Worth knowing**
- `WESD` (snowpack water content) exists only at the Forecast Office, on about a third of days.
  It's the only measure of snowpack density in the pipeline (`WESF` ÷ `SNOW` at CoCoRaHS gives
  new-snow density only), which matters for the planned settling-rate state in the unscented Kalman filter.
- The `WT**` flags are daily yes/no weather types. Freezing-rain detection currently comes only
  from GHCNh; `WT04`/`WT06` are a daily cross-check that isn't used.
- `TOBS` helps explain observation-time effects at the Forecast Office (daily values end at the
  observer's reading time, not midnight).

---

## 2. GHCN-Hourly (`ingest_ghcnh.py`)

Request: yearly PSV files `GHCNh_USW00026451_<year>.psv`. Header names are lowercased on read
(`pres_wx_MW1` → `pres_wx_mw1`). Raw reports are grouped into whole hours.

### Columns in the CSV

| CSV column | Source field | Unit | Treatment |
|---|---|---|---|
| `ts_utc` | (report time) | UTC | ➕ Hour label: reports from the previous :53 to this :53 are grouped into the next whole hour |
| `station` | (station ID) | — | ➕ Inserted by the script |
| `ts_local` | — | America/Anchorage | ➕ |
| `temperature` | `temperature` | °C | ✅ Mean of the hour's reports |
| `dew_point_temperature` | `dew_point_temperature` | °C | ✅ Mean |
| `relative_humidity` | `relative_humidity` | % | ✅ Mean |
| `precipitation` | `precipitation` | mm | ✅ Max, so the extra in-between reports aren't counted twice |
| `snow_depth` | `snow_depth` | mm | ✅ Last reading in the hour |
| `snow_intensity` | from `pres_wx_MW1–3`, `pres_wx_AU1–3` | 0–3 | ➕ 0 none, 1 light, 2 moderate, 3 heavy; blowing and drifting snow ignored |
| `freezing_precip` | from `pres_wx_MW1–3`, `pres_wx_AU1–3` | yes/no | ➕ Freezing rain or drizzle, or ice pellets |
| `snowing` | from `snow_intensity` | yes/no | ➕ |
| — | `<variable>_quality_code` | — | 🔧 Values whose code isn't in the pass list are blanked, then dropped |
| — | `pres_wx_MW1–3`, `pres_wx_AU1–3` | code | 🔧 Used for the flags above, not saved |

### Available, not fetched

| Source field | Description | Unit | Relevance |
|---|---|---|---|
| `pres_wx_AW1–3` | Present weather, automated (AW) | code | The flags use MW and AU codes only; AW is a third set of weather codes |
| `wind_speed`, `wind_gust`, `wind_direction` | Wind | m/s, degrees | Drifting snow affects measured depth |
| `visibility` | Visibility | km | Snowfall intensity proxy |
| `wet_bulb_temperature` | Wet-bulb temperature | °C | Rain/snow split near 0 °C |
| `precipitation_3_hour` … `precipitation_24_hour` | 3- to 24-hour totals (3, 6, 9, 12, 15, 18, 21, 24) | mm | Cross-check for hourly sums |
| `sky_cover_1–3`, `sky_cover_baseht_1–3` | Cloud layers and base heights | oktas/code, m | |
| `station_level_pressure`, `sea_level_pressure`, `altimeter`, `pressure_3hr_change` | Pressure | hPa | |
| `remarks` | Free-text remarks | — | |

Each variable also has attribute columns, like the quality code the script uses. Which of these
the airport actually reports wasn't checked here.

---

## 3. Open-Meteo (`ingest_openmeteo/`)

Request: `hourly=temperature_2m,dew_point_2m,relative_humidity_2m,precipitation,rain,snowfall,snow_depth,weather_code,cloud_cover`,
`timezone=GMT`, no unit parameters (so the API defaults apply). All three files have the same columns;
the live forecast adds `fetched_utc`.

Each API saves to its own subfolder of `data/raw/openmeteo/`, named the same as the file prefix:
`archive/`, `historical_forecast/`, `live_forecast/`.


### Columns in the CSVs

| CSV column | Source field | Unit (API default) | Treatment |
|---|---|---|---|
| `time` | `time` | UTC | ✅ Read as UTC |
| `ts_local` | — | America/Anchorage | ➕ |
| `fetched_utc` | — | UTC | ➕ Live forecast only: when the forecast was pulled |
| `temperature_2m` | `temperature_2m` | °C | ✅ |
| `dew_point_2m` | `dew_point_2m` | °C | ✅ |
| `relative_humidity_2m` | `relative_humidity_2m` | % | ✅ |
| `precipitation` | `precipitation` | mm | ✅ Archive: rain + snow. Forecast: rain + showers + snow |
| `rain` | `rain` | mm | ✅ |
| `snowfall` | `snowfall` | **cm** | ✅ Not converted |
| `snow_depth` | `snow_depth` | **m** | ✅ Not converted |
| `cloud_cover` | `cloud_cover` | % | ✅ |
| `weather_code` | `weather_code` | WMO code | ✅ |
| `snow_intensity` | from `weather_code` | 0–3 | ➕ 71/77/85 → 1, 73 → 2, 75/86 → 3 |
| `snowing` | from `snow_intensity` | yes/no | ➕ |
| `freezing_precip` | from `weather_code` | yes/no | ➕ Codes 56, 57, 66, 67 |

The API's units are printed in each run's summary (`API units: snowfall=…`). With no unit parameters
in the request they stay at the defaults above.

### Available, not fetched

| Source field | Historical Weather (archive) | Forecast / Historical Forecast | Relevance |
|---|---|---|---|
| `showers` | — | ⬜ | **Forecast `precipitation` includes showers, but `rain` doesn't.** "Precipitation minus rain" isn't frozen precipitation in the forecast files without it |
| `freezing_level_height` | — | ⬜ | Altitude of the 0 °C level; rain/snow split |
| `precipitation_probability` | — | ⬜ | Forecast uncertainty |
| `apparent_temperature` | ⬜ | ⬜ | |
| `pressure_msl`, `surface_pressure` | ⬜ | ⬜ | |
| `cloud_cover_low` / `_mid` / `_high` | ⬜ | ⬜ | |
| `visibility` | — | ⬜ | |
| `wind_speed_10m`, `wind_direction_10m`, `wind_gusts_10m` (+ higher levels) | ⬜ | ⬜ | Drifting snow |
| `et0_fao_evapotranspiration`, `vapour_pressure_deficit` | ⬜ | ⬜ | Melt and sublimation proxies |
| `soil_temperature_*`, `soil_moisture_*` | ⬜ (0–7 cm and deeper) | ⬜ (0–54 cm) | Ground temperature under the snowpack |
| `shortwave_radiation`, `direct_radiation`, `diffuse_radiation` | ⬜ | ⬜ | Melt |
| `sunshine_duration`, `is_day`, `uv_index`, `cape` | partly | ⬜ | |
| Pressure-level variables (`temperature_850hPa`, …) | — | ⬜ | |

**Worth knowing**
- `snowfall` is a fixed conversion of frozen precipitation: the docs say divide by 7 to get water
  equivalent in mm. This matches the README finding that the snowfall/precipitation ratio is exactly 7.0.
- The archive's `snow_depth` comes from ERA5-Land, which Open-Meteo notes tends to overestimate it.
  The pipeline already excludes Open-Meteo snow depth.
- Defaults: precipitation and rain in mm, snowfall in cm, snow depth in m. `precipitation_unit=inch`
  would switch precipitation and snowfall to inches.

---

## Same quantity across sources

| Quantity | GHCN-Daily | GHCN-Hourly | Open-Meteo |
|---|---|---|---|
| Time | `DATE` (day) | `ts_utc` (hour, script-made) | `time` (hour) |
| Air temperature | `TMAX`, `TMIN` (°C, daily) | `temperature` (°C) | `temperature_2m` (°C) |
| Dew point | — | `dew_point_temperature` (°C) | `dew_point_2m` (°C) |
| Relative humidity | — | `relative_humidity` (%) | `relative_humidity_2m` (%) |
| Precipitation | `PRCP` (mm) | `precipitation` (mm) | `precipitation` (mm) |
| Rain only | — | — | `rain` (mm) |
| New snowfall | `SNOW` (mm) | — | `snowfall` (**cm**) |
| Snowfall water equivalent | `WESF` (mm, CoCoRaHS) | — | `snowfall` ÷ 7 (mm, fixed ratio) |
| Snow depth | `SNWD` (mm) | `snow_depth` (mm) | `snow_depth` (**m**) |
| Snowpack water content | `WESD` ⬜ (mm, Forecast Office) | — | — |
| Cloud cover | — | `sky_cover_*` ⬜ | `cloud_cover` (%) |
| Weather type | `WT**` ⬜ (daily flags) | `pres_wx_*` 🔧 → flags | `weather_code` → flags |
| Snowing / freezing flags | — | `snow_intensity`, `snowing`, `freezing_precip` ➕ | same names ➕ |

Snowfall and snow depth now differ in unit between sources (mm vs cm vs m), so any comparison has to
convert first. `merge_daily.py`, `plots.py` and `tests/` still expect the old converted names and need
updating (pending).

They also read Open-Meteo files from `data/raw/openmeteo/<source>_<area>_hourly.csv`; the files now
live at `data/raw/openmeteo/<source>/<source>_<area>_hourly.csv`, with `<source>` one of `archive`,
`historical_forecast`, `live_forecast`.


---

## Sources

- GHCN-Daily element definitions: https://www.ncei.noaa.gov/pub/data/ghcn/daily/readme.txt
- Station inventories (airport and CoCoRaHS samples): NCEI Access Data Service,
  `https://www.ncei.noaa.gov/access/services/data/v1?dataset=daily-summaries&stations=<ID>&format=json`
- GHCN-Hourly documentation: https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/doc/ghcnh_DOCUMENTATION.pdf
- GHCN-Hourly variable list and units (third-party summary): https://seastersdb.readthedocs.io/en/stable/data/ghcnh.html
- Open-Meteo Historical Weather API: https://open-meteo.com/en/docs/historical-weather-api
- Open-Meteo Forecast API: https://open-meteo.com/en/docs
- Open-Meteo Historical Forecast API: https://open-meteo.com/en/docs/historical-forecast-api
