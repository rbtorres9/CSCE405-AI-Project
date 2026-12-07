# Changelog — 2026-12-06 session (part 3): forecast replay, season_demo removed

## Added
- `forecast.py --run-date YYYY-MM-DD`: replays a past morning with Open-Meteo forecasts as issued
  (Previous Runs API; each hour from the run N × 24 h earlier, N = 1–7) and station readings before the
  run date. `fetch_previous_runs()`, `last_station_depth(before=)`. Past hours fall back to older runs
  when offset 0 isn't archived; missing weather codes are filled from snowfall per hour.

## Removed
- `season_demo.py` and `data/processed/reports/season_demo/`. It used ~1-day-ahead weather
  (historical forecast), so 2–7 day errors were optimistic; `--run-date` replaces it.

## Results — 18 Nov 2026, Forecast Office
- 19 Nov storm called a day ahead (SHOVEL); 14.9 cm forecast vs 9.4 cm measured. Depth error +6.5 to +7.7 cm
  for the rest of the week, within ~1.0–1.4σ.
- Historical-forecast weather (+3.9 °C) gives 0 snow for the same day; the issued forecast (+2.6 °C) gives
  14.9 cm. Snow vs rain near 0 °C is the model's main weakness.

## Docs
- README (run order, evaluation, decisions, roadmap), build guide (Checkpoint 16, dropped table),
  code docs (section 9 rows, section 10 removed), FAQ glossary.