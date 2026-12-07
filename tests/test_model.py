import numpy as np
import pandas as pd

from loyer.model import PpsfBaseline, split_frame


def test_split_is_deterministic_and_disjoint(frame):
    a, b = split_frame(frame, 42), split_frame(frame, 42)
    assert all(x.index.equals(y.index) for x, y in zip(a, b, strict=True))
    ids = [set(part["id"]) for part in a]
    assert sum(len(s) for s in ids) == len(frame) and len(set.union(*ids)) == len(frame)


def test_baseline_falls_back_from_city_to_state_to_country(frame):
    base = PpsfBaseline(min_rows=30).fit(frame)
    known = frame.head(1)
    rare_city = known.assign(cityname="Petiteville")
    unknown_state = known.assign(cityname="Nulle-part", state="VT")
    assert base.rate(known).iloc[0] == base.zone_[f"{known.cityname.iloc[0]}, {known.state.iloc[0]}"]
    assert base.rate(rare_city).iloc[0] == base.state_[known.state.iloc[0]]
    assert base.rate(unknown_state).iloc[0] == base.global_


def test_model_beats_baseline_on_synthetic_data(frame, estimator):
    holdout = frame.iloc[2700:]
    pred, low, high = estimator.predict_frame(holdout)
    mae = np.abs(pred - holdout["price"]).mean()
    assert mae < np.abs(estimator.baseline.predict(holdout) - holdout["price"]).mean()
    coverage = ((holdout["price"] >= low) & (holdout["price"] <= high)).mean()
    assert 0.65 <= coverage <= 0.95
    assert (low < pred).all() and (pred < high).all()


def test_estimate_returns_explanation_comparables_and_reliability(frame, estimator):
    payload = frame.iloc[0].drop(["id", "price"]).to_dict()
    out = estimator.estimate(payload)
    assert out["fiabilite"] == "fiable"
    assert len(out["comparables"]) == 5
    assert {f["facteur"] for f in out["explication"]["facteurs"]} >= {"Surface", "Localisation"}
    lo, hi = out["intervalle_80"]
    assert lo < out["loyer_estime"] < hi


def test_out_of_distribution_is_flagged(frame, estimator):
    payload = frame.iloc[0].drop(["id", "price"]).to_dict()
    huge = estimator.estimate(payload | {"square_feet": 9000.0, "bedrooms": 8.0})
    assert huge["fiabilite"] == "hors domaine"
    remote = estimator.ood.assess(pd.DataFrame([payload | {"latitude": 64.8, "longitude": -147.7,
                                                           "cityname": "Fairbanks", "state": "AK"}]))[0]
    assert remote["level"] != "fiable"
    assert any("ville absente" in r for r in remote["reasons"])
