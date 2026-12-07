"""
Module 11 — 7-day snow forecast for one location (terminal program).

  1. Pick a saved location (stations, config/locations.json, config/locations_private.json) or type lat/lon
  2. Fetch the Open-Meteo forecast (hourly), from the last station reading to 7 days ahead
  3. Correction model -> daily snowfall (same features, settings and val scale as correction_model.py)
  4. Kalman depth model -> daily depth, starting from the last station depth reading
  5. Split each forecast day into hours (Open-Meteo's hourly snowfall and temperature shape)
  6. Print the 7-day table, then hourly tables on request

Nothing is written to disk, so private locations stay private.
Depth is a station-based estimate: the model is anchored to the Forecast Office station, with
Open-Meteo weather at the chosen location.

  python forecast.py
  python forecast.py --location uaa_library
  python forecast.py --file data/raw/openmeteo/live_forecast/live_forecast_airport_hourly.csv --today 2026-11-28
  python forecast.py --run-date 2026-11-18      # replay: the forecast as it looked that morning
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent / "ingest_openmeteo"))
import openmeteo_common as om
import correction_model as cm
from build_features import FEATURES, add_features, load_features
from evaluate import ALERT_MM
from kalman_daily import SNOW_DAY_MM, predict as kf_predict
from merge_daily import LOCAL_TZ, hours_true

URL = "https://api.open-meteo.com/v1/forecast"
# --- CHANGE START: replay of a past forecast (Previous Runs API) ---
PREV_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
PREV_VARS = ["temperature_2m", "precipitation", "rain", "snowfall", "weather_code"]
MAX_LEAD_DAYS = 7                        # offsets _previous_day1 .. _previous_day7
PREV_FIRST_DATE = pd.Timestamp("2024-01-01")   # most models archived from here
# --- CHANGE END ---
FORECAST_DAYS = 7
MAX_PAST_DAYS = 92                       # Open-Meteo Forecast API limit
STATIONS_FILE = Path("data/processed/daily_stations.csv")
PARAMS_FILE = Path("data/processed/kf_params.json")
SETTINGS_FILE = Path("data/processed/reports/correction/settings.csv")
TRAIN_KEY = "forecast_office"            # the model's ground-truth point
FAR_KM = 50                              # warn beyond this distance from it


# --- 1. Location ---
def saved_locations() -> list[tuple[str, dict, bool]]:
    """(key, location, private) for every saved location; private ones last."""
    shareable = {**om.default_areas(), **om.read_json(om.LOCATIONS_FILE)}
    private = {k: v for k, v in om.read_json(om.PRIVATE_FILE).items() if k not in shareable}
    return [(k, v, False) for k, v in shareable.items()] + [(k, v, True) for k, v in private.items()]


def distance_km(a: dict, b: dict) -> float:
    """Great-circle distance between two {lat, lon} points."""
    la1, lo1, la2, lo2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def ask_float(prompt: str, low: float, high: float) -> float:
    while True:
        try:
            v = float(input(prompt))
            if low <= v <= high:
                return v
        except ValueError:
            pass
        print(f"  Enter a number from {low} to {high}.")


def choose_location(key: str | None) -> dict:
    saved = saved_locations()
    if key:
        for k, loc, _ in saved:
            if k == key:
                return {**loc, "key": k}
        raise SystemExit(f"Unknown location '{key}'. Saved: {', '.join(k for k, _, _ in saved)}")

    print("Locations:")
    for i, (k, loc, private) in enumerate(saved, 1):
        print(f"  {i}. {loc['name']}{'  (private)' if private else ''}")
    print(f"  {len(saved) + 1}. Enter latitude / longitude")
    while True:
        pick = input("Choose a number: ").strip()
        if pick.isdigit() and 1 <= int(pick) <= len(saved) + 1:
            break
    if int(pick) <= len(saved):
        k, loc, _ = saved[int(pick) - 1]
        return {**loc, "key": k}
    lat = ask_float("  Latitude: ", -90, 90)
    lon = ask_float("  Longitude: ", -180, 180)
    return {"name": f"{lat:.4f}, {lon:.4f}", "lat": lat, "lon": lon, "key": "custom"}


# --- 2. Weather ---
# replay of a past forecast (Previous Runs API)
def fetch_previous_runs(loc: dict, run_date: pd.Timestamp, past_days: int) -> tuple[pd.DataFrame, dict]:
    """Hourly weather as it was forecast before run_date (00:00 local).

    The Previous Runs API keeps each hour as forecast N x 24 h earlier (`<var>_previous_dayN`, N = 0-7).
    An hour h hours after the run gets N = ceil(h / 24), so every value comes from a run issued before
    run_date. Hours before run_date get N = 0 (the best estimate), like the live API's past days.
    If an offset is missing for an hour, the next smaller one is used and counted.
    Returns a raw table in the API's layout (for om.clean) and its units.
    """
    start = (run_date - pd.Timedelta(days=past_days)).date()
    end = (run_date + pd.Timedelta(days=FORECAST_DAYS + 1)).date()
    for wanted in (PREV_VARS, [v for v in PREV_VARS if v != "weather_code"]):   # retry without weather_code
        names = [f"{v}_previous_day{n}" for v in wanted for n in range(MAX_LEAD_DAYS + 1)]
        params = {"latitude": loc["lat"], "longitude": loc["lon"], "hourly": ",".join(names),
                  "start_date": str(start), "end_date": str(end), "timezone": "GMT"}
        try:
            r = requests.get(PREV_URL, params=params, timeout=120)
        except requests.RequestException as e:
            raise RuntimeError(f"{loc['name']}: {e}") from e
        if r.status_code == 200 or "weather_code" not in r.text:
            break
    if r.status_code != 200:
        raise RuntimeError(f"{loc['name']}: HTTP {r.status_code} - {r.text[:200]}")
    data = r.json()
    hourly, units = pd.DataFrame(data["hourly"]), data.get("hourly_units", {})

    issue = run_date.tz_localize(LOCAL_TZ).tz_convert("UTC")
    lead_h = (pd.to_datetime(hourly["time"], utc=True) - issue).dt.total_seconds() / 3600
    want = np.ceil(lead_h / 24).clip(0, MAX_LEAD_DAYS).astype(int).to_numpy()

    raw, fresher = pd.DataFrame({"time": hourly["time"]}), 0
    for v in PREV_VARS:
        vals = hourly.reindex(columns=[f"{v}_previous_day{n}" for n in range(MAX_LEAD_DAYS + 1)]).to_numpy(float)
        out, used = np.full(len(hourly), np.nan), np.full(len(hourly), -1)
        for n in range(MAX_LEAD_DAYS, -1, -1):           # oldest allowed offset first, then fresher ones
            take = np.isnan(out) & (want >= n) & ~np.isnan(vals[:, n])
            out[take], used[take] = vals[take, n], n
            
        for n in range(1, MAX_LEAD_DAYS + 1):            # past hours without offset 0: older runs are fine
            take = np.isnan(out) & (want == 0) & ~np.isnan(vals[:, n])
            out[take], used[take] = vals[take, n], n

        if v == "snowfall":
            fresher = int(((used >= 0) & (used < want)).sum())
        raw[v] = out
    gap = raw["weather_code"].isna() & raw["snowfall"].notna()   # no archived weather code: snowing = snowfall > 0
    raw.loc[gap, "weather_code"] = np.where(raw.loc[gap, "snowfall"] > 0, 71, 0)
    for v in om.HOURLY_VARS:                             # columns om.clean expects but the replay doesn't need
        if v not in raw:
            raw[v] = np.nan
    if fresher:
        print(f"Note: {fresher} hour(s) used a newer run than allowed (older offset missing in the archive).")
    return raw, {"snowfall": units.get("snowfall_previous_day1", "cm")}


def fetch_hourly(loc: dict, past_days: int, file: Path | None, run_date: pd.Timestamp | None = None) -> pd.DataFrame:
    """Hourly Open-Meteo forecast with snowfall in mm, indexed by local hour-start time."""
    if file:   # a saved ingest_om_forecast.py file (offline demo / testing)
        h = pd.read_csv(file, parse_dates=["time"])
        snow_to_mm = om.TO_MM["cm"]                  # the API's default snowfall unit, kept by om.clean()
    # replay
    elif run_date is not None:
        raw, units = fetch_previous_runs(loc, run_date, past_days)
        h = om.clean(raw, units)
        snow_to_mm = om.TO_MM[units["snowfall"]]
    else:
        params = {"latitude": loc["lat"], "longitude": loc["lon"],
                  "forecast_days": FORECAST_DAYS + 2, "past_days": past_days}
        raw, units, _ = om.request_hourly(URL, params, loc["name"])
        h = om.clean(raw, units)
        snow_to_mm = om.TO_MM[units["snowfall"]]
    h = h.rename(columns={"temperature_2m": "temp_c", "precipitation": "prcp_mm", "rain": "rain_mm"})
    h["snowfall_mm"] = h["snowfall"] * snow_to_mm
    h["temp_start_c"] = h["temp_c"].shift(1)        # reading at the hour's start = previous hour's end
    local = pd.to_datetime(h["time"], utc=True).dt.tz_convert(LOCAL_TZ).dt.tz_localize(None)
    h["hour_end"] = local                            # Open-Meteo labels hours by their end
    h.index = local - pd.Timedelta(hours=1)          # same day assignment as merge_daily.load_hourly
    return h


def daily_weather(h: pd.DataFrame) -> pd.DataFrame:
    """Same daily columns as merge_daily.openmeteo_block, already named om_* like build_features."""
    d = h.resample("D")
    return pd.DataFrame({
        "om_snowfall_mm": d["snowfall_mm"].sum(min_count=1),
        "om_prcp_mm": d["prcp_mm"].sum(min_count=1),
        "om_rain_mm": d["rain_mm"].sum(min_count=1),
        "om_temp_mean_c": d["temp_c"].mean(),
        "om_temp_min_c": d["temp_c"].min(),
        "om_temp_max_c": d["temp_c"].max(),
        "om_snow_hours": hours_true(h["snowing"]),
    })


# --- 3. Snowfall ---
def fit_correction():
    """Refit the gbm correction model on train with its saved settings (about a second)."""
    s = pd.read_csv(SETTINGS_FILE, index_col=0).loc["gbm"]
    build, _ = cm.FAMILIES["gbm"]
    parts = build(learning_rate=float(s["learning_rate"]), max_depth=int(s["max_depth"]),
                  min_samples_leaf=int(s["min_samples_leaf"]))
    df = load_features()
    parts = cm.fit(parts, df[df["split"] == "train"])
    scale = float(s["scale"]) if "scale" in s and pd.notna(s["scale"]) else 1.0
    return parts, scale


def predict_snowfall(daily: pd.DataFrame, parts, scale: float) -> pd.DataFrame:
    feats = add_features(daily.assign(obs_snow_mm=np.nan))      # same feature code as training
    p = cm.predict(parts, feats[FEATURES])
    p["pred_mm"] = p["pred_mm"] * scale
    return daily.join(p)


# --- 4. Depth ---
def last_station_depth(before: pd.Timestamp | None = None) -> tuple[pd.Timestamp, float]:
    s = pd.read_csv(STATIONS_FILE, parse_dates=["date"], index_col="date")["obs_snwd_mm"].dropna()
    # replay uses only readings that existed that morning 
    if before is not None:
        s = s[s.index < before]

    if s.empty:
        raise SystemExit(f"No station depth in {STATIONS_FILE}. Run the ingest scripts and merge_daily.py.")
    return s.index[-1], float(s.iloc[-1])


def roll_depth(days: pd.DataFrame, start_depth: float, p: dict) -> pd.DataFrame:
    """Daily depth model from the station reading forward, no updates (no observations ahead)."""
    x, P = start_depth, p["R_mm2"]
    rows = []
    for date, r in days.iterrows():
        snow = 0.0 if pd.isna(r["pred_mm"]) else r["pred_mm"]
        tmax = 0.0 if pd.isna(r["om_temp_max_c"]) else r["om_temp_max_c"]
        q = p["Q_model_snow_event_mm2"] if snow >= SNOW_DAY_MM else p["Q_station_mm2"]
        start = x
        x, P = kf_predict(x, P, snow, tmax, q, p)
        rows.append((date, start, x, P))
    return pd.DataFrame(rows, columns=["date", "depth_start_mm", "depth_end_mm", "P_mm2"]).set_index("date")


# --- 5. Hours ---
def shares(w: pd.Series) -> pd.Series:
    """Weights that sum to 1 (empty if all zero)."""
    w = w.fillna(0).clip(lower=0)
    return w / w.sum() if w.sum() > 0 else w * 0


def split_hours(hours: pd.DataFrame, day: pd.Series, p: dict) -> pd.DataFrame:
    """Spread one day's snowfall, melt and settling over its hours; ends at the daily model's depth."""
    start = day["depth_start_mm"]
    pack = start > 0
    n = len(hours)
    snow_total = p["A_snow_to_depth"] * (0.0 if pd.isna(day["pred_mm"]) else day["pred_mm"])
    snow_w = shares(hours["snowfall_mm"])                       # when Open-Meteo has the snow falling
    if snow_w.sum() == 0:
        snow_w = shares(hours["prcp_mm"])
    if snow_w.sum() == 0:
        snow_w = pd.Series(1 / n, index=hours.index)
    melt_total = p["MELT_mm_per_degC"] * max(day["om_temp_max_c"], 0) if pack else 0.0
    melt_w = shares(hours["temp_c"])                            # warmest hours melt most
    settle_h = (p["SETTLE_C_mm_per_day"] + p["SETTLE_K_per_day"] * start) / n if pack else 0.0

    depth, out = start, []
    for t, r in hours.iterrows():
        new_snow = snow_w[t] * snow_total
        depth = max(depth + new_snow - melt_w[t] * melt_total - settle_h, 0.0)
        out.append((t.strftime("%H:%M"), r["temp_start_c"], new_snow / 10, depth / 10))   # t = hour start
    return pd.DataFrame(out, columns=["hour", "temp_c", "new_snow_cm", "depth_cm"])

# --- 6. Output ---
def daily_table(days: pd.DataFrame) -> pd.DataFrame:
    t = pd.DataFrame(index=days.index)
    t["day"] = days.index.strftime("%a %d %b")
    t["om_snow_cm"] = days["om_snowfall_mm"] / 10
    t["p_snow"] = days["p_snow"]
    t["snow_cm"] = days["pred_mm"] / 10
    t["tmax_c"] = days["om_temp_max_c"]
    t["depth_cm"] = [f"{a / 10:5.1f} -> {b / 10:5.1f}" for a, b in zip(days["depth_start_mm"], days["depth_end_mm"])]
    t["+/-_cm"] = np.sqrt(days["P_mm2"]) / 10
    t["alert"] = np.where(days["pred_mm"] * days["A"] >= ALERT_MM, "SHOVEL", "")
    return t.round(1).reset_index(drop=True).set_index(pd.RangeIndex(1, len(t) + 1))


def show_forecast(loc: dict, args, depth_cm: float | None, today: pd.Timestamp, parts, scale: float, p: dict) -> str:
    """Forecast one location, then the hourly prompt. Returns 'b' (back to the menu) or 'q' (quit)."""
    ref = dict(om.default_areas()[TRAIN_KEY])
    km = distance_km(loc, ref)
    if km > FAR_KM:
        print(f"Note: {loc['name']} is {km:.0f} km from the {ref['name']} station the model was trained on.")

    # replay
    run_date = today if args.run_date else None
    anchor_date, anchor_mm = last_station_depth(before=run_date)

    if depth_cm is not None:
        anchor_date, anchor_mm = today - pd.Timedelta(days=1), depth_cm * 10
    gap = (today - anchor_date).days
    if gap > MAX_PAST_DAYS:
        print(f"Warning: last station depth is {gap} days old; starting from {MAX_PAST_DAYS} days back instead.")
        anchor_date = today - pd.Timedelta(days=MAX_PAST_DAYS)
    past_days = min(max(gap + 1, 1), MAX_PAST_DAYS)

    print(f"\nFetching forecast for {loc['name']} ...")
    try:
        h = fetch_hourly(loc, past_days, args.file, run_date)
    except RuntimeError as e:
        print(f"Couldn't get the forecast: {e}\nCheck the connection, or run offline with --file.")
        return "b"
    days = predict_snowfall(daily_weather(h), parts, scale)

    if days.index.max() < today + pd.Timedelta(days=FORECAST_DAYS - 1):
        raise SystemExit("The forecast doesn't cover the next 7 days. With --file, set --today inside the file's dates.")
    span = pd.date_range(anchor_date + pd.Timedelta(days=1), today + pd.Timedelta(days=FORECAST_DAYS - 1))
    run = days.reindex(span)
    no_weather = int(run["om_temp_max_c"].isna().sum())
    if no_weather:
        print(f"Note: {no_weather} day(s) between the station reading and today have no weather; "
              f"counted as no snow and no melt.")
    depth = roll_depth(run, anchor_mm, p)
    days = days.join(depth, how="inner").assign(A=p["A_snow_to_depth"])
    week = days.loc[today:]

    print(f"\n{loc['name']} — 7-day snow forecast from {today:%a %d %b %Y}")
    # replay label
    if run_date is not None:
        print(f"Replay: Open-Meteo forecasts as issued before {today:%d %b %Y} 00:00 (Previous Runs API), "
              f"station readings up to {anchor_date:%d %b}.")
        
    where = "measured today" if depth_cm is not None else f"Forecast Office, {anchor_date:%d %b}"
    print(f"Start: {anchor_mm / 10:.1f} cm ({where}), rolled forward {len(run) - len(week)} day(s) "
          f"-> {week['depth_start_mm'].iloc[0] / 10:.1f} cm at the start of today.")
    print("Columns: Open-Meteo snowfall | chance of snow | corrected snowfall | max temp | "
          "depth start -> end of day | 1-sigma range | SHOVEL = about 5 cm or more of new snow\n")
    print(daily_table(week).to_string())

    n = len(week)
    while True:
        pick = input(f"\nHourly table: day 1-{n}, 'a' all, 'b' back to locations, 'q' quit: ").strip().lower()
        if pick in ("b", "q"):
            return pick
        if pick == "a":
            picks = range(1, n + 1)
        elif pick.isdigit() and 1 <= int(pick) <= n:
            picks = [int(pick)]
        else:
            print(f"  Enter a day number 1-{n}, 'a', 'b' or 'q'.")
            continue
        for i in picks:
            date = week.index[i - 1]
            hours = h.loc[date: date + pd.Timedelta(hours=23)]
            print(f"\n{date:%a %d %b}")
            print(split_hours(hours, week.loc[date], p).round(1).to_string(index=False))


def main() -> None:
    ap = argparse.ArgumentParser(description="7-day snow depth forecast for one location")
    ap.add_argument("--location", help="saved location key (skips the menu the first time)")
    ap.add_argument("--file", type=Path, help="use a saved live_forecast CSV instead of the API (its weather is used whatever location is picked)")
    ap.add_argument("--today", help="pretend today is this date (YYYY-MM-DD), for demos with --file")
    ap.add_argument("--depth", type=float, help="depth measured today (cm) at --location; starts from it instead of the station")
    # --- CHANGE START: replay ---
    ap.add_argument("--run-date", help="replay the forecast as it looked on this morning (YYYY-MM-DD)")
    args = ap.parse_args()

    now = pd.Timestamp.now(tz=LOCAL_TZ).tz_localize(None).normalize()
    if args.run_date:
        if args.file or args.today:
            raise SystemExit("--run-date can't be combined with --file or --today.")
        today = pd.Timestamp(args.run_date)
        if not PREV_FIRST_DATE <= today < now:
            raise SystemExit(f"--run-date must be from {PREV_FIRST_DATE:%Y-%m-%d} to yesterday.")
    else:
        today = pd.Timestamp(args.today) if args.today else now
    # --- CHANGE END ---
    parts, scale = fit_correction()                     # once per session, not per location
    p = json.loads(PARAMS_FILE.read_text())

    key, depth_cm = args.location, args.depth           # used for the first location only
    while True:
        loc = choose_location(key)
        if show_forecast(loc, args, depth_cm, today, parts, scale, p) == "q":
            break
        key, depth_cm = None, None                      # 'b': next pick comes from the menu
        print()

if __name__ == "__main__":
    main()