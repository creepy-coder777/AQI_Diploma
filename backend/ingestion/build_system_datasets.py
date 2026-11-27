"""Build reproducible city forecasting, history and station coverage datasets."""

from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data/processed/system"
LOCAL = "Asia/Yerevan"
BANDS = [(0, 90, 0, 50), (91, 354, 51, 100), (355, 554, 101, 150),
         (555, 1254, 151, 200), (1255, 2254, 201, 300), (2255, 3254, 301, 500)]
COLORS = ["green", "yellow", "orange", "red", "purple", "maroon"]
AQI_LIMITS = [50, 100, 150, 200, 300]


def aqi(pm):
    tenths = np.floor(np.nextafter(np.asarray(pm, dtype=float) * 10, np.inf))
    result = np.full(tenths.shape, np.nan)
    for lo, hi, low_index, high_index in BANDS:
        valid = (tenths >= lo) & ((tenths <= hi) | (hi == 3254))
        result[valid] = np.floor(low_index + (tenths[valid] - lo)
                                 * (high_index - low_index) / (hi - lo) + .5)
    return result


def nowcast(windows):
    """Columns run from newest to oldest, retaining the age of missing buckets."""
    valid = np.isfinite(windows)
    maximum = np.where(valid, windows, 0).max(axis=1)
    minimum = np.where(valid, windows, np.inf).min(axis=1)
    factor = np.divide(minimum, maximum, out=np.ones(len(windows)), where=maximum > 0)
    weights = np.clip(factor, .5, 1)[:, None] ** np.arange(12)
    denominator = (weights * valid).sum(axis=1)
    numerator = (weights * np.where(valid, windows, 0)).sum(axis=1)
    return np.divide(numerator, denominator, out=np.full(len(windows), np.nan),
                     where=valid[:, :3].sum(axis=1) >= 2)


def observed_aqi(pm):
    return aqi(nowcast(np.column_stack([pm.shift(h) for h in range(12)])))


def save(frame, name):
    frame.to_csv(OUT / name, index=False)


