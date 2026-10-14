import numpy as np, requests, pandas as pd

BASE = "https://www.ncei.noaa.gov/pub/data/ghcn/daily/"

stations = pd.read_fwf(BASE + "ghcnd-stations.txt",
    colspecs=[(0,11),(12,20),(21,30),(31,37),(38,40),(41,71)],
    names=["id","lat","lon","elev_m","state","name"])

inv = pd.read_fwf(BASE + "ghcnd-inventory.txt",
    colspecs=[(0,11),(12,20),(21,30),(31,35),(36,40),(41,45)],
    names=["id","lat","lon","element","first","last"])

def km(lat1, lon1, lat2, lon2):               # haversine
    p = np.pi/180
    a = (np.sin((lat2-lat1)*p/2)**2 +
         np.cos(lat1*p)*np.cos(lat2*p)*np.sin((lon2-lon1)*p/2)**2)
    return 12742*np.arcsin(np.sqrt(a))

UAA = (61.19, -149.82)                        # approximate
stations["km"] = km(*UAA, stations.lat, stations.lon)
near = stations[(stations.state=="AK") & (stations.km < 12)]

snwd = inv[(inv.element=="SNWD") & (inv["last"] >= 2025)][["id","first","last"]]
cands = near.merge(snwd, on="id").sort_values("km")
print(cands[["id","name","km","elev_m","first","last"]])


ids = ["US1AKAB0052", "USC00501220", "USC00500275", "USW00026401"]

# 1) Which elements does each station report, and through what year?
keep = ["PRCP", "SNOW", "SNWD", "TMAX", "TMIN"]
print(inv[inv.id.isin(ids) & inv.element.isin(keep)]
      .pivot(index="id", columns="element", values="last"))

# 2) Fraction of winter days (Oct-Apr) with a quality-passed SNWD value
cols = ["id","date","element","value","m","q","s","obs_time"]

def winter_coverage(sid, since=2015):
    raw = pd.read_csv(f"{BASE}by_station/{sid}.csv.gz", names=cols,
                      dtype={"m": str, "q": str, "s": str})
    raw = raw[raw.q.isna() & (raw.value != -9999) & (raw.element == "SNWD")]
    d = pd.to_datetime(raw.date, format="%Y%m%d")
    d = d[(d.dt.month >= 10) | (d.dt.month <= 4)]
    season = np.where(d.dt.month >= 10, d.dt.year, d.dt.year - 1)
    counts = pd.Series(1, index=season).groupby(level=0).sum()
    return (counts / 212).round(2).loc[since:]

for sid in ids:
    print(sid)
    print(winter_coverage(sid).to_string(), "\n")


def load(sid, since="2015-10-01"):
    raw = pd.read_csv(f"{BASE}by_station/{sid}.csv.gz", names=cols,
                      dtype={"m": str, "q": str, "s": str})
    raw = raw[raw.q.isna() & (raw.value != -9999)]
    raw["date"] = pd.to_datetime(raw.date, format="%Y%m%d")
    df = raw.pivot(index="date", columns="element", values="value").loc[since:]
    out = pd.DataFrame(index=df.index)
    out["precip_mm"]   = df["PRCP"] / 10     # tenths of mm -> mm
    out["snowfall_cm"] = df["SNOW"] / 10     # mm -> cm
    out["depth_cm"]    = df["SNWD"] / 10     # mm -> cm
    if "TMAX" in df:
        out["tmax_c"] = df["TMAX"] / 10      # tenths of C -> C
        out["tmin_c"] = df["TMIN"] / 10
    return out

fo  = load("USC00500275")                    # Forecast Office
ak  = load("US1AKAB0052")                    # AK-AB-52

j = fo[["depth_cm"]].join(ak[["depth_cm"]], lsuffix="_fo", rsuffix="_ak52").dropna()
w = j[(j.index.month >= 10) | (j.index.month <= 4)]
print(w.corr())
print((w.depth_cm_fo - w.depth_cm_ak52).describe())
print(fo.depth_cm.describe())                # look for implausible values



w = w.assign(diff=w.depth_cm_fo - w.depth_cm_ak52)
print(w[w["diff"].abs() > 15].to_string())        # days they disagree by >15 cm

q1, q3 = w["diff"].quantile([.25, .75])
print("robust spread:", (q3 - q1) / 1.35)


print("-8-8-8-8-8-8-8-8-")


row = stations[stations.id == "USC00500275"].iloc[0]
lat, lon = row.lat, row.lon
daily = "temperature_2m_max,temperature_2m_min,precipitation_sum,snowfall_sum"

r = requests.get("https://archive-api.open-meteo.com/v1/archive", params=dict(
    latitude=lat, longitude=lon, start_date="2015-10-01", end_date="2026-10-08",
    daily=daily, timezone="America/Anchorage"), timeout=60)
r.raise_for_status()
om = pd.DataFrame(r.json()["daily"])
om["time"] = pd.to_datetime(om["time"]); om = om.set_index("time")

fo = load("USC00500275")                       # tmax_c, tmin_c, precip_mm, snowfall_cm
c = fo.join(om, how="inner")

