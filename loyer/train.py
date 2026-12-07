"""Étape « train » : comparaison sur validation, calibration conforme, candidat enregistré dans MLflow.

Le jeu de test n'est jamais utilisé ici : il est réservé à l'étape « evaluate ».
"""
import json
import platform

import joblib
import mlflow
import mlflow.sklearn
import numpy as np
from sklearn.metrics import mean_absolute_error

from .common import BASE, CLEAN_CSV, MODEL_NAME, config, digest, save_json, tracking_uri
from .data import build_features
from .model import Comparables, OODDetector, PpsfBaseline, RentEstimator, candidates, split_frame

import pandas as pd


def main():
    cfg = config()
    df = pd.read_csv(CLEAN_CSV)
    train, val, cal, test = split_frame(df, cfg["seed"])
    X_train, y_train = build_features(train), np.log(train["price"])
    X_val = build_features(val)

    baseline = PpsfBaseline(cfg["min_zone_rows"]).fit(train)
    baseline_mae = mean_absolute_error(val["price"], baseline.predict(val))

    mlflow.set_tracking_uri(tracking_uri())
    mlflow.set_experiment(MODEL_NAME)
    tags = {"data_sha256": digest(CLEAN_CSV), "config_sha256": digest(BASE / "config.json"),
            "python": platform.python_version()}
    results = []
    for name, pipeline in candidates(cfg["seed"]).items():
        with mlflow.start_run(run_name=name) as run:
            pipeline.fit(X_train, y_train)
            pred = np.exp(pipeline.predict(X_val))
            mae = mean_absolute_error(val["price"], pred)
            mlflow.log_params({"algorithm": name, "seed": cfg["seed"], "train_rows": len(train),
                               "validation_rows": len(val), "target": "log(price)"})
            mlflow.set_tags(tags)
            mlflow.log_metrics({"validation_mae": mae, "baseline_validation_mae": baseline_mae,
                                "validation_mae_ratio": mae / baseline_mae})
            results.append({"algorithm": name, "validation_mae": mae, "run_id": run.info.run_id,
                            "pipeline": pipeline})
            print(f"{name:24s} MAE validation = {mae:8.1f} $  (référence {baseline_mae:.1f} $)")

    # Le moteur d'explication (SHAP TreeExplainer) exige un modèle à arbres : la ridge reste une référence.
    trees = [r for r in results if r["algorithm"] != "ridge"]
    best = min(trees, key=lambda r: r["validation_mae"])

    # Calibration conforme « split » sur un jeu jamais vu à l'entraînement.
    resid = np.abs(np.log(cal["price"]) - best["pipeline"].predict(build_features(cal)))
    n = len(resid)
    level = min(1.0, np.ceil((n + 1) * cfg["interval_coverage"]) / n)
    conformal_q = float(np.quantile(resid, level, method="higher"))

    ood = OODDetector.fit(train, cal, cfg["min_zone_rows"], cfg["seed"])
    estimator = RentEstimator(best["pipeline"], conformal_q, Comparables(train, cfg["n_comparables"]), ood,
                              baseline, {"algorithm": best["algorithm"], "run_id": best["run_id"],
                                         "data_sha256": tags["data_sha256"],
                                         "train_rows": len(train)})
    (BASE / "artifacts").mkdir(exist_ok=True)
    joblib.dump(estimator, BASE / "artifacts/candidate.joblib", compress=3)

    with mlflow.start_run(run_id=best["run_id"]):
        mlflow.log_metric("conformal_log_q", conformal_q)
        mlflow.log_artifact(str(BASE / "artifacts/candidate.joblib"), artifact_path="bundle")
        info = mlflow.sklearn.log_model(best["pipeline"], name="model", serialization_format="cloudpickle",
                                        input_example=X_train.head(2))
    version = mlflow.register_model(info.model_uri, MODEL_NAME)

    report = {"version": str(version.version), "run_id": best["run_id"], "algorithm": best["algorithm"],
              "validation": {r["algorithm"]: round(r["validation_mae"], 2) for r in results},
              "baseline_validation_mae": round(baseline_mae, 2), "conformal_log_q": conformal_q,
              "splits": {"train": len(train), "validation": len(val), "calibration": len(cal), "test": len(test)},
              "data_sha256": tags["data_sha256"]}
    save_json(BASE / "reports/candidate.json", report)
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    main()
