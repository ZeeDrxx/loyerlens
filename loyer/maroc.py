"""Pilote Maroc : même méthode que le modèle américain, sur des annonces marocaines en dirhams.

Le jeu n'est pas fourni : il se collecte selon docs/maroc/PROTOCOLE.md, dans data/maroc/annonces.csv
(hors Git, comme les données UCI). Cette étape valide le contrat, entraîne, calibre et évalue.

Usage : python -m loyer.maroc --csv data/maroc/annonces.csv
"""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pandera.pandas as pa
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OrdinalEncoder

from .common import BASE

VILLES = ["Casablanca", "Rabat", "Salé", "Témara", "Marrakech", "Tanger", "Fès", "Agadir", "Meknès", "Kénitra",
          "Mohammedia", "Oujda", "El Jadida", "Tétouan"]
EQUIPEMENTS = ["parking", "ascenseur", "piscine", "climatisation", "terrasse", "balcon", "concierge", "cuisine_equipee",
               "chauffage", "jardin", "securite"]
MIN_ANNONCES = 300  # en dessous, l'évaluation n'a pas de sens

# Contrat des annonces marocaines : aucune donnée personnelle (ni nom, ni téléphone, ni lien vers l'annonceur).
SCHEMA = pa.DataFrameSchema({
    "loyer_mad": pa.Column(float, pa.Check.in_range(500, 100_000)),
    "surface_m2": pa.Column(float, pa.Check.in_range(15, 1_000)),
    "chambres": pa.Column(int, pa.Check.in_range(0, 10)),
    "salles_de_bain": pa.Column(int, pa.Check.in_range(0, 6)),
    "ville": pa.Column(str, pa.Check.isin(VILLES)),
    "quartier": pa.Column(str, pa.Check.str_length(2, 80)),
    "latitude": pa.Column(float, pa.Check.in_range(27.0, 36.0)),
    "longitude": pa.Column(float, pa.Check.in_range(-13.5, -1.0)),
    "meuble": pa.Column(bool),
    "etage": pa.Column(float, pa.Check.in_range(0, 40), nullable=True),
    "equipements": pa.Column(str, nullable=True),
    "date_annonce": pa.Column("datetime64[ns]"),
    "source": pa.Column(str, pa.Check.isin(["releve_manuel", "partenaire", "agence"])),
}, strict=True, coerce=True, unique=["ville", "quartier", "surface_m2", "loyer_mad", "date_annonce"])

NUMERIQUES = ["surface_m2", "chambres", "salles_de_bain", "latitude", "longitude", "etage", "meuble", "mois",
              "n_equipements"] + [f"eq_{e}" for e in EQUIPEMENTS]
CATEGORIELLES = ["ville"]


def features(df):
    out = df[["surface_m2", "chambres", "salles_de_bain", "latitude", "longitude", "etage"]].astype(float)
    out["meuble"] = df["meuble"].astype(float)
    out["mois"] = df["date_annonce"].dt.month.astype(float)
    tokens = df["equipements"].fillna("").str.lower().str.split(",").apply(lambda t: {x.strip() for x in t if x.strip()})
    out["n_equipements"] = tokens.apply(len).astype(float)
    for e in EQUIPEMENTS:
        out[f"eq_{e}"] = tokens.apply(lambda t, e=e: float(e in t))
    out["ville"] = df["ville"].astype(str)
    return out[NUMERIQUES + CATEGORIELLES]


def modele(seed=0):
    prep = ColumnTransformer([("num", "passthrough", NUMERIQUES),
                              ("cat", OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1), CATEGORIELLES)])
    reg = HistGradientBoostingRegressor(max_iter=600, learning_rate=0.05, max_leaf_nodes=31, min_samples_leaf=10,
                                        l2_regularization=1.0, categorical_features=[len(NUMERIQUES)], random_state=seed)
    return Pipeline([("prep", prep), ("reg", reg)])


class ReferenceM2:
    """Référence : prix au m² médian du quartier (≥ 10 annonces), sinon de la ville, sinon national."""

    def fit(self, df, min_rows=10):
        rate = df["loyer_mad"] / df["surface_m2"]
        g = rate.groupby([df["ville"], df["quartier"]])
        self.quartier = g.median()[g.size() >= min_rows].to_dict()
        self.ville = rate.groupby(df["ville"]).median().to_dict()
        self.national = float(rate.median())
        return self

    def predict(self, df):
        r = [self.quartier.get((v, q), self.ville.get(v, self.national)) for v, q in zip(df["ville"], df["quartier"], strict=True)]
        return np.asarray(r) * df["surface_m2"].to_numpy()


def evaluer(df, seed=0):
    df = SCHEMA.validate(df).sort_values("date_annonce").reset_index(drop=True)
    if len(df) < MIN_ANNONCES:
        raise ValueError(f"{len(df)} annonces valides : il en faut au moins {MIN_ANNONCES} pour évaluer")
    # Découpage temporel 60 / 20 / 20 : on prédit des annonces plus récentes que celles apprises.
    n = len(df)
    train, cal, test = df.iloc[: int(.6 * n)], df.iloc[int(.6 * n): int(.8 * n)], df.iloc[int(.8 * n):]
    pipe = modele(seed).fit(features(train), np.log(train["loyer_mad"]))
    q = float(np.quantile(np.abs(np.log(cal["loyer_mad"]) - pipe.predict(features(cal))), 0.8))
    pred = np.exp(pipe.predict(features(test)))
    ref = ReferenceM2().fit(pd.concat([train, cal])).predict(test)
    y = test["loyer_mad"].to_numpy()
    mae, mae_ref = float(np.mean(np.abs(pred - y))), float(np.mean(np.abs(ref - y)))
    return {
        "annonces": n, "villes": int(df["ville"].nunique()), "quartiers": int(df["quartier"].nunique()),
        "periode": [str(df["date_annonce"].min().date()), str(df["date_annonce"].max().date())],
        "split": {"train": len(train), "calibration": len(cal), "test": len(test)},
        "mae_mad": round(mae, 1), "mae_reference_mad": round(mae_ref, 1), "ratio_mae": round(mae / mae_ref, 3),
        "mape_pct": round(float(np.mean(np.abs(pred - y) / y) * 100), 1),
        "conformal_q": round(q, 4),
        "couverture_80": round(float(np.mean((y >= pred * np.exp(-q)) & (y <= pred * np.exp(q)))), 3),
        "objectifs": {"ratio_mae_max": 0.80, "couverture": [0.75, 0.85]},
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--csv", default=str(BASE / "data/maroc/annonces.csv"))
    p.add_argument("--out", default=str(BASE / "reports/maroc_evaluation.json"))
    a = p.parse_args()
    report = evaluer(pd.read_csv(a.csv, parse_dates=["date_annonce"]))
    Path(a.out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
