"""Audit downloaded AirQuality.am station history by settlement."""
import hashlib
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw"
STATIONS = RAW / "airquality_am_stations"


def read_csv(path, **options):
    with path.open(encoding="utf-8-sig") as source:
        skip = int(source.readline().strip() == "SET")
    return pd.read_csv(path, skiprows=skip, encoding="utf-8-sig", **options)


def main():
    catalog_path = STATIONS / "sensors.csv"
    catalog_source = json.loads((STATIONS / "station_catalog_source.json").read_text(encoding="utf-8"))
    catalog_bytes = catalog_path.read_bytes()
    if hashlib.sha256(catalog_bytes).hexdigest() != catalog_source["sha256"] or len(catalog_bytes) != catalog_source["bytes"]:
        raise ValueError("Station catalog integrity check failed")
    catalog = read_csv(catalog_path)
    locations = catalog[["station_id", "city_slug"]].drop_duplicates()
    if locations.station_id.duplicated().any():
        raise ValueError("A station is assigned to more than one settlement")
    manifest = json.loads((STATIONS / "station_source_manifest.json").read_text(encoding="utf-8"))
    summaries = []
    for item in manifest:
        path = STATIONS / item["file"]
        with path.open("rb") as source:
            digest = hashlib.file_digest(source, "sha256").hexdigest()
        if digest != item["sha256"] or path.stat().st_size != item["bytes"]:
            raise ValueError(f"Archive integrity check failed: {path}")
        pm25_column = "pm2.5" if "_hourly_" in path.name else "avg_pm2.5"
        frame = read_csv(path, usecols=["station_id", "timestamp", pm25_column, "avg_pm10"])
        frame = frame.rename(columns={pm25_column: "avg_pm2.5"})
        frame["timestamp"] = pd.to_datetime(frame.timestamp, format="ISO8601")
        if frame[["station_id", "timestamp"]].isna().any().any():
            raise ValueError(f"Missing station or timestamp: {path}")
        duplicates = frame.duplicated(["station_id", "timestamp"], keep=False)
        print(f"{path.name}: {len(frame):,} rows, {duplicates.sum():,} rows with repeated keys")
        # Remove repeated keys from coverage totals so revisions are not counted twice.
        frame = frame.loc[~duplicates].merge(locations, on="station_id", how="left", validate="many_to_one")
        frame["city_slug"] = frame.city_slug.fillna("__unmapped__")
        frame["pm25_usable"] = frame["avg_pm2.5"].where(frame["avg_pm2.5"].ge(0))
        frame["pm25_time"] = frame.timestamp.where(frame.pm25_usable.notna())
        frame["pm25_station"] = frame.station_id.where(frame.pm25_usable.notna())
        summary = frame.groupby("city_slug").agg(
            rows=("timestamp", "size"),
            stations=("station_id", "nunique"),
            pm25_values=("pm25_usable", "count"),
            pm25_stations=("pm25_station", "nunique"),
            first_pm25=("pm25_time", "min"),
            last_pm25=("pm25_time", "max"),
            pm10_values=("avg_pm10", "count"),
        ).reset_index()
        summary.insert(0, "archive", path.name)
        summaries.append(summary)
    output = pd.concat(summaries, ignore_index=True)
    output.to_csv(ROOT / "data/processed/station_history_coverage.csv", index=False)
    hourly = output[output.archive.str.contains("_hourly_")]
    print(hourly.groupby("city_slug").pm25_values.sum().sort_values(ascending=False).to_string())


if __name__ == "__main__":
    main()
