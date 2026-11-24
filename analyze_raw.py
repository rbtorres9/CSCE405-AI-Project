"""
Setup (loaders)
Defines where the raw files are and how to read them, so every step reads the data the same way. 
The daily loader finds each station's file by its station ID (Forecast Office, airport, CoCoRaHS) and indexes rows by date. 
The hourly loader renames the airport's GHCNh column names to the short names (temp_c, prcp_mm, and so on), converts each UTC timestamp to Anchorage local time, and moves it back one hour. 
The move is needed because each hourly row is labelled with the hour it ends. Without it, the hour ending at midnight would count toward the wrong day. 

Step 1: Inventory
Lists every CSV under the three raw folders, including the Open-Meteo subfolders, along with each file's column names. 
To stay fast, it reads only the header row. 
This is the quick "is everything there, and are the columns what I expect?" check. 
It's how the missing Open-Meteo data and the mismatched column names were first spotted.

Step 2: Completeness
For each station, it builds the complete calendar from the first date to the last and compares it with the rows in the file. 
That shows whether any days are missing and whether any date appears twice. 
It then reports what share of days have a value in each column. 
Last, it counts missing snow-depth days in each winter month, because a gap in January matters far more than one in July. 
Result: no missing or duplicate rows. 
Forecast Office depth is missing for part of 2011–12. 
CoCoRaHS starts in late 2015 and has been about 85–90% complete since 2020.

Step 2b: Per-winter breakdown
Groups October–April days into winters, where January 2025 belongs to winter 2024. 
For each winter it reports four things: 
depth coverage per station; 
total snowfall per station; 
how often the Forecast Office and airport values are exactly identical; 
and how much shallower or deeper CoCoRaHS reads than the Forecast Office on days with snow on the ground. 
This step showed that the Forecast Office and airport are the same record through 2013, and that snowfall stays identical for all 27 winters.

Step 3: Physical ranges and jumps
Checks every value against loose plausibility limits for Anchorage, for example snow depth between 0 and 2 m. 
This catches unit mistakes and corrupt values, not ordinary extremes. 
It also flags days where depth rose more than 5 cm but no snowfall was reported. 
Those usually come from drifting, measurement error or a date mismatch, and the Kalman filter would treat them as unexplained noise. 
It also lists the three biggest snowfall days so you can check them by hand. 
Result: nothing out of range. The airport has 28 depth-rise-without-snow days, all from 2015 on. 
The biggest day was 559 mm on 17 March 2002.

Step 4: Cross-station agreement
For each pair of stations and each of depth, snowfall and precipitation, it keeps only the days where both stations have a value. 
On those days it computes three numbers. 
Correlation shows whether they move together. 
Mean difference shows a steady offset (bias). 
Percent identical shows copied records, since two independent gauges almost never match exactly. 
Result: 
Forecast Office and airport snowfall are 99.8% identical. 
CoCoRaHS snowfall correlates poorly with the others on the same day, which Step 5 explains.

Step 5: CoCoRaHS day alignment
CoCoRaHS observers read their gauges at 7 a.m., so each report mostly covers the previous day. 
This step moves the CoCoRaHS snowfall series by −1, 0 and +1 days and measures how well each version matches the Forecast Office. 
The shift that matches best is the correct alignment. 
Result: −1 day wins clearly (0.84, against 0.47 unshifted). 

Step 6: Hourly vs daily consistency (airport)
Rolls the airport's hourly records up into days: how many reports each day has, total precipitation, and how many hours were flagged as snowing. 
It then compares those with the airport's daily record. 
It counts days with fewer than 20 hourly reports, checks whether summed hourly precipitation matches the daily total, and checks whether the hourly snowing flag agrees with daily snowfall. 
Result: the precipitation totals match closely over 2000–2026. 
The snowing flag catches almost every snow day. 
It also fires on 776 days where daily snowfall is 0, which are most likely trace amounts recorded as zero.

Step 7: Snow-to-liquid ratio (CoCoRaHS)
CoCoRaHS reports both snowfall depth and its water content, so dividing one by the other gives the real snow-to-liquid ratio. 
The step keeps only days with at least 2.5 mm of water and 25 mm of snow, because the ratio blows up when you divide by almost nothing. 
It pairs each day with the Forecast Office's mean temperature from the previous day, matching the 7 a.m. timing, and then reports the median ratio overall and within temperature bands.
Result: the median is about 13:1. It rises toward 15:1 in deep cold and falls to about 10:1 above freezing. 
Only 2% of days are as low as the fixed 7:1 that Open-Meteo's snowfall assumes.

"""



# setup + loaders
"""Raw ingest data checks (read-only). Run from the project root: python analyze_raw.py"""
from pathlib import Path
import pandas as pd

