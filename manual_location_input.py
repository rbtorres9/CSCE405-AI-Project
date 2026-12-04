"""
Location helper: name a coordinate once, and every ingest script uses it.

Usage:
  python manual_location_input.py                 # add or overwrite an area (prompts for name + coordinates)
  python manual_location_input.py list
  python manual_location_input.py remove my_yard

Area names: lowercase letters, numbers and underscores (my_yard, lot_2).
Output files then look like: data/raw/openmeteo/archive/archive_my_yard_hourly.csv
"""

import argparse
import json
import re
from pathlib import Path

LOCATIONS_FILE = Path("config/locations.json")          # shareable areas
PRIVATE_FILE = Path("config/locations_private.json")    # private areas (e.g. home), gitignored

# accept file-safe names only (they become file names)
NAME_PATTERN = re.compile(r"[a-z0-9]+(?:_[a-z0-9]+)*")

def check_name(name: str) -> str:
    """Area names go straight into file names, so only lowercase letters, digits and single underscores."""
    name = name.strip()
    if not NAME_PATTERN.fullmatch(name):
        raise ValueError(f"Invalid area name '{name}'. Use lowercase letters, numbers and underscores, e.g. my_yard")
    return name


def read_file(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def write_file(path: Path, locs: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(locs, f, indent=2)


def load_locations() -> dict:
    """Shareable and private areas together. The ingest scripts read this."""
    return {**read_file(LOCATIONS_FILE), **read_file(PRIVATE_FILE)}


def validate(lat: float, lon: float) -> None:
    if not -90 <= lat <= 90:
        raise ValueError(f"Latitude {lat} out of range (-90..90)")
    if not -180 <= lon <= 180:
        raise ValueError(f"Longitude {lon} out of range (-180..180)")


def parse_coords(text: str) -> tuple[float, float]:
    """Accepts '61.1897, -149.8247' (Google Maps copy format) or '61.1897 -149.8247'."""
    parts = [p for p in re.split(r"[,\s]+", text.strip()) if p]
    if len(parts) != 2:
        raise ValueError("Enter exactly two numbers: latitude, longitude")
    return float(parts[0]), float(parts[1])


def add_location(name: str, lat: float, lon: float, private: bool) -> str:
    """Saves the area, replacing any existing one with the same name (interactive() asks first)."""
    name = check_name(name)
    validate(lat, lon)
    target, other = (PRIVATE_FILE, LOCATIONS_FILE) if private else (LOCATIONS_FILE, PRIVATE_FILE)

    # a name lives in one file only: drop it from the other file if it was there
    other_locs = read_file(other)
    if name in other_locs:
        del other_locs[name]
        write_file(other, other_locs)

    locs = read_file(target)
    locs[name] = {"name": name, "lat": round(lat, 5), "lon": round(lon, 5)}
    write_file(target, locs)
    print(f"Saved '{name}' -> {lat:.5f}, {lon:.5f} in {target}")
    return name


def remove_location(name: str) -> None:
    for path in (LOCATIONS_FILE, PRIVATE_FILE):
        locs = read_file(path)
        if name in locs:
            del locs[name]
            write_file(path, locs)
            print(f"Removed '{name}' from {path}")
            return
    raise ValueError(f"No area '{name}'. Run: python manual_location_input.py list")


def list_locations() -> None:
    private = read_file(PRIVATE_FILE)
    print(f"{'name':20s} {'lat':>10s} {'lon':>11s}  private")
    for name, loc in load_locations().items():
        print(f"{name:20s} {loc['lat']:10.5f} {loc['lon']:11.5f}  {'yes' if name in private else 'no'}")



def interactive() -> None:
    name = check_name(input("Area name (e.g. my_yard): "))
    existing = load_locations().get(name)
    if existing:
        answer = input(f"'{name}' already exists ({existing['lat']}, {existing['lon']}). Overwrite? [y/N]: ")
        if answer.strip().lower() != "y":
            print("Nothing saved.")
            return
    lat, lon = parse_coords(input("Coordinates (paste 'lat, lon' from Google Maps): "))
    private = input("Private area? [Y/n]: ").strip().lower() != "n"
    add_location(name, lat, lon, private)


def main() -> None:
    p = argparse.ArgumentParser(description="Manage named coordinates for the snow pipeline")
    sub = p.add_subparsers(dest="cmd")

    r = sub.add_parser("remove", help="remove an area by name")
    r.add_argument("name")

    sub.add_parser("list", help="show saved areas")

    args = p.parse_args()
    if args.cmd == "remove":
        remove_location(args.name)
    elif args.cmd == "list":
        list_locations()
    else:
        interactive()


if __name__ == "__main__":
    main()