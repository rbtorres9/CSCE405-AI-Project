"""
Location helper: name a coordinate once, and every ingest script uses it.

Usage:
  python manual_location_input.py                              # interactive: prompts for name + coordinates
  python manual_location_input.py add "My Yard" 61.1897 -149.8247
  python manual_location_input.py add "My Yard" 61.19 -149.82 --force   # overwrite an existing area
  python manual_location_input.py list
  python manual_location_input.py remove my_yard

Area names become file-safe keys: "My Yard" -> my_yard
Output files then look like: data/raw/openmeteo/archive_my_yard_hourly.csv
"""
import argparse
import json
import math
import re
from pathlib import Path

LOCATIONS_FILE = Path("config/locations.json")
ANCHORAGE = (61.2181, -149.9003)  # downtown, used only for a sanity warning
WARN_KM = 100

# Seeded on first use; the airport point is needed later for the bias check against GHCNh.
DEFAULTS = {
    "airport": {"name": "Ted Stevens Airport", "lat": 61.1744, "lon": -149.9964},
}


def slugify(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")
    if not slug:
        raise ValueError("Area name must contain letters or numbers")
    return slug


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance (haversine)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(a))


def save_locations(locs: dict) -> None:
    LOCATIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOCATIONS_FILE.open("w", encoding="utf-8") as f:
        json.dump(locs, f, indent=2)


def load_locations() -> dict:
    if not LOCATIONS_FILE.exists():
        save_locations(dict(DEFAULTS))
        print(f"Created {LOCATIONS_FILE} with default locations")
    with LOCATIONS_FILE.open(encoding="utf-8") as f:
        return json.load(f)


def validate(lat: float, lon: float) -> None:
    if not -90 <= lat <= 90:
        raise ValueError(f"Latitude {lat} out of range (-90..90)")
    if not -180 <= lon <= 180:
        raise ValueError(f"Longitude {lon} out of range (-180..180)")
    d = distance_km(lat, lon, *ANCHORAGE)
    if d > WARN_KM:
        print(f"Warning: {d:.0f} km from downtown Anchorage. "
              f"Anchorage longitude should be negative (about -149.9).")


def parse_coords(text: str) -> tuple[float, float]:
    """Accepts '61.1897, -149.8247' (Google Maps copy format) or '61.1897 -149.8247'."""
    parts = [p for p in re.split(r"[,\s]+", text.strip()) if p]
    if len(parts) != 2:
        raise ValueError("Enter exactly two numbers: latitude, longitude")
    return float(parts[0]), float(parts[1])


def add_location(name: str, lat: float, lon: float, force: bool = False) -> str:
    validate(lat, lon)
    locs = load_locations()
    slug = slugify(name)
    if slug in locs and not force:
        raise ValueError(f"'{slug}' already exists ({locs[slug]}). Use --force to overwrite.")
    locs[slug] = {"name": name.strip(), "lat": round(lat, 5), "lon": round(lon, 5)}
    save_locations(locs)
    print(f"Saved '{slug}' -> {lat:.5f}, {lon:.5f}")
    return slug


def remove_location(slug: str) -> None:
    locs = load_locations()
    if slug not in locs:
        raise ValueError(f"No area '{slug}'. Run: python manual_location_input.py list")
    del locs[slug]
    save_locations(locs)
    print(f"Removed '{slug}'")


def list_locations() -> None:
    locs = load_locations()
    print(f"{'key':20s} {'name':28s} {'lat':>10s} {'lon':>11s} {'km to downtown':>15s}")
    for slug, loc in locs.items():
        d = distance_km(loc["lat"], loc["lon"], *ANCHORAGE)
        print(f"{slug:20s} {loc['name']:28s} {loc['lat']:10.5f} {loc['lon']:11.5f} {d:15.1f}")


def interactive() -> None:
    name = input("Area name (e.g. My Yard): ").strip()
    lat, lon = parse_coords(input("Coordinates (paste 'lat, lon' from Google Maps): "))
    try:
        add_location(name, lat, lon)
    except ValueError as e:
        if "already exists" in str(e) and input(f"{e}\nOverwrite? [y/N]: ").lower() == "y":
            add_location(name, lat, lon, force=True)
        else:
            raise


def main() -> None:
    p = argparse.ArgumentParser(description="Manage named coordinates for the snow pipeline")
    sub = p.add_subparsers(dest="cmd")

    a = sub.add_parser("add", help="add or update an area")
    a.add_argument("name")
    a.add_argument("lat", type=float)
    a.add_argument("lon", type=float)
    a.add_argument("--force", action="store_true", help="overwrite if it exists")

    r = sub.add_parser("remove", help="remove an area by key")
    r.add_argument("key")

    sub.add_parser("list", help="show saved areas")

    args = p.parse_args()
    if args.cmd == "add":
        add_location(args.name, args.lat, args.lon, args.force)
    elif args.cmd == "remove":
        remove_location(args.key)
    elif args.cmd == "list":
        list_locations()
    else:
        interactive()


if __name__ == "__main__":
    main()