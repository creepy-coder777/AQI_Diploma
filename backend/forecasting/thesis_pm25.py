"""Reproduce the retrospective city PM2.5 experiments from the source exports."""
import os
os.environ.setdefault("OMP_NUM_THREADS", "4")

import hashlib
import json
from pathlib import Path

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data/raw/airquality_am"
OUT = ROOT / "data/processed/thesis_pm25/v2"
MODELS = ROOT / "model_artifacts/thesis_pm25/v2"
HOUR = pd.Timedelta(hours=1)
HORIZONS = (1, 6, 12, 24)
ZONE = "Asia/Yerevan"
CITIES = ("yerevan", "gyumri")


def metadata_json(value):
    """Preserve NaN parameter names as strings in standards-compliant JSON."""
    def normalize(item):
        if isinstance(item, dict):
            return {key: normalize(val) for key, val in item.items()}
        if isinstance(item, (list, tuple)):
            return [normalize(val) for val in item]
        if isinstance(item, float) and np.isnan(item):
            return "NaN"
        return item

    return json.dumps(normalize(value), default=str, allow_nan=False, indent=2)


def write(frame, name):
    frame.to_csv(OUT / f"{name}.csv", index=False)


def load():
    manifest = json.loads((RAW / "source_manifest.json").read_text(encoding="utf-8-sig"))
    entries = {i["file"]: i["sha256"] for i in manifest["files"]
               if i["file"].startswith("city_avg_hourly/")}
    if not entries:
        raise ValueError("Hourly files missing from manifest")
    parts = []
    for name, digest in sorted(entries.items()):
        path = RAW / name
        # Git may expand LF to CRLF in existing Windows checkouts.
        content = path.read_bytes()
        if (hashlib.sha256(content).hexdigest() != digest and
                hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest() != digest):
            raise ValueError(f"Source digest mismatch: {name}")
        with path.open(encoding="utf-8-sig") as source:
            skip = int(source.readline().strip() == "SET")
        part = pd.read_csv(path, skiprows=skip, dtype=str)
        if parts and list(parts[0].columns[:-1]) != list(part.columns):
            raise ValueError(f"Schema changed: {name}")
        parts.append(part.assign(source_file=name))
    return pd.concat(parts, ignore_index=True), entries