def city_datasets(raw):
    metrics = []
    predictions = []
    for city, group in raw.groupby("region_slug"):
        pm = group.set_index("timestamp")["avg_pm2.5"].sort_index().asfreq("h")
        pm = pm.tz_localize(LOCAL)
        if pm.lt(0).any() or np.isinf(pm).any():
            raise ValueError(f"Invalid PM2.5 in {city}")
        hourly_aqi = pd.Series(observed_aqi(pm), index=pm.index)
        save(pd.DataFrame({"bucket_start": pm.index, "pm25_ug_m3": pm,
                           "pm25_nowcast_aqi": hourly_aqi}), f"{city}_hourly.csv")

        daily = pm.resample("D").agg(["count", "mean", "min", "max"])
        daily["expected_hours"] = 24
        daily["meets_project_coverage"] = daily["count"].ge(18)
        # Keep the partial day visible but outside the eligible daily AQI series.
        daily.loc[daily.index + pd.Timedelta(days=1) > pm.index.max() + pd.Timedelta(hours=1),
                  "meets_project_coverage"] = False
        daily["included_pm25"] = daily["mean"].where(daily.meets_project_coverage)
        daily["pm25_daily_aqi"] = aqi(daily.included_pm25)
        save(daily.rename_axis("day").reset_index(), f"{city}_daily.csv")
        eligible = daily.included_pm25
        monthly = eligible.resample("MS").agg(["count", "mean", "median"])
        monthly["p95_daily_mean"] = eligible.resample("MS").quantile(.95)
        monthly["calendar_days"] = monthly.index.days_in_month
        for number, color in enumerate(COLORS):
            valid_aqi = daily.pm25_daily_aqi.notna()
            monthly[f"days_{color}"] = (
                (np.searchsorted(AQI_LIMITS, daily.pm25_daily_aqi) == number) & valid_aqi
            ).resample("MS").sum()
        save(monthly.rename_axis("month").reset_index(), f"{city}_monthly.csv")

        # Recent bucket is assumed available one hour after it closes in the backtest.
        # The source does not contain actual historical publication timestamps.
        issue = pm.index + pd.Timedelta(hours=2)
        hour = issue.hour * 2 * np.pi / 24
        year = (issue.dayofyear - 1) * 2 * np.pi / 365.2425
        table = pd.DataFrame({
            "issue_time_assumed": issue, "last_observed_bucket_start": pm.index,
            "lag_latest": pm, "lag_1h": pm.shift(), "lag_24h": pm.shift(24),
            "rolling_24h": pm.rolling(24, min_periods=18).mean(),
            "hour_sin": np.sin(hour), "hour_cos": np.cos(hour),
            "year_sin": np.sin(year), "year_cos": np.cos(year),
        }, index=pm.index)
        features = list(table.columns[2:])
        eligible = table[features].notna().all(axis=1)
        val_start = issue[int(len(issue) * .70)]
        test_start = issue[int(len(issue) * .85)]
        forecast = np.full((len(pm), 24), np.nan)
        for h in range(1, 25):
            # Horizon is elapsed time from issuance to the target bucket end.
            end = issue + pd.Timedelta(hours=h)
            target = pm.shift(-(h + 1))
            split = np.select([end < val_start,
                               (issue >= val_start) & (end < test_start),
                               issue >= test_start], ["train", "validation", "test"], default="gap")
            split = np.where(eligible & target.notna(), split, "unavailable")
            table[f"pm25_h{h:02d}"] = target
            table[f"aqi_h{h:02d}"] = hourly_aqi.shift(-(h + 1))
            table[f"split_h{h:02d}"] = split
            train = split == "train"
            model = make_pipeline(StandardScaler(), Ridge(alpha=10))
            model.fit(table.loc[train, features], target[train])
            forecast[eligible, h - 1] = model.predict(table.loc[eligible, features]).clip(min=0)
        for h in range(1, 25):
            end = issue + pd.Timedelta(hours=h)
            target = table[f"pm25_h{h:02d}"]
            target_aqi = table[f"aqi_h{h:02d}"]
            use = table[f"split_h{h:02d}"].eq("test")
            # Bridge the publication buffer with persistence, then use the predicted trajectory.
            path = np.column_stack([*[pm.shift(lag) for lag in range(10, -1, -1)], pm,
                                    forecast[:, :h]])
            predicted_aqi = aqi(nowcast(path[:, -12:][:, ::-1]))
            persistence_path = path.copy()
            persistence_path[:, -h:] = np.asarray(pm)[:, None]
            persistence_aqi = aqi(nowcast(persistence_path[:, -12:][:, ::-1]))
            comparisons = [
                ("persistence", pm.to_numpy(), persistence_aqi),
                ("ridge", forecast[:, h - 1], predicted_aqi),
            ]
            for method, predicted, predicted_index in comparisons:
                index_rows = use & np.isfinite(predicted_index) & target_aqi.notna()
                delta = predicted[use] - target[use]
                predicted_category = np.searchsorted(AQI_LIMITS, predicted_index[index_rows])
                actual_category = np.searchsorted(AQI_LIMITS, target_aqi[index_rows])
                metrics.append({"city": city, "horizon": h, "method": method,
                                "train_n": table[f"split_h{h:02d}"].eq("train").sum(),
                                "validation_n": table[f"split_h{h:02d}"].eq("validation").sum(),
                                "pm25_test_n": use.sum(), "mae": abs(delta).mean(),
                                "rmse": np.sqrt((delta**2).mean()), "aqi_test_n": index_rows.sum(),
                                "category_accuracy": (predicted_category == actual_category).mean(),
                                "aqi_mae": abs(predicted_index[index_rows] - target_aqi[index_rows]).mean(),
                                "high_aqi_misses": ((actual_category >= 2) & (predicted_category < 2)).sum(),
                                "high_aqi_test_n": (actual_category >= 2).sum()})
            if h in (1, 3, 6, 12, 24):
                predictions.append(pd.DataFrame({"city": city, "horizon": h,
                    "issue_time_assumed": issue[use], "target_bucket_end": end[use],
                    "observed_pm25": target[use].to_numpy(), "ridge_pm25": forecast[use, h - 1],
                    "observed_aqi": target_aqi[use].to_numpy(), "ridge_pm25_nowcast_aqi": predicted_aqi[use]}))
        save(table.reset_index(drop=True), f"{city}_forecast_dataset.csv")
    save(pd.DataFrame(metrics), "evaluation.csv")
    save(pd.concat(predictions, ignore_index=True), "test_predictions.csv")


