"""Audit station exports separately from the city model."""
import hashlib
import json

import pandas as pd

from backend.ingestion.audit_station_history import STATIONS, read_csv
from backend.forecasting.thesis_pm25 import OUT


def verify(path, metadata):
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    if digest != metadata["sha256"] or path.stat().st_size != metadata["bytes"]:
        raise ValueError(f"Integrity check failed: {path.name}")


def main():
    catalog = STATIONS / "sensors.csv"
    verify(catalog, json.loads((STATIONS / "station_catalog_source.json").read_text(encoding="utf-8")))
    sensors = read_csv(catalog)
    locations = sensors[["station_id", "city_slug"]].drop_duplicates().dropna(subset=["station_id"])
    if locations.station_id.duplicated().any():
        raise ValueError("Station assigned to multiple locations")
    manifest = json.loads((STATIONS / "station_source_manifest.json").read_text(encoding="utf-8"))
    audit = []
    for item in manifest:
        path = STATIONS / item["file"]
        verify(path, item)
        hourly = "_hourly_" in path.name
        pm = "pm2.5" if hourly else "avg_pm2.5"
        data = read_csv(path, usecols=["station_id", "timestamp", pm, "avg_pm10"])
        ts = pd.to_datetime(data.timestamp, format="ISO8601", errors="coerce")
        audit.append(dict(file=path.name, rows=len(data), missing_station=int(data.station_id.isna().sum()),
                          unmapped_station_rows=int((~data.station_id.isin(locations.station_id)).sum()),
                          invalid_timestamp=int(ts.isna().sum()),
                          off_grid=int((ts.notna() & ts.ne(ts.dt.floor("h" if hourly else "D"))).sum()),
                          repeated_key_rows=int(data.duplicated(["station_id", "timestamp"], keep=False).sum()),
                          pm25_missing=int(data[pm].isna().sum()), pm25_negative=int(data[pm].lt(0).sum()),
                          pm25_gt_pm10=int(data[pm].gt(data.avg_pm10).sum())))
    OUT.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(audit).to_csv(OUT / "station_archive_audit.csv", index=False)


if __name__ == "__main__":
    main()
