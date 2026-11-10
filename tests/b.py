import pandas as pd

a = pd.read_csv("../data/raw/ghcn/USC00500275_anchorage_forecast_office.csv", parse_dates=["date"])
b = pd.read_csv("../data/raw/ghcn/USW00026451_ted_stevens_airport.csv", parse_dates=["date"])
m = a.merge(b, on="date", suffixes=("_fo", "_ap"))
both = m.dropna(subset=["snwd_mm_fo", "snwd_mm_ap"])

print("days compared:", len(both))
print("identical snow depth %:", round((both.snwd_mm_fo == both.snwd_mm_ap).mean() * 100, 1))
print("correlation:", round(both.snwd_mm_fo.corr(both.snwd_mm_ap), 3))
print("mean diff (FO - AP) mm:", round((both.snwd_mm_fo - both.snwd_mm_ap).mean(), 1))
print("max depth date FO:", m.loc[m.snwd_mm_fo.idxmax(), "date"].date(),
      "| AP:", m.loc[m.snwd_mm_ap.idxmax(), "date"].date())