RAW = Path("data/raw")
LOCAL_TZ = "America/Anchorage"
DAILY = {"fo": "USC00500275_*.csv", "ap": "USW00026451_*.csv", "cc": "US1AKAB0052_*.csv"}
HOURLY_RENAME = {"temperature": "temp_c", "dew_point_temperature": "dewpt_c",
                 "relative_humidity": "rh_pct", "precipitation": "prcp_mm", "snow_depth": "snwd_mm"}


def load_daily(key):
    f = sorted((RAW / "ghcnd").glob(DAILY[key]))[0]
    return pd.read_csv(f, parse_dates=["DATE"]).set_index("DATE").drop(columns="station")


def load_hourly(pattern):
    h = pd.read_csv(sorted((RAW / "ghcnh").glob(pattern))[0], low_memory=False).rename(columns=HOURLY_RENAME)
    ts = pd.to_datetime(h["ts_utc"], utc=True).dt.tz_convert(LOCAL_TZ).dt.tz_localize(None)
    h.index = ts - pd.Timedelta(hours=1)
    return h

# STEP 1: inventory
# which files and columns exist?
def inventory():
    print("\n== STEP 1: inventory ==")
    for folder in ("ghcnd", "ghcnh", "openmeteo"):
        files = sorted((RAW / folder).rglob("*.csv"))
        print(f"{folder}: {len(files)} file(s)" + ("" if files else "  <-- MISSING"))
        for f in files:
            head = pd.read_csv(f, nrows=0).columns.tolist()
            print(f"   {f.relative_to(RAW / folder)}: {head}")


# STEP 2: completeness
# date range, missing days, duplicates
def completeness(daily):
    print("\n== STEP 2: completeness ==")
    for key, d in daily.items():
        full = pd.date_range(d.index.min(), d.index.max(), freq="D")
        print(f"{key}: {d.index.min().date()} -> {d.index.max().date()} | "
              f"{len(full) - len(d)} missing rows | {d.index.duplicated().sum()} duplicates")
        print("   non-null %:", (d.notna().mean() * 100).round(1).to_dict())
        season = d[d.index.month.isin([10, 11, 12, 1, 2, 3, 4])]
        gaps = season["SNWD"].isna().groupby(season.index.to_period("M")).sum()
        print("   SNWD NaN days per winter month:", gaps[gaps > 0].to_dict())


# STEP 2b: per-winter breakdown
def winter_of(idx):
    return idx.year - (idx.month < 7)          # Jan 2025 -> winter 2024

def per_winter(daily):
    print("\n== STEP 2b: per winter (Oct-Apr) ==")
    fo, ap, cc = daily["fo"], daily["ap"], daily["cc"]
    t = {}
    for key, d in daily.items():
        s = d[d.index.month.isin([10, 11, 12, 1, 2, 3, 4])]
        g = s.groupby(winter_of(s.index))
        t[f"{key}_snwd%"] = g["SNWD"].apply(lambda x: x.notna().mean() * 100).round(0)
        t[f"{key}_snow_cm"] = (g["SNOW"].sum(min_count=1) / 10).round(0)
    for col in ("SNOW", "SNWD"):
        j = pd.concat([fo[col], ap[col]], axis=1, keys=["fo", "ap"]).dropna()
        t[f"fo=ap_{col.lower()}%"] = ((j["fo"] == j["ap"]).groupby(winter_of(j.index)).mean() * 100).round(0)
    j = pd.concat([fo["SNWD"], cc["SNWD"]], axis=1, keys=["fo", "cc"]).dropna()
    j = j[(j["fo"] > 0) | (j["cc"] > 0)]       # snow on the ground at either site
    t["cc-fo_snwd_mm"] = (j["cc"] - j["fo"]).groupby(winter_of(j.index)).mean().round(0)
    print(pd.DataFrame(t).to_string())


# STEP 3: physical ranges
LIMITS = {"SNWD": (0, 2000), "SNOW": (0, 600), "PRCP": (0, 100), "TMAX": (-45, 35), "TMIN": (-50, 25)}

def ranges(daily):
    print("\n== STEP 3: physical ranges and jumps ==")
    for key, d in daily.items():
        for col, (lo, hi) in LIMITS.items():
            if col in d and d[col].notna().any():
                bad = d[(d[col] < lo) | (d[col] > hi)]
                print(f"{key}.{col}: min {d[col].min()} max {d[col].max()} | out of range: {len(bad)}")
        jump = d["SNWD"].diff()
        rise_no_snow = d[(jump > 50) & (d["SNOW"].fillna(0) == 0)]
        print(f"   {key}: depth rose >5 cm with no snowfall reported on {len(rise_no_snow)} day(s)")
        print(f"   {key}: top snowfall days:", d["SNOW"].nlargest(3).to_dict())



