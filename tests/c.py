import pandas as pd

D = "./data/raw/ghcnd/"
fo = pd.read_csv(D + "USC00500275_anchorage_forecast_office.csv", parse_dates=["date"]).set_index("date")
ap = pd.read_csv(D + "USW00026451_ted_stevens_airport.csv", parse_dates=["date"]).set_index("date")
cc = pd.read_csv(D + "US1AKAB0052_anchorage_4_7_ssw.csv", parse_dates=["date"]).set_index("date")

def compare(other, name, col):
    both = pd.concat([fo[col].rename("fo"), other[col].rename("other")], axis=1).dropna()
    both = both.loc["2023-01-01":]
    both = both[(both.fo > 0) | (both.other > 0)]
    diff = both.other - both.fo
    print(f"{name:10s} {col}: n={len(both)}  identical={(diff == 0).mean()*100:.1f}%  "
          f"corr={both.fo.corr(both.other):.3f}  mean diff={diff.mean():+.1f} mm  "
          f"mean abs diff={diff.abs().mean():.1f} mm")

for col in ("snwd_mm", "snow_mm"):
    compare(ap, "airport", col)
    compare(cc, "cocorahs", col)


for shift in (-1, 0, 1):
    s = cc["snow_mm"].shift(shift)
    print(f"shift {shift:+d} day: corr={fo['snow_mm'].loc['2023-01-01':].corr(s):.3f}")

fo3 = fo["snow_mm"].loc["2023-01-01":].rolling(3, min_periods=3).sum()
cc3 = cc["snow_mm"].rolling(3, min_periods=3).sum()
print(f"3-day totals: corr={fo3.corr(cc3):.3f}")
