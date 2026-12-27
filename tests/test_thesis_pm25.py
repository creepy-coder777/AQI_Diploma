import json
import unittest

import numpy as np
import pandas as pd

from backend.forecasting import thesis_pm25 as pipeline


class ThesisPipelineTest(unittest.TestCase):
    def test_future_perturbation_does_not_change_features(self):
        times = pd.date_range("2024-01-01", periods=500, freq="h", tz="UTC")
        source = pd.Series(np.arange(len(times), dtype=float), index=times)
        issue = times[300]
        altered = source.copy()
        altered.loc[issue-pipeline.HOUR:] += 10000
        for horizon in pipeline.HORIZONS:
            a = pipeline.features(source, horizon).loc[issue]
            b = pipeline.features(altered, horizon).loc[issue]
            pd.testing.assert_series_equal(a.drop("target"), b.drop("target"))
            self.assertNotEqual(a.target, b.target)
            self.assertEqual(a.lag_0, source.loc[issue-2*pipeline.HOUR])
            self.assertEqual(a.target, source.loc[issue+(horizon-1)*pipeline.HOUR])

    def test_saved_inference_matches_batch_and_rejects_stale_data(self):
        data = pd.read_csv(pipeline.OUT / "processed_pm25.csv", parse_dates=["timestamp"], low_memory=False)
        run = pd.read_csv(pipeline.OUT / "test_predictions.csv",
                          parse_dates=["issue_utc"])
        for (city, horizon), part in run.loc[run.selected].groupby(["city", "horizon"]):
            reference = part.iloc[15]
            history = data.loc[data.city.eq(city)].set_index("timestamp").pm25
            issue = reference.issue_utc
            prediction = pipeline.predict_saved(city, horizon, history.loc[:issue-2*pipeline.HOUR], issue)
            self.assertEqual(prediction["status"], "ok")
            self.assertAlmostEqual(prediction["pm25_ug_m3"], reference.prediction, places=9)
            stale = pipeline.predict_saved(city, horizon, history.loc[:issue-3*pipeline.HOUR], issue)
            self.assertEqual(stale["status"], "stale_or_missing")
            self.assertIsNone(stale["pm25_ug_m3"])

    def test_notebook_cells_and_language(self):
        for path in sorted((pipeline.ROOT / "notebooks").glob("thesis_*.ipynb")):
            cells = json.loads(path.read_text(encoding="utf-8"))["cells"]
            for cell in cells:
                source = "".join(cell["source"])
                if cell["cell_type"] == "code":
                    compile(source, path.name, "exec")
                    self.assertTrue(all(not line.lstrip().startswith("#") for line in source.splitlines()))
                else:
                    self.assertRegex(source, "[Ա-Ֆա-ֆ]")


if __name__ == "__main__":
    unittest.main()
