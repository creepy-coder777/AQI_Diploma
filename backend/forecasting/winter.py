"""Winter validation diagnostic for Gyumri, whose holdout has no winter."""
import pandas as pd
from . import thesis_pm25 as p
from . import study


def run():
    grid = pd.read_csv(p.OUT/"processed_pm25.csv", parse_dates=["timestamp"], low_memory=False)
    grid = grid.loc[grid.city=="gyumri"].set_index("timestamp")
    folds = pd.read_csv(p.OUT/"folds.csv",parse_dates=["cut"])
    choices = pd.read_csv(p.OUT/"selection.csv")
    result = []
    for h in p.HORIZONS:
        cuts = folds.loc[(folds.city=="gyumri") & (folds.horizon==h),"cut"].tolist()
        x = p.features(grid.pm25,h)
        cols = list(x.columns[:x.columns.get_loc("baseline_persistence")])
        extra = study.context(grid).drop(columns=["pm10","avg_no2"])
        x = x.join(extra).dropna(subset=["target","lag_0"])
        train = x[x.target_ready_utc<cuts[0]]
        block = x[(x.index>=cuts[0]) & (x.target_ready_utc<cuts[1])]
        winter = block[block.target_bucket_utc.dt.tz_convert(p.ZONE).dt.month.isin([12,1,2])]
        for exp in ["A","B"]:
            name = choices.loc[(choices.city=="gyumri") & (choices.horizon==h) &
                               (choices.experiment==exp),"model"].item()
            fields = cols if exp=="A" else cols+list(extra)
            model = study.candidates().get(name)
            if model is not None:
                model.fit(train[fields],train.target)
            pred = study.forecast(name,model,winter,fields)
            result.append(dict(city="gyumri",horizon=h,experiment=exp,model=name,
                               split="validation1",**study.score(winter.target,pred)))
    p.write(pd.DataFrame(result),"winter_validation")
    print(pd.DataFrame(result).round(3).to_string(index=False))


if __name__=="__main__":
    run()
