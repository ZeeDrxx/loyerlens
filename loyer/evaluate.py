"""Étape « evaluate » : ouverture unique du jeu de test pour le candidat retenu.

Produit les KPI du cadrage, l'erreur par zone, la revue des 20 pires erreurs,
des figures, puis pose le tag `quality_gate` sur la version MLflow.
"""
import json

import joblib
import matplotlib
import mlflow
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, median_absolute_error, r2_score, root_mean_squared_error

from .common import BASE, CLEAN_CSV, MODEL_NAME, config, save_json, tracking_uri
from .data import zone_of
from .model import split_frame

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

REPORTS = BASE / "reports"
FIGS = REPORTS / "figures"


def metrics(y, p):
    return {"mae": float(mean_absolute_error(y, p)), "medae": float(median_absolute_error(y, p)),
            "rmse": float(root_mean_squared_error(y, p)), "mape": float(np.mean(np.abs(p - y) / y) * 100),
            "r2": float(r2_score(y, p))}


def zone_table(test, key, min_rows):
    frame = pd.DataFrame({"zone": key, "err_model": (test["pred"] - test["price"]).abs(),
                          "err_base": (test["base"] - test["price"]).abs(), "price": test["price"]})
    agg = frame.groupby("zone").agg(n=("price", "size"), loyer_median=("price", "median"),
                                    mae_modele=("err_model", "mean"), mae_reference=("err_base", "mean"))
    agg = agg[agg["n"] >= min_rows].copy()
    agg["ratio"] = agg["mae_modele"] / agg["mae_reference"]
    return agg.sort_values("n", ascending=False)


def figures(test, states):
    FIGS.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(5.5, 5))
    ax.scatter(test["price"], test["pred"], s=3, alpha=0.25, color="#1f6feb")
    lim = [200, 6000]
    ax.plot(lim, lim, color="#d1242f", lw=1)
    ax.set(xscale="log", yscale="log", xlim=lim, ylim=lim, xlabel="Loyer réel ($)", ylabel="Loyer estimé ($)",
           title="Estimé vs réel (jeu de test)")
    fig.tight_layout(); fig.savefig(FIGS / "pred_vs_reel.png", dpi=150); plt.close(fig)

    top = states.sort_values("n", ascending=False).head(20).sort_values("mae_modele")
    fig, ax = plt.subplots(figsize=(7, 5))
    y = np.arange(len(top))
    ax.barh(y - 0.2, top["mae_reference"], height=0.4, label="Référence prix/pi²", color="#bbbbbb")
    ax.barh(y + 0.2, top["mae_modele"], height=0.4, label="Modèle", color="#1f6feb")
    ax.set_yticks(y, top.index); ax.set_xlabel("MAE ($)"); ax.legend(); ax.set_title("MAE par État (20 plus fournis)")
    fig.tight_layout(); fig.savefig(FIGS / "mae_par_etat.png", dpi=150); plt.close(fig)

    fig, ax = plt.subplots(figsize=(6, 4))
    ax.hist(np.log(test["pred"] / test["price"]), bins=80, color="#1f6feb")
    ax.set(xlabel="log(estimé / réel)", ylabel="Annonces", title="Distribution des résidus (log)")
    fig.tight_layout(); fig.savefig(FIGS / "residus.png", dpi=150); plt.close(fig)

    levels = test.groupby("fiabilite").apply(
        lambda g: pd.Series({"mae": (g["pred"] - g["price"]).abs().mean(), "n": len(g)}), include_groups=False)
    fig, ax = plt.subplots(figsize=(5, 3.5))
    order = [lv for lv in ["fiable", "prudence", "hors domaine"] if lv in levels.index]
    ax.bar(order, levels.loc[order, "mae"], color=["#1a7f37", "#bf8700", "#d1242f"][:len(order)])
    for i, lv in enumerate(order):
        ax.text(i, levels.loc[lv, "mae"], f"n={int(levels.loc[lv, 'n'])}", ha="center", va="bottom", fontsize=8)
    ax.set(ylabel="MAE ($)", title="Erreur selon le niveau de fiabilité")
    fig.tight_layout(); fig.savefig(FIGS / "mae_par_fiabilite.png", dpi=150); plt.close(fig)