def clean(raw):
    keys = ["region_slug", "timestamp"]
    fields = [c for c in raw if c not in keys + ["source_file"]]
    required = set(keys + ["avg_pm2.5", "avg_pm10"])
    if not required.issubset(raw.columns):
        raise ValueError("Missing required source columns")
    duplicate = raw.duplicated(subset=keys + fields)
    conflict = raw.loc[~duplicate].duplicated(subset=keys, keep=False)
    exact_counts = raw.assign(exact_duplicate=duplicate).groupby("region_slug").exact_duplicate.sum()
    if conflict.any():
        write(raw.loc[conflict[conflict].index], "conflicting_duplicates")
        raise ValueError("Conflicting city-hour records need source review")
    result = raw.loc[~duplicate].copy()
    parsed = pd.to_datetime(result.timestamp, format="%Y-%m-%d %H:%M:%S", errors="coerce")
    invalid = parsed.isna() | parsed.ne(parsed.dt.floor("h"))
    if invalid.any() or result.region_slug.isna().any():
        write(result.loc[invalid | result.region_slug.isna()], "invalid_keys")
        raise ValueError("Invalid city-hour keys need source review")
    result["timestamp"] = parsed.dt.tz_localize(ZONE).dt.tz_convert("UTC")
    summaries, audits, issues, grids, gaps = [], [], [], [], []
    for city, group in result.groupby("region_slug", sort=True):
        if city not in CITIES:
            continue
        group = group.sort_values("timestamp").set_index("timestamp")
        for column in fields:
            original = group[column]
            numeric = pd.to_numeric(original, errors="coerce")
            malformed = original.notna() & (numeric.isna() | ~np.isfinite(numeric))
            negative = numeric.lt(0) if column in {"avg_pm2.5", "avg_pm10"} else pd.Series(False, index=group.index)
            invalid_value = malformed | negative
            audits.append({"city": city, "field": column, "rows": len(group),
                           "source_nulls": int(original.isna().sum()),
                           "source_missing_pct": 100 * original.isna().mean(),
                           "malformed": int(malformed.sum()), "negative_pm": int(negative.sum())})
            if invalid_value.any():
                issues.append(pd.DataFrame({"city": city, "timestamp": group.index[invalid_value],
                                            "field": column, "value": original[invalid_value].to_numpy()}))
            group[column] = numeric.mask(invalid_value)
        group = group.rename(columns={"avg_pm2.5": "pm25", "avg_pm10": "pm10"})
        group["pm25_gt_pm10"] = group.pm25.gt(group.pm10)
        group["source_row"] = True
        grid = group.reindex(pd.date_range(group.index.min(), group.index.max(), freq="h", name="timestamp"))
        grid["source_row"] = grid.source_row.eq(True)
        missing = grid.pm25.isna()
        for _, run in grid.loc[missing].groupby(missing.ne(missing.shift()).cumsum()):
            gaps.append({"city": city, "start_utc": run.index.min(), "end_utc": run.index.max(),
                         "hours": len(run), "hours_with_source_row": int(run.source_row.sum())})
        summaries.append({"city": city, "hours": len(grid), "source_rows": len(group),
                          "absent_rows": len(grid)-len(group), "pm25_observed": int(grid.pm25.count()),
                          "pm25_missing": int(missing.sum()), "first_pm25_utc": grid.pm25.first_valid_index(),
                          "last_pm25_utc": grid.pm25.last_valid_index(), "pm25_max": grid.pm25.max(),
                          "pm25_gt_pm10": int(group.pm25_gt_pm10.sum()),
                          "exact_duplicates": int(exact_counts.get(city, 0))})
        grids.append(grid.assign(city=city).reset_index())
    if set(g.city.iloc[0] for g in grids) != set(CITIES):
        raise ValueError("Expected both cities")
    write(pd.DataFrame(summaries), "coverage")
    write(pd.DataFrame(audits), "column_audit")
    write(pd.DataFrame(gaps), "missing_runs")
    write(pd.concat(issues, ignore_index=True) if issues else
          pd.DataFrame(columns=["city", "timestamp", "field", "value"]), "invalid_values")
    clean_data = pd.concat(grids, ignore_index=True)
    if clean_data.duplicated(["city", "timestamp"]).any() or clean_data.pm25.lt(0).any():
        raise ValueError("Clean data invariant failed")
    return clean_data


