"""Briques du composant intelligent : référence, pipelines, intervalle conforme,
comparables, détection hors distribution et explications SHAP."""
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor, IsolationForest, RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.model_selection import train_test_split
from sklearn.neighbors import BallTree, NearestNeighbors
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder, StandardScaler

from .common import CATEGORICAL, FLAGS, NUMERIC
from .data import US_STATES, build_features, zone_of

EARTH_KM = 6371.0


def split_frame(df, seed):
    """Découpage déterministe 60 / 15 / 10 / 15 : train, validation, calibration, test."""
    dev, test = train_test_split(df, test_size=0.15, random_state=seed)
    train, rest = train_test_split(dev, test_size=25 / 85, random_state=seed)
    val, cal = train_test_split(rest, test_size=10 / 25, random_state=seed)
    return train, val, cal, test


class PpsfBaseline:
    """Référence métier : médiane du prix au pied carré de la ville (n ≥ min_rows),
    sinon de l'État, sinon nationale, multipliée par la surface."""

    def __init__(self, min_rows=30):
        self.min_rows = min_rows

    def fit(self, frame):
        ppsf = frame["price"] / frame["square_feet"]
        zones = zone_of(frame)
        by_zone = ppsf.groupby(zones).agg(["median", "size"])
        self.zone_ = by_zone.loc[by_zone["size"] >= self.min_rows, "median"].to_dict()
        by_state = ppsf.groupby(frame["state"]).agg(["median", "size"])
        self.state_ = by_state.loc[by_state["size"] >= self.min_rows, "median"].to_dict()
        self.global_ = float(ppsf.median())
        return self

    def rate(self, frame):
        zones = zone_of(frame)
        rates = zones.map(self.zone_)
        rates = rates.fillna(frame["state"].map(self.state_))
        return rates.fillna(self.global_).astype(float)

    def predict(self, frame):
        return (self.rate(frame) * frame["square_feet"].astype(float)).to_numpy()


def _tree_prep():
    return ColumnTransformer(
        [("num", "passthrough", NUMERIC + FLAGS),
         ("state", OrdinalEncoder(categories=[US_STATES], handle_unknown="use_encoded_value", unknown_value=-1), CATEGORICAL)],
        verbose_feature_names_out=False,
    )


def candidates(seed):
    linear_prep = ColumnTransformer(
        [("num", StandardScaler(), NUMERIC + FLAGS),
         ("state", OneHotEncoder(categories=[US_STATES], handle_unknown="ignore"), CATEGORICAL)])
    return {
        "ridge": Pipeline([("prep", linear_prep), ("reg", Ridge(alpha=1.0))]),
        "random_forest": Pipeline([("prep", _tree_prep()), ("reg", RandomForestRegressor(
            n_estimators=150, min_samples_leaf=3, max_features=0.5, n_jobs=-1, random_state=seed))]),
        "hist_gradient_boosting": Pipeline([("prep", _tree_prep()), ("reg", HistGradientBoostingRegressor(
            max_iter=1500, learning_rate=0.05, max_leaf_nodes=127, min_samples_leaf=10, l2_regularization=1.0,
            early_stopping=False, random_state=seed))]),
    }


# Regroupement lisible des contributions SHAP pour l'utilisateur.
FACTOR_GROUPS = {
    "Surface": ["square_feet"],
    "Chambres": ["bedrooms"],
    "Salles de bain": ["bathrooms"],
    "Localisation": ["latitude", "longitude", "state"],
    "Équipements": ["n_amenities", "amen_parking", "amen_pool", "amen_gym", "amen_washer_dryer",
                    "amen_dishwasher", "amen_ac", "amen_patio", "amen_refrigerator"],
    "Animaux acceptés": ["pets_cats", "pets_dogs"],
    "Annonce (photo, frais)": ["has_photo_yes", "has_photo_thumb", "fee_yes"],
    "Saison de l'annonce": ["listing_month"],
}


