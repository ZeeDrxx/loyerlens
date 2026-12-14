"""Pilote Maroc : contrat et chaîne d'évaluation, testés sur un jeu SYNTHÉTIQUE (aucune vraie annonce)."""
import numpy as np
import pandas as pd
import pandera.errors
import pytest

from loyer.maroc import MIN_ANNONCES, SCHEMA, evaluer

QUARTIERS = {"Casablanca": [("Maarif", 33.585, -7.632, 95), ("Sidi Maarouf", 33.535, -7.645, 70)],
             "Rabat": [("Agdal", 33.996, -6.850, 90), ("Hay Riad", 33.960, -6.870, 85)],
             "Marrakech": [("Guéliz", 31.636, -8.010, 80), ("Massira", 31.610, -8.060, 45)]}


def synthetique(n=600, seed=1):
    rng = np.random.default_rng(seed)
    lignes = []
    for i in range(n):
        ville = list(QUARTIERS)[i % 3]
        quartier, lat, lon, m2 = QUARTIERS[ville][rng.integers(2)]
        surface = float(rng.uniform(40, 180))
        meuble = bool(rng.random() < .3)
        eq = ",".join(rng.choice(["parking", "ascenseur", "piscine", "terrasse"], rng.integers(0, 3), replace=False))
        loyer = m2 * surface * (1.25 if meuble else 1) * (1.15 if "piscine" in eq else 1) * np.exp(rng.normal(0, .1))
        lignes.append({"loyer_mad": round(loyer), "surface_m2": round(surface), "chambres": int(surface // 45),
                       "salles_de_bain": 1 + int(surface > 110), "ville": ville, "quartier": quartier,
                       "latitude": lat + rng.normal(0, .005), "longitude": lon + rng.normal(0, .005), "meuble": meuble,
                       "etage": float(rng.integers(0, 8)), "equipements": eq,
                       "date_annonce": pd.Timestamp("2026-01-01") + pd.Timedelta(days=int(i // 3)), "source": "releve_manuel"})
    return pd.DataFrame(lignes)


def test_contract_rejects_personal_data_and_bad_values():
    df = synthetique(20)
    with pytest.raises((pandera.errors.SchemaError, pandera.errors.SchemaErrors)):
        SCHEMA.validate(df.assign(telephone="0600000000"))
    with pytest.raises((pandera.errors.SchemaError, pandera.errors.SchemaErrors)):
        SCHEMA.validate(df.assign(ville="Paris"))


def test_refuses_too_small_dataset():
    with pytest.raises(ValueError, match=str(MIN_ANNONCES)):
        evaluer(synthetique(200))


def test_pipeline_beats_reference_and_is_calibrated_on_synthetic_data():
    r = evaluer(synthetique())
    assert r["ratio_mae"] < 1 and 0.6 < r["couverture_80"] <= 1
