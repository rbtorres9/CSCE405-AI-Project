"""
Cleaning for the GHCNh airport hourly snow depth (Module 1b output).

Adds snow_depth_clean (removed readings blank) and depth_flag, keeping the original snow_depth.
Rules, applied in order to hours that have a reading:
  early       before FIRST_RELIABLE_YEAR: 2000-2012 is off by a steady factor for whole winters
              (13-37% of the daily depth in 2000-02, ~65% in early 2010, ~1.5x in winter 2011-12)
  impossible  below 0 or above MAX_DEPTH_MM (e.g. the 9960 mm value on 2012-04-23)
  spike       one reading jumps away from both neighbours by more than SPIKE_MM and they agree
              with each other (a reading that reverses straight away); neighbours within MAX_GAP_H
  off_daily   the day's median is more than DISAGREE_MM from the GHCN-Daily airport depth for
              that day and the next (the next day covers storms that grew after the daily reading)
  bad_month   at least BAD_MONTH_SHARE of a month's checked days were off_daily: the rest of the
              month is dropped too, because a steady sensor offset rarely lasts only a few days
Hours without a reading stay blank: never carried forward.
"""
import pandas as pd

FIRST_RELIABLE_YEAR = 2013  # from 2013 on, 88% of days are within 30 mm of the daily record
MAX_DEPTH_MM = 2000
SPIKE_MM = 75            # 3 in; normal steps are 20-30 mm (inches rounded to whole cm)
MAX_GAP_H = 12
DISAGREE_MM = 150
BAD_MONTH_SHARE = 0.5
LOCAL_TZ = "America/Anchorage"


def clean_snow_depth(h: pd.DataFrame, daily_snwd: pd.Series, time_col: str = "ts_utc") -> pd.DataFrame:
    """h: GHCNh hourly table. daily_snwd: GHCN-Daily airport SNWD (mm) indexed by local date."""
    index = h.index                      # callers may index by local time, which repeats at the DST change
    h = h.reset_index(drop=True)
    local = pd.to_datetime(h[time_col], utc=True).dt.tz_convert(LOCAL_TZ).dt.tz_localize(None)
    local = local - pd.Timedelta(hours=1)   # the hour ending at local midnight belongs to the day before
    s = h["snow_depth"]
    has = s.notna()
    flag = pd.Series(pd.NA, index=h.index, dtype="string")
    flag[has] = "ok"

    # 1. unreliable early years, then physically impossible values
    flag[has & (local.dt.year < FIRST_RELIABLE_YEAR)] = "early"
    flag[(flag == "ok") & ((s < 0) | (s > MAX_DEPTH_MM))] = "impossible"

    # 2. isolated spikes (compare with the previous and next remaining reading)
    ok = flag == "ok"
    v, t = s[ok], local[ok]
    prev, nxt = v.shift(1), v.shift(-1)
    gap_prev = (t - t.shift(1)).dt.total_seconds() / 3600
    gap_next = (t.shift(-1) - t).dt.total_seconds() / 3600
    up = (v - prev > SPIKE_MM) & (v - nxt > SPIKE_MM)
    down = (prev - v > SPIKE_MM) & (nxt - v > SPIKE_MM)
    spike = (up | down) & ((nxt - prev).abs() <= SPIKE_MM) & (gap_prev <= MAX_GAP_H) & (gap_next <= MAX_GAP_H)
    flag[spike[spike].index] = "spike"

    # 3. day disagrees with the daily record (same day and next day)
    ok = flag == "ok"
    day = local.dt.normalize()
    day_med = s[ok].groupby(day[ok]).median()
    ref = pd.DataFrame({"med": day_med,
                        "same": daily_snwd.reindex(day_med.index),
                        "next": daily_snwd.reindex(day_med.index + pd.Timedelta(days=1)).to_numpy()})
    checked = ref["same"].notna() | ref["next"].notna()
    far_same = ((ref["med"] - ref["same"]).abs() > DISAGREE_MM) | ref["same"].isna()
    far_next = ((ref["med"] - ref["next"]).abs() > DISAGREE_MM) | ref["next"].isna()
    off_days = ref.index[checked & far_same & far_next]
    flag[ok & day.isin(off_days)] = "off_daily"

    # 4. months that mostly disagree: steady sensor offset, drop the rest of the month too
    month = local.dt.to_period("M")
    share = pd.Series(ref.index.isin(off_days), index=ref.index)[checked].groupby(ref.index[checked].to_period("M")).mean()
    bad_months = share.index[share >= BAD_MONTH_SHARE]
    flag[(flag == "ok") & month.isin(bad_months)] = "bad_month"

    h["snow_depth_clean"] = s.where(flag == "ok")
    h["depth_flag"] = flag
    h.index = index
    return h