def features(pm, horizon, delay=1, *, extended=True):
    issue = pm.index
    target_bucket = issue + (horizon-1)*HOUR
    latest = pm.shift(delay+1)
    frame = pd.DataFrame(index=issue)
    for lag in (0, 1, 3, 6, 12, 24, 48, 168):
        frame[f"lag_{lag}"] = latest.shift(lag)
    for window in ((6, 12, 24, 72) if extended else (6, 24, 72)):
        rolling = latest.rolling(window, min_periods=(window+1)//2)
        frame[f"mean_{window}"] = rolling.mean()
        frame[f"count_{window}"] = latest.notna().rolling(window).sum()
        if extended or window != 72:
            frame[f"std_{window}"] = rolling.std()
        if extended:
            frame[f"min_{window}"] = rolling.min()
            frame[f"max_{window}"] = rolling.max()
    if extended:
        frame["missing_24"] = 24 - frame.count_24
    frame["delta_3"] = frame.lag_0 - frame.lag_3
    local = target_bucket.tz_convert(ZONE)
    for label, position, period in (("hour", local.hour, 24), ("week", local.dayofweek, 7),
                                    ("year", local.dayofyear-1, 365.2425)):
        frame[f"{label}_sin"] = np.sin(2*np.pi*position/period)
        frame[f"{label}_cos"] = np.cos(2*np.pi*position/period)
    seasonal_lag = 24 if horizon+delay <= 24 else 48
    frame["baseline_persistence"] = latest
    frame["baseline_seasonal"] = pm.reindex(target_bucket-seasonal_lag*HOUR).to_numpy()
    frame["target_bucket_utc"] = target_bucket
    frame["target_ready_utc"] = issue+(horizon+delay)*HOUR
    frame["target"] = pm.reindex(target_bucket).to_numpy()
    return frame.rename_axis("issue_utc")


def models():
    return {
        "ridge": make_pipeline(SimpleImputer(strategy="median", add_indicator=True),
                               StandardScaler(), Ridge(alpha=10)),
        "hist_gradient_boosting": HistGradientBoostingRegressor(
            max_iter=140, max_leaf_nodes=15, min_samples_leaf=40,
            learning_rate=0.07, early_stopping=False, random_state=42),
    }


def metrics(frame, keys, output):
    for group, part in frame.groupby(keys, sort=True):
        if not isinstance(group, tuple):
            group = (group,)
        err = part.prediction-part.target
        output.append(dict(zip(keys, group), n=len(err), mae=err.abs().mean(),
                           rmse=np.sqrt(err.pow(2).mean()), bias=err.mean(),
                           p05_error=err.quantile(.05), median_error=err.median(),
                           p95_error=err.quantile(.95)))


def experiment(clean_data):
    prediction_parts, feature_parts, decisions, availability, stress_rows = [], [], [], [], []
    scores, strata = [], []
    for city, rows in clean_data.groupby("city", sort=True):
        pm = rows.set_index("timestamp").pm25
        first, last = pm.first_valid_index(), pm.last_valid_index()
        days = (last-first).days
        val_start = (first+pd.Timedelta(days=int(days*.70))).ceil("D")
        test_start = (first+pd.Timedelta(days=int(days*.85))).ceil("D")
        for horizon in HORIZONS:
            frame = features(pm, horizon, extended=False)
            cols = list(frame.columns[:frame.columns.get_loc("baseline_persistence")])
            frame["split"] = np.select(
                [frame.target_ready_utc.lt(val_start),
                 (frame.index>=val_start) & frame.target_ready_utc.lt(test_start),
                 frame.index>=test_start], ["train", "validation", "test"], default="purged")
            eligible = frame.target.notna() & frame.lag_0.notna()
            frame["eligible"] = eligible
            feature_parts.append(frame.reset_index().assign(city=city, horizon=horizon))
            train = frame.loc[eligible & frame.split.eq("train")]
            valid = frame.loc[eligible & frame.split.eq("validation")]
            test = frame.loc[eligible & frame.split.eq("test")]
            threshold = train.target.quantile(.90)
            for split in ("train", "validation", "test", "purged"):
                block = frame.loc[frame.split.eq(split) & (frame.index>=first)]
                availability.append(dict(city=city, horizon=horizon, split=split, hours=len(block),
                                         target_present=int(block.target.notna().sum()),
                                         eligible=int(block.eligible.sum())))
            assert train.target_ready_utc.max() < valid.index.min()
            assert valid.target_ready_utc.max() < test.index.min()
            fitted = models()
            predictions = {}
            for name, model in fitted.items():
                model.fit(train[cols], train.target)
                predictions[name] = (model.predict(valid[cols]).clip(0), model.predict(test[cols]).clip(0))
            for name in ("persistence", "seasonal"):
                predictions[name] = tuple(part[f"baseline_{name}"].fillna(part.baseline_persistence).to_numpy()
                                          for part in (valid, test))
            validation = {name: np.abs(values[0]-valid.target).mean() for name, values in predictions.items()}
            chosen = min(validation, key=validation.get)
            decisions.append(dict(city=city, horizon=horizon, selected=chosen, train_n=len(train),
                                  validation_n=len(valid), test_n=len(test), validation_start_utc=val_start,
                                  test_start_utc=test_start, high_pm25_cutoff=threshold,
                                  **{f"validation_mae_{name}": value for name, value in validation.items()}))
            joblib.dump(dict(model=fitted.get(chosen), selected=chosen, columns=cols, city=city,
                             horizon=horizon, assumed_delay_hours=1, high_pm25_cutoff=threshold),
                        MODELS / f"{city}_{horizon}h.joblib")
            for scenario, altered_pm, delay in (
                ("additional_delay_1h", pm, 2), ("additional_delay_3h", pm, 4),
                ("periodic_6h_outage", pm.mask((np.arange(len(pm)) % (7*24)) < 6), 1),
                ("periodic_24h_outage", pm.mask((np.arange(len(pm)) % (7*24)) < 24), 1)):
                scenario_data = features(altered_pm, horizon, delay, extended=False).reindex(test.index)
                available = scenario_data.lag_0.notna()
                current = scenario_data.loc[available]
                if chosen in fitted:
                    predicted = fitted[chosen].predict(current[cols]).clip(0)
                else:
                    predicted = current[f"baseline_{chosen}"].fillna(current.baseline_persistence)
                stress_rows.append(dict(city=city, horizon=horizon, selected=chosen, scenario=scenario,
                                        reference_hours=len(test), served=int(available.sum()),
                                        unavailable=int((~available).sum()),
                                        mae=np.abs(predicted-test.loc[available, "target"]).mean(),
                                        normal_mae_same_hours=np.abs(
                                            predictions[chosen][1][available.to_numpy()]-
                                            test.loc[available, "target"]).mean()))
            for name, (_, values) in predictions.items():
                part = test[["target_bucket_utc", "target"]].reset_index().assign(
                    city=city, horizon=horizon, model=name, prediction=values, selected=name==chosen)
                month = part.target_bucket_utc.dt.tz_convert(ZONE).dt.month
                part["season"] = np.select([month.isin([12,1,2]), month.isin([3,4,5]),
                                            month.isin([6,7,8])], ["winter","spring","summer"], default="autumn")
                part["high_pm25"] = part.target.ge(threshold)
                prediction_parts.append(part)
    predictions = pd.concat(prediction_parts, ignore_index=True)
    keys = ["city", "horizon", "model", "selected"]
    metrics(predictions, keys, scores)
    metrics(predictions, keys+["season", "high_pm25"], strata)
    pd.concat(feature_parts, ignore_index=True).to_csv(OUT / "features.csv.gz", index=False)
    write(pd.DataFrame(availability), "split_coverage")
    write(pd.DataFrame(decisions), "selection")
    write(pd.DataFrame(stress_rows), "stress")
    write(predictions, "test_predictions")
    write(pd.DataFrame(scores), "metrics")
    write(pd.DataFrame(strata), "stratified_metrics")
    return predictions, pd.DataFrame(scores)


def figures(predictions, scores):
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    for city, ax in zip(CITIES, axes):
        for model, data in scores.loc[scores.city.eq(city)].groupby("model"):
            ax.plot(data.horizon, data.mae, marker="o", label=model)
        ax.set(title=city.capitalize(), xlabel="Horizon (h)", ylabel="Test MAE (µg/m³)", xticks=HORIZONS)
    axes[1].legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(OUT / "mae_by_horizon.png", dpi=200)
    plt.close(fig)
    fig, axes = plt.subplots(2, 2, figsize=(11, 7))
    for row, city in enumerate(CITIES):
        for column, horizon in enumerate((1, 24)):
            ax = axes[row, column]
            part = predictions.loc[predictions.selected & predictions.city.eq(city) & predictions.horizon.eq(horizon)]
            ax.hist(part.prediction-part.target, bins=60)
            ax.axvline(0, color="black", linewidth=1)
            ax.set(title=f"{city.capitalize()} +{horizon} h", xlabel="Prediction minus observation (µg/m³)",
                   ylabel="Count")
    fig.tight_layout()
    fig.savefig(OUT / "error_distribution.png", dpi=200)
    plt.close(fig)


def audit_weather():
    records = []
    for path in sorted((ROOT / "data/processed/system").glob("weather_snapshot_*.json")):
        snapshot = json.loads(path.read_text(encoding="utf-8-sig"))
        received = pd.Timestamp(snapshot["received_at_utc"])
        if received.tzinfo is None:
            raise ValueError(f"Missing snapshot receipt timezone: {path.name}")
        for city, location in snapshot["locations"].items():
            forecast = location["forecast"]
            if forecast["utc_offset_seconds"] != 0:
                raise ValueError(f"Expected UTC forecast: {path.name}")
            hourly = forecast["hourly"]
            hours = pd.DatetimeIndex(pd.to_datetime(hourly["time"], utc=True))
            if (not hours.is_monotonic_increasing or hours.has_duplicates
                    or not ((hours[1:]-hours[:-1]) == HOUR).all()
                    or any(len(values) != len(hours) for values in hourly.values())):
                raise ValueError(f"Invalid hourly forecast array: {path.name}")
            records.append(dict(file=path.name, city=city, received_at_utc=received,
                                first_valid_time_utc=hours.min(), last_valid_time_utc=hours.max(),
                                forecast_hours_after_receipt=int((hours>=received).sum()),
                                model_release_time_verified=False, used_in_training=False))
    write(pd.DataFrame(records, columns=[
        "file", "city", "received_at_utc", "first_valid_time_utc", "last_valid_time_utc",
        "forecast_hours_after_receipt", "model_release_time_verified", "used_in_training"
    ]), "weather_audit")


def predict_saved(city, horizon, history, issue, *, weather=None):
    """Predict at an aligned UTC hour from timezone-aware, published bucket observations."""
    if city not in CITIES or horizon not in HORIZONS:
        raise ValueError("Unsupported city or horizon")
    issue = pd.Timestamp(issue)
    if issue.tzinfo is None or issue != issue.floor("h"):
        raise ValueError("Expected a timezone-aware, hour-aligned issue time")
    issue = issue.tz_convert("UTC")
    if not isinstance(history.index, pd.DatetimeIndex) or history.index.tz is None:
        raise ValueError("Expected timezone-aware bucket timestamps")
    if history.index.has_duplicates or not (history.index == history.index.floor("h")).all():
        raise ValueError("Expected unique, hour-aligned buckets")
    suffix = "_weather" if weather is not None else ""
    try:
        artifact = joblib.load(MODELS / f"{city}_{horizon}h{suffix}.joblib")
    except FileNotFoundError:
        return dict(city=city, horizon_hours=horizon, status="model_missing", pm25_ug_m3=None)
    delay = artifact["assumed_delay_hours"]
    latest = issue-(delay+1)*HOUR
    timeline = pd.date_range(issue-200*HOUR, issue, freq="h")
    values = pd.to_numeric(history.reindex(timeline), errors="raise")
    values = values.where(values.ge(0) & np.isfinite(values))
    values.loc[values.index>latest] = np.nan
    row = features(values, horizon, delay).loc[[issue]]
    result = dict(city=city, horizon_hours=horizon, issued_at_utc=issue.isoformat(),
                  target_end_utc=(issue+horizon*HOUR).isoformat(), pm25_ug_m3=None,
                  expected_latest_bucket_utc=latest.isoformat(), model=artifact["selected"])
    if row.lag_0.isna().iloc[0]:
        return dict(result, status="stale_or_missing")
    if weather is not None:
        from .study import context, WEATHER
        if (not isinstance(weather.index, pd.DatetimeIndex) or weather.index.tz is None
                or weather.index.has_duplicates or not weather.index.equals(weather.index.floor("h"))):
            raise ValueError("Expected unique timezone-aware weather hours")
        required = WEATHER + ["avg_wind_direction"]
        observed = weather[required].reindex(timeline).apply(pd.to_numeric, errors="raise")
        observed = observed.where(np.isfinite(observed))
        observed.loc[observed.index > latest] = np.nan
        extra = context(observed.assign(pm10=np.nan,avg_no2=np.nan))
        row = row.join(extra)
        result["weather_missing"] = bool(row.weather_missing.iloc[0])
    if artifact["model"] is None:
        prediction = row[f'baseline_{artifact["selected"]}'].fillna(row.baseline_persistence).iloc[0]
    else:
        prediction = artifact["model"].predict(row[artifact["columns"]])[0]
    return dict(result, status="ok", pm25_ug_m3=float(max(0, prediction)))


def legacy_replay():
    OUT.mkdir(parents=True, exist_ok=True)
    MODELS.mkdir(parents=True, exist_ok=True)
    raw, entries = load()
    clean_data = clean(raw)
    write(clean_data, "clean_hourly")
    write(clean_data[["city", "timestamp", "pm25", "source_row", "pm25_gt_pm10"]], "processed_pm25")
    month = clean_data.timestamp.dt.tz_convert(ZONE).dt.strftime("%Y-%m")
    monthly = clean_data.groupby(["city", month]).pm25.agg(["size", "count", "median", "mean"]).reset_index()
    monthly["coverage_pct"] = 100*monthly["count"]/monthly["size"]
    write(monthly, "monthly_drift")
    write(clean_data.loc[clean_data.pm25_gt_pm10.eq(True), ["city", "timestamp", "pm25", "pm10"]],
          "pm_inconsistencies")
    audit_weather()
    predictions, scores = experiment(clean_data)
    figures(predictions, scores)
    (OUT / "run_manifest.json").write_text(json.dumps(
        dict(sources=entries, timezone_assumption=ZONE, availability_assumption_hours_after_bucket_end=1,
             weather_in_training=False, pandas=pd.__version__, numpy=np.__version__,
             sklearn=sklearn.__version__, joblib=joblib.__version__), indent=2), encoding="utf-8")


if __name__ == "__main__":
    OUT = OUT.parent / "legacy_replay"
    MODELS = MODELS.parent / "legacy_replay"
    legacy_replay()