# STEP 4: cross-station agreement
def agreement(daily):
    print("\n== STEP 4: station agreement ==")
    pairs = [("fo", "ap"), ("fo", "cc"), ("ap", "cc")]
    for a, b in pairs:
        for col in ("SNWD", "SNOW", "PRCP"):
            j = pd.concat([daily[a][col], daily[b][col]], axis=1, keys=[a, b]).dropna()
            if len(j) < 10:
                continue
            same = (j[a] == j[b]).mean() * 100
            print(f"{a} vs {b} {col}: n={len(j)} corr={j.corr().iloc[0, 1]:.3f} "
                  f"mean diff={(j[a] - j[b]).mean():.1f} mm identical={same:.1f}%")


# STEP 5: CoCoRaHS day alignment
def alignment(daily):
    print("\n== STEP 5: CoCoRaHS lag test (snowfall) ==")
    fo, cc = daily["fo"]["SNOW"], daily["cc"]["SNOW"]
    for lag in (-1, 0, 1):
        j = pd.concat([fo, cc.shift(lag, freq="D")], axis=1, keys=["fo", "cc"]).dropna()
        print(f"cc shifted {lag:+d} day: corr={j.corr().iloc[0, 1]:.3f} (n={len(j)})")


# STEP 6: hourly vs daily
# Hourly vs daily consistency (airport)
def hourly_vs_daily(daily):
    print("\n== STEP 6: airport hourly vs airport daily ==")
    h = load_hourly("USW00026451_*_hourly.csv")
    snowing = h["snowing"].astype("boolean").fillna(False).astype(bool)
    hd = pd.DataFrame({
        "hours": h["temp_c"].resample("D").count(),
        "prcp_sum": h["prcp_mm"].resample("D").sum(min_count=1),
        "snow_hours": snowing.resample("D").sum(),
    })
    j = hd.join(daily["ap"][["PRCP", "SNOW"]], how="inner")
    print("days with < 20 hourly reports:", int((j["hours"] < 20).sum()), "of", len(j))
    p = j.dropna(subset=["prcp_sum", "PRCP"])
    print(f"PRCP hourly-sum vs daily: corr={p['prcp_sum'].corr(p['PRCP']):.3f} "
          f"mean diff={(p['prcp_sum'] - p['PRCP']).mean():.2f} mm (n={len(p)})")
    snow_day = j["SNOW"] > 0
    hour_day = j["snow_hours"] > 0
    print("daily SNOW>0 days:", int(snow_day.sum()), "| of those with snowing hours:",
          int((snow_day & hour_day).sum()), "| snowing hours but SNOW=0:", int((~snow_day & hour_day).sum()))

# STEP 7: snow-to-liquid ratio (CoCoRaHS)
MIN_WESF_MM, MIN_SNOW_MM = 2.5, 25.0          # skip tiny amounts: ratios blow up when water is ~0
TEMP_BINS = [-40, -10, -5, -2, 0, 5]          # degC, daily mean

def snow_ratio(daily):
    print("\n== STEP 7: snow-to-liquid ratio (CoCoRaHS SNOW / WESF) ==")
    cc = daily["cc"][["SNOW", "WESF"]]
    d = cc[(cc["WESF"] >= MIN_WESF_MM) & (cc["SNOW"] >= MIN_SNOW_MM)].copy()
    d["ratio"] = d["SNOW"] / d["WESF"]
    temp = daily["fo"][["TMAX", "TMIN"]].shift(1, freq="D")   # 07:00 report -> previous day's weather
    d = d.join(temp)
    d["tmean"] = (d["TMAX"] + d["TMIN"]) / 2
    q = d["ratio"].quantile([0.25, 0.5, 0.75]).round(1).tolist()
    print(f"days used: {len(d)} | median {q[1]}:1 (middle half {q[0]}-{q[2]}:1)")
    print(f"share <= 10:1: {(d['ratio'] <= 10).mean() * 100:.0f}% | share <= 7:1 (Open-Meteo fixed): "
          f"{(d['ratio'] <= 7).mean() * 100:.0f}%")
    by_temp = d.groupby(pd.cut(d["tmean"], TEMP_BINS), observed=True)["ratio"].agg(["count", "median"])
    print(by_temp.round(1).to_string())


if __name__ == "__main__":
    inventory()
    daily = {k: load_daily(k) for k in DAILY}
    completeness(daily)
    per_winter(daily)
    ranges(daily)
    agreement(daily)
    alignment(daily)
    hourly_vs_daily(daily)
    snow_ratio(daily)

