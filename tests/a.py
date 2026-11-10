"""Check which Anchorage stations exist in GHCN-Hourly and how full their snow fields are."""
import io
import requests
import pandas as pd

BASE = "https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/access/by-year"
STATIONS = ["USW00026451", "USC00500275", "USW00026401", "USC00501220"]
YEAR = 2025

def load(station, year):
    url = f"{BASE}/{year}/psv/GHCNh_{station}_{year}.psv"
    r = requests.get(url, timeout=120)
    if r.status_code != 200:
        return None, r.status_code
    df = pd.read_csv(io.StringIO(r.text), sep="|", low_memory=False)
    df.columns = df.columns.str.lower()
    if "date" in df:
        df["ts"] = pd.to_datetime(df["date"])
    else:
        df["ts"] = pd.to_datetime(df[["year", "month", "day", "hour", "minute"]])
    return df, 200

for st in STATIONS:
    df, code = load(st, YEAR)
    if df is None:
        print(f"{st}: not available (HTTP {code})")
        continue
    print(f"\n{st}: {len(df)} rows, {df['ts'].min()} -> {df['ts'].max()}")
    for col in ["temperature", "precipitation", "snow_depth", "pres_wx_mw1", "pres_wx_au1"]:
        if col in df:
            print(f"  {col:15s} non-null: {df[col].notna().mean()*100:5.1f}%")
    if "snow_depth" in df:
        sd = df.dropna(subset=["snow_depth"])
        per_day = sd.groupby(sd["ts"].dt.date).size()
        print(f"  snow_depth readings/day (median): {per_day.median() if len(per_day) else 0}")
        print(f"  snow_depth reported at hours (UTC): {sorted(sd['ts'].dt.hour.unique())[:12]}")