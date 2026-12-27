import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from backend.forecasting import thesis_pm25 as m


def test_raw_manifest():
    raw, sources = m.load()
    assert sources == json.loads((m.OUT / "run_manifest.json").read_text())["sources"]
    assert set(raw.region_slug) == set(m.CITIES)


def test_manifest_accepts_windows_newlines_only(tmp_path, monkeypatch):
    name = "city_avg_hourly/sample.csv"
    path = tmp_path / name
    path.parent.mkdir()
    original = b"region_slug,timestamp,avg_pm2.5\nyerevan,2025-01-01 00:00:00,12\n"
    digest = hashlib.sha256(original).hexdigest()
    (tmp_path / "source_manifest.json").write_text(json.dumps(
        {"files": [{"file": name, "sha256": digest}]}))
    monkeypatch.setattr(m, "RAW", tmp_path)
    path.write_bytes(original.replace(b"\n", b"\r\n"))
    assert m.load()[0].iloc[0]["avg_pm2.5"] == "12"
    path.write_bytes(original.replace(b",12", b",13"))
    with pytest.raises(ValueError, match="digest mismatch"):
        m.load()


def test_checkout_content_and_coverage(tmp_path, monkeypatch):
    # Compare logical CSV content separately from the strict production byte check.
    sources = json.loads((m.OUT / "run_manifest.json").read_text())["sources"]
    frames = []
    for name, digest in sources.items():
        path = m.RAW / name
        b = path.read_bytes().replace(b"\r\n", b"\n")
        assert hashlib.sha256(b).hexdigest() == digest, name
        frames.append(pd.read_csv(path, skiprows=int(b.startswith(b"SET")), dtype=str)
                      .assign(source_file=name))
    expected = pd.read_csv(m.OUT / "coverage.csv").set_index("city")
    monkeypatch.setattr(m, "OUT", tmp_path)
    clean = m.clean(pd.concat(frames, ignore_index=True))
    for city in m.CITIES:
        rows = clean.loc[clean.city == city]
        assert rows.timestamp.diff().dropna().eq(m.HOUR).all()
        assert rows.pm25.count() == expected.loc[city, "pm25_observed"]
        assert rows.pm25.isna().sum() == expected.loc[city, "pm25_missing"]


def test_conflicting_source_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(m, "OUT", tmp_path)
    rows = pd.DataFrame({"region_slug":["gyumri"]*2, "timestamp":["2025-01-01 00:00:00"]*2,
                         "avg_pm2.5":["20","21"], "avg_pm10":["40"]*2})
    with pytest.raises(ValueError, match="Conflicting"):
        m.clean(rows)


@pytest.mark.parametrize("h",[1,6,12,24])
def test_inference_contract(h, monkeypatch):
    idx = pd.date_range("2025-01-01", periods=230, freq="h", tz="UTC")
    history = pd.Series(np.arange(len(idx),dtype=float),index=idx)
    issue = idx[-1]
    monkeypatch.setattr(m.joblib,"load",lambda path: dict(assumed_delay_hours=1,
                        model=None,selected="persistence"))
    result = m.predict_saved("gyumri",h,history,issue)
    assert result["pm25_ug_m3"] == history.iloc[-3]
    assert pd.Timestamp(result["target_end_utc"]) == issue+h*m.HOUR
    assert m.predict_saved("gyumri",h,history.iloc[:-3],issue)["status"] == "stale_or_missing"
    with pytest.raises(ValueError):
        m.predict_saved("gyumri",h,history,issue.tz_localize(None))


def test_legacy_selection_by_validation_and_counts():
    decisions = pd.read_csv(m.OUT.parent / "selection.csv")
    scores = pd.read_csv(m.OUT.parent / "metrics.csv")
    assert len(decisions) == 8
    for city in m.CITIES:
        for h in m.HORIZONS:
            d = decisions[(decisions.city==city)&(decisions.horizon==h)].iloc[0]
            part = scores[(scores.city==city)&(scores.horizon==h)]
            assert set(part.model) == {"ridge","hist_gradient_boosting","seasonal","persistence"}
            assert part.n.eq(d.test_n).all()
            assert part.loc[part.selected,"model"].tolist() == [d.selected]
            assert min(part.model,key=lambda name:d["validation_mae_"+name]) == d.selected
            assert (part.rmse >= part.mae).all()