for a, b in [("tmax_c","temperature_2m_max"), ("tmin_c","temperature_2m_min"),
             ("precip_mm","precipitation_sum"), ("snowfall_cm","snowfall_sum")]:
    d = (c[b] - c[a]).dropna()
    print(f"{a:12s} corr={c[[a,b]].corr().iloc[0,1]:.3f}  mean bias={d.mean():+.2f}  "
          f"IQR/1.35={(d.quantile(.75)-d.quantile(.25))/1.35:.2f}")

# What a live forecast call returns (one call, 7 days):
f = requests.get("https://api.open-meteo.com/v1/forecast", params=dict(
    latitude=lat, longitude=lon, daily=daily, timezone="America/Anchorage",
    forecast_days=7), timeout=30).json()["daily"]
print(pd.DataFrame(f))


print("-8-8-8-8-8-8-8-")

# does a one-day shift help? (om is a complete daily series, so shift it)
for lag in (-1, 0, 1):
    s = om["snowfall_sum"].shift(lag).rename("om")
    print(lag, fo["snowfall_cm"].to_frame().join(s, how="inner").corr().iloc[0, 1])

# 3-day totals smooth out storms split across days
both = fo.asfreq("D")[["snowfall_cm"]].join(om[["snowfall_sum"]])
print(both.rolling(3, min_periods=3).sum().corr().iloc[0, 1])


print("-8-8-8-8-8-8-8-")

URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
base, leads = ["temperature_2m", "precipitation", "snowfall"], [0, 1, 2, 3]
name = lambda v, d: v if d == 0 else f"{v}_previous_day{d}"
hourly = ",".join(name(v, d) for v in base for d in leads)

def pull(start, end):
    r = requests.get(URL, params=dict(latitude=lat, longitude=lon, start_date=start,
        end_date=end, hourly=hourly, timezone="America/Anchorage"), timeout=120)
    if not r.ok:
        raise RuntimeError(r.json().get("reason", r.text))
    h = pd.DataFrame(r.json()["hourly"])
    h["time"] = pd.to_datetime(h["time"])
    return h.set_index("time")

chunks = [("2024-01-01","2024-06-30"), ("2024-07-01","2024-12-31"),
          ("2025-01-01","2025-06-30"), ("2025-07-01","2025-12-31"),
          ("2026-01-01","2026-10-10")]
h = pd.concat([pull(*c) for c in chunks])          # 5 calls, far below the daily limit

def daily(h, d):
    t, p, s = (name(v, d) for v in base)
    g = h.groupby(h.index.date)
    out = pd.DataFrame({"tmax": g[t].max(), "tmin": g[t].min(),
                        "precip": g[p].sum(min_count=24),
                        "snowfall": g[s].sum(min_count=24)})
    out.index = pd.to_datetime(out.index)
    return out

pairs = [("tmax_c","tmax"), ("tmin_c","tmin"), ("precip_mm","precip"), ("snowfall_cm","snowfall")]
rows = []
def stats(c, label):
    for obs, fc in pairs:
        x = c[[obs, fc]].dropna()
        e = x[fc] - x[obs]
        rows.append(dict(lead=label, var=obs, n=len(x), corr=x.corr().iloc[0, 1],
                         bias=e.mean(), mae=e.abs().mean()))

for d in leads:
    stats(fo.join(daily(h, d), how="inner"), f"day{d}")

# reanalysis over the same dates, for an apples-to-apples baseline
re = om.rename(columns={"temperature_2m_max": "tmax", "temperature_2m_min": "tmin",
                        "precipitation_sum": "precip", "snowfall_sum": "snowfall"})
stats(fo.join(re, how="inner").loc["2024-01-01":], "reanalysis")

print(pd.DataFrame(rows).round(2).to_string(index=False))



print("-8-8-8-8-8-")

ids = ["USC00500275", "USW00026451"]
print(inv[inv.id == "USW00026451"][["element", "first", "last"]])       # which elements, which years

# exact separation
a, b = (stations[stations.id == i].iloc[0] for i in ids)
print("km apart:", km(a.lat, a.lon, b.lat, b.lon))

fo = load("USC00500275", since="2015-10-01")
tw = load("USW00026451", since="2015-10-01")
j = fo.join(tw, how="inner", lsuffix="_fo", rsuffix="_tw")

# 1) is depth the same measurement?
w = j[(j.index.month >= 10) | (j.index.month <= 4)][["depth_cm_fo", "depth_cm_tw"]].dropna()
print("days compared:", len(w), " identical depth:", round((w.depth_cm_fo == w.depth_cm_tw).mean(), 3))
print((w.depth_cm_tw - w.depth_cm_fo).describe())

# 2) weather elements
for v in ["tmax_c", "tmin_c", "precip_mm", "snowfall_cm"]:
    if f"{v}_fo" in j and f"{v}_tw" in j:
        x = j[[f"{v}_fo", f"{v}_tw"]].dropna()
        d = x[f"{v}_tw"] - x[f"{v}_fo"]
        print(f"{v:12s} n={len(x)} corr={x.corr().iloc[0,1]:.3f} bias={d.mean():+.2f} "
              f"IQR/1.35={(d.quantile(.75)-d.quantile(.25))/1.35:.2f}")

# 3) observation times recorded for depth
raw = pd.read_csv(f"{BASE}by_station/USW00026451.csv.gz", names=cols, dtype={"m": str, "q": str, "s": str})
print(raw[raw.element == "SNWD"].obs_time.value_counts().head())