"""Capture Open-Meteo forecasts with receipt time and their original units."""
from datetime import datetime, timezone
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
LOCATIONS = {"yerevan": (40.18, 44.51), "gyumri": (40.79, 43.85)}
FIELDS = ("temperature_2m", "relative_humidity_2m", "apparent_temperature",
          "precipitation_probability", "precipitation", "weather_code",
          "wind_speed_10m", "wind_direction_10m", "wind_gusts_10m", "cloud_cover")


def main():
    params = urlencode({
        "latitude": ",".join(str(point[0]) for point in LOCATIONS.values()),
        "longitude": ",".join(str(point[1]) for point in LOCATIONS.values()),
        "hourly": ",".join(FIELDS),
        "wind_speed_unit": "ms", "forecast_days": 3, "timezone": "UTC",
    })
    url = f"https://api.open-meteo.com/v1/forecast?{params}"
    with urlopen(Request(url, headers={"User-Agent": "AQI-Diploma-Research/1.0"}), timeout=25) as response:
        payload = json.load(response)
    received = datetime.now(timezone.utc)
    if len(payload) != len(LOCATIONS):
        raise ValueError("Unexpected forecast location count")
    cities = {}
    for (city, (latitude, longitude)), forecast in zip(LOCATIONS.items(), payload, strict=True):
        if (abs(latitude - forecast["latitude"]) > .25
                or abs(longitude - forecast["longitude"]) > .25
                or forecast["utc_offset_seconds"] != 0):
            raise ValueError(f"Unexpected coordinates or timezone for {city}")
        hourly = forecast["hourly"]
        hours = hourly["time"]
        if len(hours) != 72 or any(len(hourly[field]) != len(hours) for field in FIELDS):
            raise ValueError(f"Unexpected forecast series for {city}")
        cities[city] = {"requested_coordinates": [latitude, longitude], "forecast": forecast}
    output = ROOT / "data/processed/system"
    output.mkdir(parents=True, exist_ok=True)
    name = received.strftime("weather_snapshot_%Y%m%dT%H%M%S_%fZ.json")
    path = output / name
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"source_url": url, "received_at_utc": received.isoformat(),
                                      "locations": cities}, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)
    print(path.name)


if __name__ == "__main__":
    main()