def main():
    cfg = config()
    kpi = cfg["kpi"]
    candidate = json.loads((REPORTS / "candidate.json").read_text(encoding="utf-8"))
    est = joblib.load(BASE / "artifacts/candidate.joblib")
    df = pd.read_csv(CLEAN_CSV)
    *_, test = split_frame(df, cfg["seed"])
    test = test.copy()
    pred, low, high = est.predict_frame(test)
    test["pred"], test["low"], test["high"] = pred, low, high
    test["base"] = est.baseline.predict(test)
    assessed = est.ood.assess(test)
    test["fiabilite"] = [a["level"] for a in assessed]

    model_m, base_m = metrics(test["price"], test["pred"]), metrics(test["price"], test["base"])
    coverage = float(((test["price"] >= test["low"]) & (test["price"] <= test["high"])).mean())
    cities = zone_table(test, zone_of(test), cfg["min_zone_rows"])
    states = zone_table(test, test["state"], cfg["min_zone_rows"])
    flagged = test["fiabilite"] != "fiable"
    err = (test["pred"] - test["price"]).abs()
    flagged_ratio = float(err[flagged].mean() / err[~flagged].mean()) if flagged.any() else float("nan")

    test["erreur_abs"] = err
    test["erreur_pct"] = (err / test["price"] * 100).round(1)
    worst = test.nlargest(20, "erreur_abs")[["id", "cityname", "state", "square_feet", "bedrooms", "bathrooms",
                                            "price", "pred", "base", "erreur_abs", "erreur_pct", "fiabilite"]]

    checks = {
        "mae_vs_reference": model_m["mae"] <= kpi["max_mae_ratio_vs_baseline"] * base_m["mae"],
        "aucune_ville_pire_que_reference": bool((cities["ratio"] <= 1).all()),
        "couverture_intervalle": kpi["coverage_min"] <= coverage <= kpi["coverage_max"],
        "signalement_utile": flagged_ratio >= kpi["min_flagged_mae_ratio"],
    }
    passed = checks["mae_vs_reference"] and checks["couverture_intervalle"]
    report = {
        "version": candidate["version"], "algorithm": candidate["algorithm"], "test_rows": len(test),
        "model": model_m, "baseline": base_m, "mae_ratio": model_m["mae"] / base_m["mae"],
        "coverage_80": coverage, "interval_width_median": float((test["high"] - test["low"]).median()),
        "reliability_counts": test["fiabilite"].value_counts().to_dict(),
        "mae_by_reliability": test.groupby("fiabilite")["erreur_abs"].mean().round(1).to_dict(),
        "flagged_mae_ratio": flagged_ratio,
        "cities_evaluated": len(cities), "cities_worse_than_reference": int((cities["ratio"] > 1).sum()),
        "states_evaluated": len(states), "states_worse_than_reference": int((states["ratio"] > 1).sum()),
        "checks": checks, "quality_gate": "passed" if passed else "failed",
    }
    REPORTS.mkdir(exist_ok=True)
    cities.round(2).to_csv(REPORTS / "erreur_par_ville.csv")
    states.round(2).to_csv(REPORTS / "erreur_par_etat.csv")
    worst.round(0).to_csv(REPORTS / "pires_erreurs.csv", index=False)
    save_json(REPORTS / "evaluation.json", report)
    figures(test, states)

    mlflow.set_tracking_uri(tracking_uri())
    with mlflow.start_run(run_id=candidate["run_id"]):
        mlflow.log_metrics({f"test_{k}": v for k, v in model_m.items()})
        mlflow.log_metrics({"test_baseline_mae": base_m["mae"], "test_coverage_80": coverage,
                            "test_flagged_mae_ratio": flagged_ratio})
        mlflow.log_artifacts(str(REPORTS), artifact_path="evaluation")
        mlflow.set_tag("quality_gate", report["quality_gate"])
    mlflow.MlflowClient().set_model_version_tag(MODEL_NAME, candidate["version"], "quality_gate", report["quality_gate"])
    print(json.dumps(report, indent=2, ensure_ascii=False))
    if not passed:
        raise RuntimeError("Candidat refusé par le contrôle qualité ; champion inchangé")
    return report


if __name__ == "__main__":
    main()
