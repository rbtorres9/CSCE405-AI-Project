"""
Visual helper — quick-look charts for the fetched snow data.

  python plots.py season   --season 2024 --area yard          # winter Oct 2024 - May 2025
  python plots.py event    --start 2024-12-01 --end 2024-12-07 --area yard
  python plots.py compare  --area airport                     # model vs station bias check
  python plots.py coverage --area yard                        # data gaps per month

Add --save to write PNGs to data/plots/ instead of opening a window, --dark for the dark theme.
"""
import argparse
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

DATA = Path("data/raw")
PLOT_DIR = Path("data/plots")
LOCAL_TZ = "America/Anchorage"

# Colors follow the data source (entity), never its position in a chart.
THEMES = {
    "light": {
        "surface": "#fcfcfb", "ink": "#0b0b0b", "ink2": "#52514e", "muted": "#898781",
        "grid": "#e1e0d9", "axis": "#c3c2b7", "critical": "#d03b3b",
        "series": {"forecast_office": "#2a78d6", "airport": "#eb6834",
                   "om_archive": "#1baf7a", "om_forecast": "#eda100"},
        "ramp": ["#cde2fb", "#9ec5f4", "#6da7ec", "#3987e5", "#256abf", "#184f95", "#0d366b"],
    },
    "dark": {
        "surface": "#1a1a19", "ink": "#f0efec", "ink2": "#c3c2b7", "muted": "#898781",
        "grid": "#2c2c2a", "axis": "#383835", "critical": "#d03b3b",
        "series": {"forecast_office": "#3987e5", "airport": "#d95926",
                   "om_archive": "#199e70", "om_forecast": "#c98500"},
        "ramp": ["#0d366b", "#184f95", "#256abf", "#3987e5", "#6da7ec", "#9ec5f4", "#cde2fb"],
    },
}
LABELS = {
    "forecast_office": "Forecast Office (daily)",
    "airport": "Airport station",
    "om_archive": "Open-Meteo archive",
    "om_forecast": "Open-Meteo forecast",
}


# ---------- theme ----------

def apply_theme(th: dict) -> None:
    plt.rcParams.update({
        "figure.facecolor": th["surface"], "axes.facecolor": th["surface"],
        "savefig.facecolor": th["surface"],
        "text.color": th["ink"], "axes.labelcolor": th["ink2"], "axes.titlecolor": th["ink"],
        "xtick.color": th["muted"], "ytick.color": th["muted"], "axes.edgecolor": th["axis"],
        "axes.grid": True, "grid.color": th["grid"], "grid.linewidth": 0.6, "axes.axisbelow": True,
        "axes.spines.top": False, "axes.spines.right": False,
        "font.family": "sans-serif", "font.sans-serif": ["Segoe UI", "Helvetica", "DejaVu Sans"],
        "font.size": 9, "axes.titlesize": 11, "axes.titleweight": "bold",
        "axes.titlelocation": "left", "lines.linewidth": 1.6,
        "legend.frameon": False, "legend.fontsize": 8, "legend.labelcolor": th["ink2"],
    })


# ---------- loaders (all return a naive local-time index) ----------

def _one(folder: Path, pattern: str) -> Path:
    hits = sorted(folder.glob(pattern))
    if not hits:
        raise SystemExit(f"No file matching {folder / pattern}. Run the ingest step first.")
    return hits[0]


def _local_index(df: pd.DataFrame) -> pd.DataFrame:
    df.index = pd.to_datetime(df["ts_utc"], utc=True).dt.tz_convert(LOCAL_TZ).dt.tz_localize(None)
    df.index.name = "ts"
    return df


def load_station_daily(key: str) -> pd.DataFrame:
    pattern = {"forecast_office": "USC00500275_*.csv", "airport": "USW00026451_*.csv"}[key]
    return pd.read_csv(_one(DATA / "ghcnd", pattern), parse_dates=["date"]).set_index("date")


def load_station_hourly() -> pd.DataFrame:
    return _local_index(pd.read_csv(_one(DATA / "ghcnh", "USW00026451_*_hourly.csv")))


