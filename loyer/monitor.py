"""Surveillance des données : dérive Evidently entre l'apprentissage et les saisies récentes.

Sans argument, simule une dérive (surfaces +35 %, glissement vers les grandes villes) pour la démonstration.
Avec --current <csv>, compare les estimations réelles exportées de la base.
La dérive des entrées n'est pas une preuve de baisse de qualité : seule la MAE sur loyers réels
(/api/v1/analytics/feedback) mesure la qualité en production.
"""
import argparse

import pandas as pd
from evidently import Report
from evidently.presets import DataDriftPreset
from scipy.stats import ks_2samp

from .common import BASE, CLEAN_CSV, config, save_json
from .model import split_frame

COLS = ["square_feet", "bedrooms", "bathrooms", "latitude", "longitude"]


def main(current=None):
    cfg = config()
    train, *_, test = split_frame(pd.read_csv(CLEAN_CSV), cfg["seed"])
    reference = train[COLS].sample(n=5000, random_state=1)
    if current:
        observed, simulated = pd.read_csv(current)[COLS].dropna(), False
    else:
        observed = test[COLS].sample(n=2000, random_state=7).copy()
        observed["square_feet"] *= 1.35
        simulated = True
    if len(observed) < 50:
        raise ValueError("Au moins 50 observations récentes sont nécessaires")
    snapshot = Report([DataDriftPreset()]).run(current_data=observed, reference_data=reference)
    (BASE / "reports").mkdir(exist_ok=True)
    snapshot.save_html(str(BASE / "reports/drift.html"))
    pvalues = {c: float(ks_2samp(reference[c], observed[c]).pvalue) for c in COLS}
    threshold = 0.01 / len(COLS)  # correction de Bonferroni
    report = {"simulated": simulated, "ks_pvalues": pvalues, "threshold": threshold,
              "drifted": [c for c, p in pvalues.items() if p < threshold],
              "alert": bool(any(p < threshold for p in pvalues.values())), "performance_known": False}
    save_json(BASE / "reports/drift.json", report)
    print(report)
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--current")
    main(p.parse_args().current)
