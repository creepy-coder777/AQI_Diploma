"""Run from the repository root with python -m backend.forecasting.study."""
import os
for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[var] = "2"

import json
from datetime import datetime, timezone
from importlib.metadata import version
import platform

import numpy as np
import pandas as pd
import joblib
from sklearn.ensemble import RandomForestRegressor
from xgboost import XGBRegressor
from lightgbm import LGBMRegressor
from catboost import CatBoostRegressor
from . import thesis_pm25 as p

WEATHER = ["avg_temperature", "avg_pressure", "avg_humidity", "total_rain", "avg_wind_speed"]


def context(grid):
    x = grid[WEATHER + ["avg_wind_direction", "pm10", "avg_no2"]].shift(2).copy()
    x["avg_humidity"] = x.avg_humidity.where(x.avg_humidity.between(0, 100))
    for name in ("avg_wind_speed", "total_rain", "avg_no2"):
        x[name] = x[name].where(x[name].ge(0))
    x["avg_pressure"] = x.avg_pressure.where(x.avg_pressure.gt(0))
    direction = x.pop("avg_wind_direction")
    angle = np.deg2rad(direction.where(direction.between(0, 360)))
    x["wind_sin"], x["wind_cos"] = np.sin(angle), np.cos(angle)
    x["weather_missing"] = x[WEATHER].isna().any(axis=1).astype(int)
    return x


def candidates():
    models = p.models()
    models["hist_gradient_boosting"].set_params(max_iter=70)
    models.update(
        forest=RandomForestRegressor(n_estimators=24, max_depth=12, max_features=.55,
                                     min_samples_leaf=8, max_samples=.4, n_jobs=2, random_state=42),
        xgb=XGBRegressor(n_estimators=70, max_depth=5, learning_rate=.08,
                         tree_method="hist", n_jobs=2, random_state=42),
        lgb=LGBMRegressor(n_estimators=70, num_leaves=20, learning_rate=.08,
                          verbosity=-1, n_jobs=2, random_state=42),
        cat=CatBoostRegressor(iterations=70, depth=6, learning_rate=.08,
                              random_seed=42, verbose=False, thread_count=2, allow_writing_files=False))
    return models


def forecast(name, model, frame, cols):
    if model is None:
        return frame["baseline_"+name].fillna(frame.baseline_persistence).to_numpy()
    return model.predict(frame[cols]).clip(0)


def score(y, pred):
    err = pred - np.asarray(y)
    return dict(n=len(err), mae=np.abs(err).mean(), rmse=np.sqrt(np.mean(err**2)),
                bias=err.mean(), r2=1-np.mean(err**2)/np.var(y) if np.var(y)>0 else None,
                under_rate=np.mean(err<0))


def run():
    for path in (p.OUT, p.MODELS):
        path.mkdir(parents=True, exist_ok=True)
    raw, sources = p.load()
    (p.OUT/"run_manifest.json").write_text(json.dumps(dict(sources=sources, version="v2",
        timezone_assumption=p.ZONE, availability_assumption_hours_after_bucket_end=1),indent=2))
    data = p.clean(raw)
    p.write(data, "processed_pm25")
    scores, predictions, strata, choices, folds = [], [], [], [], []
    info = dict(version="v2", started=datetime.now(timezone.utc).isoformat(), sources=sources,
                python=platform.python_version(), timezone=p.ZONE, delay_hours=1,
                packages={k:version(k) for k in ["numpy","pandas","joblib","scikit-learn",
                                                "xgboost","lightgbm","catboost","matplotlib","tzdata"]},
                parameters={k:v.get_params() for k,v in candidates().items()}, artifacts={})
    for city, rows in data.groupby("city"):
        grid = rows.set_index("timestamp")
        pm = grid.pm25
        start, end = pm.first_valid_index(), pm.last_valid_index()
        cuts = [(start + pd.Timedelta(days=int((end-start).days*q))).ceil("D")
                for q in (.70,.775,.85)]
        extra = context(grid)
        for h in p.HORIZONS:
            print(city,h,datetime.now(),flush=True)
            f = p.features(pm,h)
            base = list(f.columns[:f.columns.get_loc("baseline_persistence")])
            f = f.join(extra)
            f = f.loc[f.target.notna() & f.lag_0.notna()]
            splits = []
            for a,b in zip(cuts,cuts[1:]+[end+3*p.HOUR]):
                train = f.loc[f.target_ready_utc < a]
                val = f.loc[(f.index>=a) & (f.target_ready_utc < b)]
                assert train.target_ready_utc.max() < val.index.min() and len(val)>15
                splits.append((train,val))
                folds.append(dict(city=city,horizon=h,cut=a,train_n=len(train),eval_n=len(val),
                                  last_ready=train.target_ready_utc.max(),last_issue=val.index.max()))
            for exp,cols in [("A",base),("B",base+list(extra.drop(columns=["pm10","avg_no2"]))),
                             ("C",base+["pm10","avg_no2"])]:
                key = dict(city=city,horizon=h,experiment=exp)
                names = list(candidates())+["persistence","seasonal"] if exp!="C" else ["hist_gradient_boosting"]
                errors = {}
                for name in names:
                    errors[name] = []
                    for i,(tr,va) in enumerate(splits[:2]):
                        model = candidates().get(name)
                        if model is not None:
                            model.fit(tr[cols],tr.target)
                        pred = forecast(name,model,va,cols)
                        errors[name].extend(abs(pred-va.target.to_numpy()))
                        scores.append(dict(**key,model=name,split=f"validation{i+1}",**score(va.target,pred)))
                winner = min(names,key=lambda n: np.mean(errors[n]))
                tr,te = splits[-1]
                for name in names:
                    model = candidates().get(name)
                    if model is not None:
                        model.fit(tr[cols],tr.target)
                    pred = forecast(name,model,te,cols)
                    scores.append(dict(**key,model=name,split="test",**score(te.target,pred)))
                    if name!=winner:
                        continue
                    choices.append(dict(**key,model=name,validation_mae=np.mean(errors[name]),
                                        **score(te.target,pred)))
                    if exp=="C":
                        continue
                    filename = f"{city}_{h}h"+("_weather" if exp=="B" else "")+".joblib"
                    meta = dict(selected=name,columns=cols,assumed_delay_hours=1,**key,
                                training_cutoff=str(cuts[-1]))
                    info["artifacts"][filename]=meta
                    joblib.dump(dict(**meta,model=model),p.MODELS/filename,compress=3)
                    predictions.append(pd.DataFrame(dict(**key,model=name,issue_utc=te.index,
                        observed=te.target,prediction=pred,selected=exp=="A")).reset_index(drop=True))
                    month = pd.DatetimeIndex(te.target_bucket_utc).tz_convert(p.ZONE).month
                    for label,mask in [("high",te.target>=tr.target.quantile(.90)),
                                       ("winter",month.isin([12,1,2])),("summer",month.isin([6,7,8]))]:
                        if mask.any():
                            strata.append(dict(**key,group=label,threshold=tr.target.quantile(.90),
                                               **score(te.target[mask],pred[mask])))
            for items,title in [(scores,"metrics"),(choices,"selection"),(strata,"strata"),(folds,"folds")]:
                p.write(pd.DataFrame(items),title)
    p.write(pd.concat(predictions),"test_predictions")
    (p.MODELS/"metadata.json").write_text(p.metadata_json(info))
    pd.DataFrame(scores).to_json(p.MODELS/"metrics.json",orient="records",indent=2)


if __name__=="__main__":
    run()