def station_datasets():
    source = ROOT / "data/raw/airquality_am_stations"
    catalog = pd.read_csv(source / "sensors.csv")
    archives = []
    import hashlib
    import json
    manifest = json.loads((source / "station_source_manifest.json").read_text(encoding="utf-8"))
    for item in manifest:
        path = source / item["file"]
        if "_hourly_" not in path.name:
            continue
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != item["sha256"]:
                raise ValueError(f"Archive checksum mismatch: {path}")
        with path.open(encoding="utf-8-sig") as stream:
            skip = int(stream.readline().strip() == "SET")
        archives.append(pd.read_csv(path, skiprows=skip,
                                    usecols=["station_id", "timestamp", "pm2.5"]))
    observations = pd.concat(archives, ignore_index=True)
    observations["timestamp"] = pd.to_datetime(observations.timestamp, format="ISO8601")
    if observations.duplicated(["station_id", "timestamp"]).any():
        raise ValueError("Duplicate station hours")
    if not observations.timestamp.eq(observations.timestamp.dt.floor("h")).all():
        raise ValueError("Unaligned station hours")
    valid = observations["pm2.5"].ge(0) & np.isfinite(observations["pm2.5"])
    pm_rows = observations.loc[valid].sort_values("timestamp")
    summaries = []
    for station, group in pm_rows.groupby("station_id"):
        pm = group.set_index("timestamp")["pm2.5"].asfreq("h")
        gaps = pm.isna()
        longest = int(gaps.groupby(gaps.ne(gaps.shift()).cumsum()).sum().max())
        endpoint = pm.index[-1]
        last_aqi = observed_aqi(pm)[-1]
        summaries.append({"station_id": station, "first_pm25_bucket": pm.index[0],
                          "last_pm25_bucket": endpoint, "observed_hours": len(group),
                          "coverage_between_first_last": len(group) / len(pm),
                          "longest_gap_hours": longest,
                          "calendar_months_with_pm25": group.timestamp.dt.to_period("M").nunique(),
                          "last_pm25_ug_m3": pm.iloc[-1], "historical_pm25_nowcast_aqi": last_aqi})
    catalog["coordinate_variants"] = catalog.groupby("station_id").latitude.transform("size")
    variants = (catalog[["station_id", "latitude", "longitude"]].drop_duplicates()
                .groupby("station_id").size())
    stations = (catalog.sort_values(["is_suspicious", "last_measurement_time", "id"],
                                    ascending=[True, False, True]).drop_duplicates("station_id")
                [["station_id", "city_slug", "title", "latitude", "longitude"]].copy())
    stations["coordinate_variants"] = stations.station_id.map(variants)
    stations = stations.merge(pd.DataFrame(summaries), on="station_id", how="left",
                              validate="one_to_one")
    stations["archive_color"] = stations.historical_pm25_nowcast_aqi.map(
        lambda value: COLORS[np.searchsorted(AQI_LIMITS, value)] if pd.notna(value) else "gray")
    stations["forecast_status"] = "unvalidated"
    stations["reading_kind"] = "historical_archive"
    save(stations, "station_map_history.csv")


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    data = pd.read_csv(ROOT / "data/processed/city_hourly.csv", parse_dates=["timestamp"])
    city_datasets(data)
    station_datasets()
