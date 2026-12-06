"""Build the browser snapshot from the existing AirQuality.am archive derivatives."""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/processed"


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def numeric(value):
    return float(value) if value else None


def main():
    system = DATA / "system"
    snapshot = {"city": {}, "stations": [], "evaluation": []}
    for city in ("yerevan", "gyumri"):
        table = rows(system / f"{city}_hourly.csv")
        snapshot["city"][city] = [
            [row["bucket_start"].replace(" ", "T"), numeric(row["pm25_ug_m3"]),
             numeric(row["pm25_nowcast_aqi"])] for row in table[-720:]
        ]
    for row in rows(system / "station_map_history.csv"):
        if row["latitude"] and row["longitude"]:
            snapshot["stations"].append({
                "id": row["station_id"], "city": row["city_slug"], "name": row["title"],
                "lat": numeric(row["latitude"]), "lon": numeric(row["longitude"]),
                "at": row["last_pm25_bucket"].replace(" ", "T") + "+04:00",
                "pm25": numeric(row["last_pm25_ug_m3"]),
                "aqi": numeric(row["historical_pm25_nowcast_aqi"]),
            })
    snapshot["evaluation"] = rows(DATA / "thesis_pm25/metrics.csv")
    (ROOT / "frontend/data/archive.json").write_text(
        json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