def load_openmeteo(source: str, area: str) -> pd.DataFrame | None:
    path = DATA / "openmeteo" / f"{source}_{area}_hourly.csv"
    if not path.exists():
        print(f"Skipping {path.name} (not found; run: python ingest_openmeteo.py --areas {area})")
        return None
    return _local_index(pd.read_csv(path))


def daily_from_hourly(h: pd.DataFrame) -> pd.DataFrame:
    """Local calendar days, to line up with GHCN-Daily."""
    return pd.DataFrame({
        "snwd_mm": h["snwd_mm"].resample("D").mean(),
        "snowfall_mm": h["snowfall_mm"].resample("D").sum(min_count=1),
    })


def station_truth() -> pd.Series:
    """Forecast Office snow depth, gaps filled from the airport (same snowpack, r=0.998)."""
    fo = load_station_daily("forecast_office")["snwd_mm"]
    ap = load_station_daily("airport")["snwd_mm"]
    return fo.combine_first(ap)


# ---------- helpers ----------

def snowing_spans(flag: pd.Series) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Contiguous snowing runs. GHCNh hours are labeled hour-ending, so each span starts 1 h earlier."""
    f = flag.astype("boolean").fillna(False).astype(bool)
    starts = f.index[f & ~f.shift(1, fill_value=False)]
    ends = f.index[f & ~f.shift(-1, fill_value=False)]
    return [(s - pd.Timedelta(hours=1), e) for s, e in zip(starts, ends)]


def finish(fig, name: str, save: bool) -> None:
    if save:
        PLOT_DIR.mkdir(parents=True, exist_ok=True)
        path = PLOT_DIR / f"{name}.png"
        fig.savefig(path, dpi=200, bbox_inches="tight")
        print(f"Saved -> {path}")
        plt.close(fig)
    else:
        plt.show()


# ---------- charts ----------

def plot_season(season: int, area: str, th: dict, save: bool) -> None:
    """Daily snow depth for one winter: stations vs Open-Meteo at the chosen area."""
    start, end = pd.Timestamp(f"{season}-10-01"), pd.Timestamp(f"{season + 1}-05-31")
    series = {
        "forecast_office": load_station_daily("forecast_office")["snwd_mm"],
        "airport": load_station_daily("airport")["snwd_mm"],
    }
    for source, key in (("archive", "om_archive"), ("forecast", "om_forecast")):
        h = load_openmeteo(source, area)
        if h is not None:
            series[key] = daily_from_hourly(h)["snwd_mm"]

    fig, ax = plt.subplots(figsize=(11, 5))
    for key, s in series.items():
        s = s.loc[start:end]
        if s.dropna().empty:
            continue
        ax.plot(s.index, s / 10, color=th["series"][key], label=LABELS[key])

    ax.set_ylim(bottom=0)
    ax.set_xlim(start, end)
    ax.set_ylabel("Snow depth (cm)")
    ax.set_title(f"Snow depth, winter {season}–{str(season + 1)[-2:]}  ·  Open-Meteo point: {area}")
    ax.legend(loc="upper left")
    fig.tight_layout()
    finish(fig, f"season_{season}_{area}", save)


def plot_event(start: str, end: str, area: str, th: dict, save: bool) -> None:
    """Hourly close-up of a storm: depth, precipitation, temperature (3 panels, one shared time axis)."""
    t0, t1 = pd.Timestamp(start), pd.Timestamp(end) + pd.Timedelta(days=1)
    st = load_station_hourly().loc[t0:t1]
    models = {key: load_openmeteo(src, area) for src, key in (("archive", "om_archive"),
                                                              ("forecast", "om_forecast"))}
    models = {k: v.loc[t0:t1] for k, v in models.items() if v is not None}

    fig, (ax_d, ax_p, ax_t) = plt.subplots(3, 1, figsize=(11, 8), sharex=True,
                                            gridspec_kw={"height_ratios": [1.2, 1, 1]})

    # observed snowing hours shaded on every panel
    for ax in (ax_d, ax_p, ax_t):
        for s, e in snowing_spans(st["snowing"]):
            ax.axvspan(s, e, color=th["ink2"], alpha=0.10, lw=0)

    # 1) snow depth: airport readings are sparse, so dots; models are continuous lines
    ax_d.plot(st.index, st["snwd_mm"] / 10, "o", ms=6, color=th["series"]["airport"],
              mec=th["surface"], mew=1, label=LABELS["airport"])
    for key, m in models.items():
        ax_d.plot(m.index, m["snwd_mm"] / 10, color=th["series"][key], label=LABELS[key])
    ax_d.set_ylabel("Snow depth (cm)")
    ax_d.set_ylim(bottom=0)

    # 2) hourly liquid-equivalent precipitation (step lines; bars would be too dense)
    ax_p.step(st.index, st["prcp_mm"], where="pre", color=th["series"]["airport"])
    for key, m in models.items():
        ax_p.step(m.index, m["prcp_mm"], where="pre", color=th["series"][key])
    ax_p.set_ylabel("Precip (mm/h, liquid)")
    ax_p.set_ylim(bottom=0)

    # 3) temperature with the 0 °C rain/snow line; freezing precip as a status marker
    ax_t.axhline(0, color=th["axis"], lw=1, ls="--")
    ax_t.plot(st.index, st["temp_c"], color=th["series"]["airport"])
    for key, m in models.items():
        ax_t.plot(m.index, m["temp_c"], color=th["series"][key])
    fz = st[st["freezing_precip"].astype("boolean").fillna(False).astype(bool)]
    ax_t.plot(fz.index, fz["temp_c"], "X", ms=8, color=th["critical"], mec=th["surface"], mew=1)
    ax_t.set_ylabel("Temperature (°C)")

    handles, labels = ax_d.get_legend_handles_labels()
    handles += [Patch(color=th["ink2"], alpha=0.10, label="Snowing (airport obs)"),
                Line2D([], [], marker="X", ls="", ms=8, color=th["critical"], label="⚠ Freezing precip (airport obs)")]
    ax_d.legend(handles=handles, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=3)
    fig.suptitle(f"Storm close-up {start} → {end} (local time)  ·  Open-Meteo point: {area}",
                 x=0.01, ha="left", fontsize=11, fontweight="bold")
    ax_t.set_xlim(t0, t1)
    fig.autofmt_xdate()
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    finish(fig, f"event_{start}_{end}_{area}", save)


def plot_compare(area: str, th: dict, save: bool) -> None:
    """Model vs station daily snow depth (Nov-Apr) with a 1:1 line: is the model biased?"""
    truth = station_truth().rename("station")
    fig, ax = plt.subplots(figsize=(6.5, 6.5))
    stats_lines = []
    for source, key, marker in (("archive", "om_archive", "o"), ("forecast", "om_forecast", "^")):
        h = load_openmeteo(source, area)
        if h is None:
            continue
        both = pd.concat([truth, daily_from_hourly(h)["snwd_mm"].rename("model")], axis=1).dropna()
        both = both[both.index.month.isin([11, 12, 1, 2, 3, 4])]
        both = both[(both["station"] > 0) | (both["model"] > 0)]
        if both.empty:
            continue
        ax.scatter(both["station"] / 10, both["model"] / 10, s=36, marker=marker, alpha=0.55,
                   color=th["series"][key], edgecolors=th["surface"], linewidths=0.8, label=LABELS[key])
        err = (both["model"] - both["station"]) / 10
        stats_lines.append(f"{LABELS[key]}: bias {err.mean():+.1f} cm · MAE {err.abs().mean():.1f} cm · n={len(both)}")

    lim = max(ax.get_xlim()[1], ax.get_ylim()[1])
    ax.plot([0, lim], [0, lim], color=th["muted"], lw=1, ls="--")
    ax.annotate("1:1 (perfect)", xy=(lim * 0.97, lim * 0.97), ha="right", va="bottom",
                fontsize=8, color=th["muted"])
    ax.set_xlim(0, lim)
    ax.set_ylim(0, lim)
    ax.set_aspect("equal")
    ax.set_xlabel("Station snow depth (cm)")
    ax.set_ylabel(f"Open-Meteo snow depth at '{area}' (cm)")
    ax.set_title("Model vs station, daily, Nov–Apr")
    ax.legend(loc="upper left")
    ax.text(0.98, 0.03, "\n".join(stats_lines), transform=ax.transAxes, ha="right", va="bottom",
            fontsize=8, color=th["ink2"])
    for line in stats_lines:
        print(line)
    fig.tight_layout()
    finish(fig, f"compare_{area}", save)


def plot_coverage(area: str, th: dict, save: bool) -> None:
    """Monthly % of non-missing values per source/column: where are the gaps?"""
    rows = {}
    for key in ("forecast_office", "airport"):
        d = load_station_daily(key)
        rows[f"{LABELS[key]} · snow depth"] = d["snwd_mm"].notna().resample("MS").mean()
    st = load_station_hourly()
    for col, name in (("temp_c", "temperature"), ("prcp_mm", "precip"), ("snwd_mm", "snow depth*")):
        rows[f"Airport hourly · {name}"] = st[col].notna().resample("MS").mean()
    for source, key in (("archive", "om_archive"), ("forecast", "om_forecast")):
        h = load_openmeteo(source, area)
        if h is not None:
            rows[f"{LABELS[key]} · snowfall"] = h["snowfall_mm"].notna().resample("MS").mean()

    grid = pd.DataFrame(rows).T * 100
    grid = grid.loc[:, grid.columns >= pd.Timestamp("2015-01-01")]
    cmap = LinearSegmentedColormap.from_list("seq_blue", th["ramp"])

    fig, ax = plt.subplots(figsize=(12, 0.45 * len(grid) + 1.6))
    im = ax.imshow(grid.values, aspect="auto", cmap=cmap, vmin=0, vmax=100, interpolation="nearest")
    ax.set_yticks(range(len(grid)), grid.index)
    years = [i for i, c in enumerate(grid.columns) if c.month == 1]
    ax.set_xticks(years, [grid.columns[i].year for i in years])
    ax.grid(False)
    for spine in ax.spines.values():
        spine.set_visible(False)
    cb = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.01)
    cb.set_label("% of time steps with data")
    cb.outline.set_visible(False)
    ax.set_title("Data coverage by month")
    fig.text(0.01, 0.01, "* airport hourly snow depth is only reported when snow is on the ground, "
             "so summer gaps are expected", fontsize=7.5, color=th["muted"])
    fig.tight_layout(rect=(0, 0.04, 1, 1))
    finish(fig, f"coverage_{area}", save)


# ---------- CLI ----------

def main() -> None:
    p = argparse.ArgumentParser(description="Quick-look charts for the snow pipeline data")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--area", default="airport", help="area key from manual_location_input.py list")
    common.add_argument("--save", action="store_true", help="write PNG to data/plots/ instead of showing")
    common.add_argument("--dark", action="store_true", help="dark theme")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("season", parents=[common], help="daily snow depth for one winter")
    s.add_argument("--season", type=int, required=True, help="start year, e.g. 2024 for winter 2024-25")

    e = sub.add_parser("event", parents=[common], help="hourly storm close-up")
    e.add_argument("--start", required=True, help="YYYY-MM-DD (local)")
    e.add_argument("--end", required=True, help="YYYY-MM-DD (local, inclusive)")

    sub.add_parser("compare", parents=[common], help="model vs station scatter")
    sub.add_parser("coverage", parents=[common], help="monthly data coverage heatmap")

    args = p.parse_args()
    th = THEMES["dark" if args.dark else "light"]
    apply_theme(th)

    if args.cmd == "season":
        plot_season(args.season, args.area, th, args.save)
    elif args.cmd == "event":
        plot_event(args.start, args.end, args.area, th, args.save)
    elif args.cmd == "compare":
        plot_compare(args.area, th, args.save)
    else:
        plot_coverage(args.area, th, args.save)


if __name__ == "__main__":
    main()