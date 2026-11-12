import pandas as pd

fo = pd.read_csv("data/raw/ghcnd/USC00500275_anchorage_forecast_office.csv", parse_dates=["date"]).set_index("date")
ap = pd.read_csv("data/raw/ghcnd/USW00026451_ted_stevens_airport.csv", parse_dates=["date"]).set_index("date")
truth = fo["snwd_mm"].combine_first(ap["snwd_mm"]) / 10

for source in ("archive", "forecast"):
    h = pd.read_csv(f"data/raw/openmeteo/{source}_airport_hourly.csv")
    ts = pd.to_datetime(h["ts_utc"], utc=True).dt.tz_convert("America/Anchorage").dt.tz_localize(None)
    model = h.set_index(ts)["snwd_mm"].resample("D").mean() / 10
    both = pd.concat([truth.rename("station"), model.rename("model")], axis=1).dropna()
    both = both[both.index.month.isin([11, 12, 1, 2, 3, 4])]
    both["winter"] = both.index.year - (both.index.month < 7)
    both["err"] = both.model - both.station
    both["miss"] = (both.model < 5) & (both.station > 20)
    print(f"\n{source}")
    print(both.groupby("winter").agg(days=("err", "size"), bias_cm=("err", "mean"),
                                     mae_cm=("err", lambda e: e.abs().mean()),
                                     model_near_zero=("miss", "sum")).round(1))
    bad = both[both.miss]
    if len(bad):
        print("near-zero days span:", bad.index.min().date(), "->", bad.index.max().date())