@dataclass
class OODDetector:
    """Signale les logements éloignés des données d'apprentissage."""
    scaler: StandardScaler
    knn: NearestNeighbors
    knn_threshold: float
    knn_caution: float
    forest: IsolationForest
    ranges: dict
    zone_counts: dict
    min_zone_rows: int
    columns: list = field(default_factory=lambda: ["log_sqft", "bedrooms", "bathrooms", "latitude", "longitude"])

    @staticmethod
    def _space(frame):
        return pd.DataFrame({
            "log_sqft": np.log(frame["square_feet"].astype(float)),
            "bedrooms": frame["bedrooms"].astype(float),
            "bathrooms": frame["bathrooms"].astype(float),
            "latitude": frame["latitude"].astype(float),
            "longitude": frame["longitude"].astype(float),
        })

    @classmethod
    def fit(cls, train, calibration, min_zone_rows, seed):
        space = cls._space(train)
        scaler = StandardScaler().fit(space)
        knn = NearestNeighbors(n_neighbors=10).fit(scaler.transform(space))
        cal_dist = knn.kneighbors(scaler.transform(cls._space(calibration)))[0].mean(axis=1)
        forest = IsolationForest(n_estimators=200, contamination=0.01, random_state=seed).fit(scaler.transform(space))
        ranges = {c: (float(train[c].quantile(0.005)), float(train[c].quantile(0.995)))
                  for c in ["square_feet", "bedrooms", "bathrooms"]}
        counts = zone_of(train).value_counts().to_dict()
        return cls(scaler, knn, float(np.quantile(cal_dist, 0.99)), float(np.quantile(cal_dist, 0.90)),
                   forest, ranges, counts, min_zone_rows)

    def assess(self, frame):
        x = self.scaler.transform(self._space(frame))
        dist = self.knn.kneighbors(x)[0].mean(axis=1)
        iso = self.forest.predict(x) == -1
        zones = zone_of(frame)
        results = []
        for i in range(len(frame)):
            reasons = []
            row = frame.iloc[i]
            for col, (lo, hi) in self.ranges.items():
                if not lo <= float(row[col]) <= hi:
                    reasons.append(f"{col} hors de la plage d'apprentissage [{lo:g} ; {hi:g}]")
            far = bool(dist[i] > self.knn_threshold)
            sparse = bool(dist[i] > self.knn_caution)
            if far:
                reasons.append("très peu de logements similaires dans les données (distance kNN > p99)")
            elif sparse:
                reasons.append("logements similaires peu nombreux (distance kNN > p90)")
            if iso[i]:
                reasons.append("combinaison atypique (Isolation Forest)")
            n_zone = int(self.zone_counts.get(zones.iloc[i], 0))
            if n_zone == 0:
                reasons.append("ville absente des données d'apprentissage")
            elif n_zone < self.min_zone_rows:
                # Information seulement : sur la validation, l'erreur n'y est pas plus forte (cf. rapport).
                notes = f"zone peu représentée ({n_zone} annonces < {self.min_zone_rows})"
                reasons.append(notes)
            out_of_range = any("hors de la plage" in r for r in reasons)
            blocking = [r for r in reasons if not r.startswith("zone peu représentée")]
            if out_of_range or (far and iso[i]):
                level = "hors domaine"
            elif blocking:
                level = "prudence"
            else:
                level = "fiable"
            results.append({"level": level, "reasons": reasons, "knn_distance": float(dist[i]),
                            "zone_listings": n_zone})
        return results


class Comparables:
    """Biens comparables : voisins géographiques (haversine) re-classés par similarité."""

    def __init__(self, train, k=5, pool=60):
        cols = ["price", "square_feet", "bedrooms", "bathrooms", "latitude", "longitude", "cityname", "state"]
        self.table = train[cols].reset_index(drop=True).copy()
        self.tree = BallTree(np.radians(self.table[["latitude", "longitude"]].to_numpy()), metric="haversine")
        self.k, self.pool = k, pool

    def query(self, row):
        point = np.radians([[float(row["latitude"]), float(row["longitude"])]])
        dist, idx = self.tree.query(point, k=min(self.pool, len(self.table)))
        cand = self.table.iloc[idx[0]].copy()
        cand["distance_km"] = dist[0] * EARTH_KM
        sqft = float(row["square_feet"])
        score = (np.abs(np.log(cand["square_feet"] / sqft)) * 3
                 + np.abs(cand["bedrooms"] - float(row["bedrooms"]))
                 + np.abs(cand["bathrooms"] - float(row["bathrooms"])) * 0.5
                 + cand["distance_km"] / 10)
        best = cand.assign(score=score).nsmallest(self.k, "score")
        best["price_per_sqft"] = best["price"] / best["square_feet"]
        return best.drop(columns=["score"]).round({"distance_km": 2, "price_per_sqft": 2}).to_dict("records")


class RentEstimator:
    """Objet servi par l'API : prédiction, intervalle 80 %, comparables, explication, OOD."""

    def __init__(self, pipeline, conformal_q, comparables, ood, baseline, metadata):
        self.pipeline = pipeline
        self.conformal_q = conformal_q
        self.comparables = comparables
        self.ood = ood
        self.baseline = baseline
        self.metadata = metadata
        self._explainer = None

    def _features(self, frame):
        return build_features(frame)

    def predict_frame(self, frame):
        log_pred = self.pipeline.predict(self._features(frame))
        pred = np.exp(log_pred)
        return pred, pred * np.exp(-self.conformal_q), pred * np.exp(self.conformal_q)

    def explainer(self):
        if self._explainer is None:
            import shap
            self._explainer = shap.TreeExplainer(self.pipeline.named_steps["reg"])
        return self._explainer

    def explain(self, frame):
        prep = self.pipeline.named_steps["prep"]
        x = prep.transform(self._features(frame))
        names = list(prep.get_feature_names_out())
        phi = self.explainer().shap_values(x)[0]
        contrib = dict(zip(names, phi, strict=True))
        factors = []
        for label, cols in FACTOR_GROUPS.items():
            value = float(sum(contrib.get(c, 0.0) for c in cols))
            factors.append({"facteur": label, "effet_pct": round((np.exp(value) - 1) * 100, 1)})
        factors.sort(key=lambda f: abs(f["effet_pct"]), reverse=True)
        base = float(np.exp(np.ravel(self.explainer().expected_value)[0]))
        return {"loyer_de_reference": round(base, 0), "facteurs": factors}

    def estimate(self, payload: dict):
        frame = pd.DataFrame([payload])
        pred, low, high = self.predict_frame(frame)
        ood = self.ood.assess(frame)[0]
        return {
            "loyer_estime": round(float(pred[0]), 0),
            "intervalle_80": [round(float(low[0]), 0), round(float(high[0]), 0)],
            "reference_prix_m2": round(float(self.baseline.predict(frame)[0]), 0),
            "fiabilite": ood["level"],
            "raisons": ood["reasons"],
            "explication": self.explain(frame),
            "comparables": self.comparables.query(frame.iloc[0]),
        }
