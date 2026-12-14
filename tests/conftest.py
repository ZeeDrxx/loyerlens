"""Fixtures : un petit jeu synthétique et un bundle entraîné en quelques secondes,
pour tester l'API sans télécharger les 100 000 annonces."""
import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="loyerlens-tests-"))
os.environ.setdefault("JWT_SECRET", "test-secret-" + "x" * 40)
os.environ.setdefault("INTERNAL_TOKEN", "internal-" + "y" * 40)
os.environ["AUTH_DATABASE_URL"] = f"sqlite:///{(_TMP / 'auth.db').as_posix()}"
os.environ["HISTORY_DATABASE_URL"] = f"sqlite:///{(_TMP / 'history.db').as_posix()}"
os.environ["MODEL_PATH"] = str(_TMP / "champion.joblib")
os.environ["REPORTS_DIR"] = str(_TMP / "reports")
os.environ["ADMIN_EMAIL"] = "admin@example.com"
os.environ["ADMIN_PASSWORD"] = "admin-password-123"

import joblib  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import pytest  # noqa: E402

from loyer.data import build_features  # noqa: E402
from loyer.model import Comparables, OODDetector, PpsfBaseline, RentEstimator, candidates  # noqa: E402

CITIES = [("Seattle", "WA", 47.61, -122.33, 2.6), ("Austin", "TX", 30.27, -97.74, 1.5),
          ("Chicago", "IL", 41.88, -87.63, 1.8), ("Tulsa", "OK", 36.15, -95.99, 0.9)]


def synthetic(n=3000, seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n):
        city, state, lat, lon, rate = CITIES[i % len(CITIES)]
        sqft = float(rng.uniform(400, 1800))
        beds = float(max(0, round(sqft / 450 + rng.normal(0, 0.5))))
        amen = ",".join(rng.choice(["Parking", "Pool", "Gym", "Dishwasher", "AC"], size=rng.integers(0, 4), replace=False))
        price = (rate * sqft * (1 + 0.08 * beds) * float(np.exp(rng.normal(0, 0.08)))
                 + 250 * ("Pool" in amen) + 150 * ("Gym" in amen))
        rows.append({"id": i, "price": round(price), "square_feet": sqft, "bedrooms": beds,
                     "bathrooms": float(max(1, beds // 2 + 1)), "latitude": lat + rng.normal(0, 0.03),
                     "longitude": lon + rng.normal(0, 0.03), "cityname": city, "state": state,
                     "amenities": amen, "pets_allowed": "Cats" if i % 3 else "None", "has_photo": "Yes",
                     "fee": "No", "time": 1568000000 + i * 60})
    return pd.DataFrame(rows)


@pytest.fixture(scope="session")
def frame():
    return synthetic()


@pytest.fixture(scope="session")
def estimator(frame):
    train, cal = frame.iloc[:2400], frame.iloc[2400:]
    pipe = candidates(0)["hist_gradient_boosting"].set_params(reg__max_iter=150, reg__max_leaf_nodes=15, reg__min_samples_leaf=20)
    pipe.fit(build_features(train), np.log(train["price"]))
    resid = np.abs(np.log(cal["price"]) - pipe.predict(build_features(cal)))
    est = RentEstimator(pipe, float(np.quantile(resid, 0.8)), Comparables(train), OODDetector.fit(train, cal, 30, 0),
                        PpsfBaseline(30).fit(train), {"algorithm": "hist_gradient_boosting", "run_id": "test"})
    joblib.dump(est, os.environ["MODEL_PATH"])
    return est
