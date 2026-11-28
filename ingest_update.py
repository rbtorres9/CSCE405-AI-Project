"""
Shared update logic for the ingest scripts.

With a saved file, a run re-fetches only from the year of (last saved date - OVERLAP_DAYS)
and merges into the file: every saved row is kept, re-fetched rows replace saved rows with
the same timestamp. Without a saved file, or with --full, it fetches from --start-year
(default DEFAULT_START_YEAR) and replaces the file.
"""
from pathlib import Path

import pandas as pd

DEFAULT_START_YEAR = 2000
OVERLAP_DAYS = 30          # re-fetch recent data: late reports and QC revisions land here
LOCAL_TZ = "America/Anchorage"


def add_args(p, default_start: int = DEFAULT_START_YEAR) -> None:
    """--start-year / --full, shared by every script that can update."""
    p.add_argument("--start-year", type=int, default=None,
                   help=f"first year to fetch (default: resume from the saved file, else {default_start})")
    p.add_argument("--full", action="store_true",
                   help="ignore the saved file: fetch from --start-year and replace it")


def plan(args, out_path: Path, time_col: str, default_start: int = DEFAULT_START_YEAR) -> tuple[int, bool]:
    """Returns (first year to fetch, merge into the saved file?)."""
    resume = None if args.full else resume_year(out_path, time_col)
    start = args.start_year or resume or default_start
    mode = "update (merge into saved file)" if resume is not None else "full (replace file)"
    print(f"  mode: {mode}, fetching from {start}")
    return start, resume is not None


def resume_year(out_path: Path, time_col: str) -> int | None:
    """Year of (last saved timestamp - overlap), or None if there is no usable file."""
    if not out_path.exists():
        return None
    t = pd.read_csv(out_path, usecols=[time_col])[time_col]
    if t.empty:
        return None
    last = pd.to_datetime(t, utc=True).max()
    return (last - pd.Timedelta(days=OVERLAP_DAYS)).year


def merge_saved(out_path: Path, new: pd.DataFrame, time_col: str, value_cols: list[str], freq: str) -> pd.DataFrame:
    """Saved rows + fetched rows; fetched wins on the same timestamp. Never drops a saved row."""
    old = pd.read_csv(out_path, low_memory=False)
    old[time_col] = pd.to_datetime(old[time_col], utc=new[time_col].dt.tz is not None)
    new = new.dropna(subset=value_cols, how="all")              # empty fetched rows never overwrite saved values
    df = pd.concat([old, new], ignore_index=True)
    df = df.drop_duplicates(time_col, keep="last").set_index(time_col).sort_index()
    df = df.reindex(pd.date_range(df.index.min(), df.index.max(), freq=freq))   # keep the gap-free timeline
    df.index.name = time_col
    df = df.reset_index()

    for col in new.columns:                                     # restore types lost in the CSV round trip
        if str(new[col].dtype) in ("Int64", "boolean"):
            df[col] = df[col].astype(new[col].dtype)
        elif col in old and old[col].dtype.kind == "i":         # whole-number columns stay "79", not "79.0"
            df[col] = df[col].astype("Int64")
    if "station" in df:
        df["station"] = df["station"].ffill().bfill()
    if "ts_local" in df:
        df["ts_local"] = df[time_col].dt.tz_convert(LOCAL_TZ)

    added = len(df) - len(old)
    print(f"  merged: {len(old)} saved rows + {added} new rows -> {len(df)}")
    return df[list(new.columns)]
