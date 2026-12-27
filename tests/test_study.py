import numpy as np
import pandas as pd
import pytest

from backend.forecasting import daily, study, thesis_pm25 as p


@pytest.fixture(scope="module")
def hourly():
    return pd.read_csv(p.OUT/"processed_pm25.csv",parse_dates=["timestamp"],low_memory=False)


def test_v2_selection_and_purge():
    decisions = pd.read_csv(p.OUT/"selection.csv")
    scores = pd.read_csv(p.OUT/"metrics.csv")
    folds = pd.read_csv(p.OUT/"folds.csv",parse_dates=["last_ready","cut"])
    assert len(folds)==24 and (folds.last_ready < folds.cut).all()
    assert len(decisions)==24
    for city in p.CITIES:
        for h in p.HORIZONS:
            part = scores[(scores.city==city)&(scores.horizon==h)]
            assert part.groupby("split").n.nunique().eq(1).all()
            for exp in ("A","B","C"):
                sub = part[part.experiment==exp]
                assert set(sub.model)==(set(study.candidates())|{"persistence","seasonal"}
                                        if exp!="C" else {"hist_gradient_boosting"})
                assert (sub.rmse+1e-10>=sub.mae).all()
                valid = sub[sub.split!="test"]
                assert set(valid.split)=={"validation1","validation2"}
                assert valid.groupby("model").size().eq(2).all()
                mean = (valid.n*valid.mae).groupby(valid.model).sum()/valid.groupby("model").n.sum()
                d = decisions[(decisions.city==city)&(decisions.horizon==h)&(decisions.experiment==exp)]
                assert len(d)==1 and mean[d.model.item()]==pytest.approx(mean.min())
                test = sub[(sub.split=="test")&(sub.model==d.model.item())]
                assert test.mae.item()==pytest.approx(d.mae.item())
                assert test.n.item()==d.n.item()


def test_weather_inference_and_future_isolation(hourly):
    data = pd.read_csv(p.OUT/"test_predictions.csv",parse_dates=["issue_utc"])
    assert data.selected.eq(data.experiment=="A").all()
    assert data.groupby(["city","horizon","experiment"]).ngroups==16
    for (city,h),group in data[data.experiment=="B"].groupby(["city","horizon"]):
        row=group.iloc[15]
        issue=row.issue_utc
        grid=hourly[hourly.city==city].set_index("timestamp")
        grid=grid.loc[issue-200*p.HOUR:issue+24*p.HOUR].copy()
        expected=study.context(grid).loc[issue]
        grid.loc[issue-p.HOUR:,study.WEATHER+["avg_wind_direction","pm10","avg_no2"]]=9999
        pd.testing.assert_series_equal(expected,study.context(grid).loc[issue])
        result=p.predict_saved(city,h,grid.pm25,issue,weather=grid)
        assert result["status"]=="ok"
        assert result["pm25_ug_m3"]==pytest.approx(row.prediction,abs=1e-8)


@pytest.mark.parametrize("value,index",[(0,0),(9.09,50),(9.1,51),(35.49,100),(35.5,101),
    (55.4,150),(55.5,151),(125.4,200),(125.5,201),(225.4,300),(225.5,301),(325.4,500)])
def test_subindex(value,index):
    assert daily.subindex(value)==index


def test_daily_replay(hourly):
    for bad in (-1,np.nan,np.inf):
        with pytest.raises(ValueError):
            daily.subindex(bad)
    df=pd.read_csv(p.OUT/"daily_predictions.csv",parse_dates=["issue_utc"])
    for city in p.CITIES:
        ref=df[df.city==city].iloc[10]
        history=hourly[hourly.city==city].set_index("timestamp").pm25
        issue=ref.issue_utc
        assert history.loc[issue:issue+23*p.HOUR].mean()==pytest.approx(ref.observed)
        result=daily.predict_day(city,history.loc[:issue-2*p.HOUR],issue)
        assert result["mean_24h_ug_m3"]==pytest.approx(ref.mean_24h)
        assert result["pm25_subindex"]==ref.pm25_subindex
        assert daily.predict_day(city,history.loc[:issue-3*p.HOUR],issue)["status"]=="stale_or_missing"


def test_missing_model(monkeypatch,tmp_path):
    monkeypatch.setattr(p,"MODELS",tmp_path)
    history=pd.Series([1.0],index=pd.date_range("2025-01-01",periods=1,tz="UTC"))
    assert p.predict_saved("gyumri",1,history,history.index[0])["status"]=="model_missing"
