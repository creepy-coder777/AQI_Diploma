"""Forecast the mean of a complete local day, independently of hourly horizons."""
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from datetime import datetime, timezone
import numpy as np
import pandas as pd
import joblib
from . import thesis_pm25 as p

# US EPA AQI Technical Assistance Document, May 2024, PM2.5, 24-hour average.
BANDS = ((0,90,0,50),(91,354,51,100),(355,554,101,150),
         (555,1254,151,200),(1255,2254,201,300),(2255,3254,301,500))


def subindex(mean_24h):
    value = Decimal(str(mean_24h))
    if not value.is_finite() or value < 0:
        raise ValueError("Expected a finite, nonnegative daily mean")
    x = (value*10).to_integral_value(rounding=ROUND_DOWN)
    for lo,hi,a,b in BANDS:
        if x<=hi or b==500:
            return int((a+(x-lo)*(b-a)/(hi-lo)).to_integral_value(rounding=ROUND_HALF_UP))


def design(pm):
    x = p.features(pm,24)
    cols = list(x.columns[:x.columns.get_loc("baseline_persistence")])
    x["daily"] = pm.rolling(24,min_periods=24).mean().shift(-23)
    x["previous"] = pm.shift(2).rolling(24,min_periods=24).mean()
    return x.loc[x.index.tz_convert(p.ZONE).hour==0], cols


def predict_day(city,history,issue):
    issue = pd.Timestamp(issue)
    if city not in p.CITIES or issue.tz is None or issue.tz_convert(p.ZONE)!=issue.tz_convert(p.ZONE).normalize():
        raise ValueError("Expected a local midnight and a supported city")
    if history.index.tz is None or history.index.has_duplicates or not history.index.equals(history.index.floor("h")):
        raise ValueError("Expected unique timezone-aware hourly data")
    index = pd.date_range(
        end=issue.tz_convert("UTC"),periods=201,freq="h")
    pm = history.reindex(index)
    pm = pm.where(pm.ge(0) & np.isfinite(pm) & (index<=issue-2*p.HOUR))
    x,cols = design(pm)
    row = x.iloc[[-1]]
    if row.previous.isna().any():
        return {"status":"stale_or_missing"}
    try:
        artifact = joblib.load(p.MODELS/f"{city}_daily.joblib")
    except FileNotFoundError:
        return {"status":"model_missing"}
    model = artifact["model"]
    value = row.previous.iloc[0] if model is None else max(0,model.predict(row[cols])[0])
    return dict(status="ok",mean_24h_ug_m3=float(value),pm25_subindex=subindex(value),
                day=str(issue.tz_convert(p.ZONE).date()),model=artifact["selected"])


def run():
    data = pd.read_csv(p.OUT/"processed_pm25.csv",parse_dates=["timestamp"],low_memory=False)
    results, forecasts = [], []
    metadata = dict(version="v2", started=datetime.now(timezone.utc).isoformat(),
                    dataset="run_manifest.json", dependencies="metadata.json",
                    parameters={name:model.get_params() for name,model in p.models().items()},
                    artifacts={})
    for city,g in data.groupby("city"):
        pm = g.set_index("timestamp").pm25
        x,cols = design(pm)
        x = x.dropna(subset=["daily","previous"])
        first = pm.first_valid_index()
        days = (pm.last_valid_index()-first).days
        cuts = [(first+pd.Timedelta(days=int(days*q))).ceil("D") for q in (.7,.775,.85)]
        errors = {"previous24":[],"ridge":[],"hist_gradient_boosting":[]}
        for i,cut in enumerate(cuts):
            train = x[x.target_ready_utc<cut]
            block = x[x.index>=cut]
            if i<2:
                block=block[block.target_ready_utc<cuts[i+1]]
            else:
                winner=min(errors,key=lambda k:np.mean(errors[k]))
            for name,model in dict(previous24=None,**p.models()).items():
                if model is not None:
                    model.fit(train[cols],train.daily)
                    pred=model.predict(block[cols]).clip(0)
                else:
                    pred=block.previous.to_numpy()
                err=pred-block.daily.to_numpy()
                if i<2:
                    errors[name].extend(abs(err))
                    continue
                aqi=np.array([subindex(y) for y in pred])
                actual=np.array([subindex(y) for y in block.daily])
                results.append(dict(city=city,model=name,selected=name==winner,n=len(err),
                    validation_mae=np.mean(errors[name]),mae=np.abs(err).mean(),
                    rmse=np.sqrt(np.mean(err**2)),bias=err.mean(),r2=1-np.mean(err**2)/np.var(block.daily),
                    subindex_mae=np.mean(abs(aqi-actual))))
                if name==winner:
                    metadata["artifacts"][city]=dict(features=cols,selected=name,cutoff=str(cut),
                                                     delay_hours=1,metrics=results[-1])
                    joblib.dump(dict(model=model,selected=name,columns=cols,cutoff=str(cut),
                                     version="v2",assumed_delay_hours=1),
                                p.MODELS/f"{city}_daily.joblib",compress=3)
                    forecasts.append(pd.DataFrame(dict(city=city,issue_utc=block.index,mean_24h=pred,
                        pm25_subindex=aqi,observed=block.daily.to_numpy(),observed_subindex=actual)))
    p.write(pd.DataFrame(results),"daily_metrics")
    p.write(pd.concat(forecasts),"daily_predictions")
    (p.MODELS/"daily_metadata.json").write_text(p.metadata_json(metadata))
    print(pd.DataFrame(results).to_string(index=False))


if __name__=="__main__":
    run()
