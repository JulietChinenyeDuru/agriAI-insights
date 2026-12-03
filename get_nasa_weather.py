# I download monthly NASA POWER weather (1999-2023) for every Nigerian state into research/data/nasa_weather_nigeria.csv.
#
# How to run (needs only Python 3, no extra packages):
#   1. Run from the repository root (it reads research/data/nigeria_state_points.csv).
#   2. python research/get_nasa_weather.py
#   3. Wait about 2-5 minutes until it says "Done".

import csv
import json
import time
import urllib.request
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"

START_YEAR = 1999
END_YEAR = 2023
PARAMETERS = {
    "PRECTOTCORR": "rain_mm_per_day",   # rainfall (bias-corrected), mm/day
    "T2M": "temp_mean_c",               # mean air temperature at 2 m, °C
    "T2M_MAX": "temp_max_c",            # mean daily maximum temperature, °C
    "RH2M": "humidity_pct",             # relative humidity at 2 m, %
}
URL = (
    "https://power.larc.nasa.gov/api/temporal/monthly/point"
    "?parameters={params}&community=AG&longitude={lon}&latitude={lat}"
    "&start={start}&end={end}&format=JSON"
)


def fetch(lat, lon, tries=4):
    url = URL.format(params=",".join(PARAMETERS), lon=lon, lat=lat, start=START_YEAR, end=END_YEAR)
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(url, timeout=90) as response:
                return json.load(response)["properties"]["parameter"]
        except Exception as error:
            print(f"    attempt {attempt} failed: {error}")
            time.sleep(5 * attempt)
    raise RuntimeError("NASA POWER did not answer after several tries")


def main():
    with open(DATA / "nigeria_state_points.csv", newline="", encoding="utf-8") as f:
        states = list(csv.DictReader(f))

    rows = []
    for i, s in enumerate(states, start=1):
        print(f"[{i}/{len(states)}] {s['state']}")
        data = fetch(s["lat"], s["lon"])
        first = data[next(iter(PARAMETERS))]
        for key in sorted(first):          # keys look like "199901"; month "13" is the annual value
            year, month = int(key[:4]), int(key[4:])
            if month == 13:
                continue
            row = {"state": s["state"], "fnid": s["fnid"], "year": year, "month": month}
            for code, name in PARAMETERS.items():
                value = data[code].get(key)
                row[name] = "" if value is None or value == -999 else value
            rows.append(row)
        time.sleep(1)                      # be polite to NASA's server

    with open(DATA / "nasa_weather_nigeria.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"Done: {len(rows)} rows saved to nasa_weather_nigeria.csv")


if __name__ == "__main__":
    main()
