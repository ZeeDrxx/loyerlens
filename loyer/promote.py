"""Promotion explicite : seule une version `quality_gate=passed` devient champion.

Le bundle est exporté dans artifacts/champion.joblib puis figé dans l'image Docker.
"""
import argparse
import os
import shutil
import tempfile

import mlflow

from .common import BASE, MODEL_NAME, save_json, tracking_uri


def main(version):
    mlflow.set_tracking_uri(tracking_uri())
    client = mlflow.MlflowClient()
    mv = client.get_model_version(MODEL_NAME, str(version))
    if mv.tags.get("quality_gate") != "passed":
        raise ValueError(f"La version {version} n'a pas passé le contrôle qualité")
    target = BASE / "artifacts"
    target.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        local = mlflow.artifacts.download_artifacts(run_id=mv.run_id, artifact_path="bundle/candidate.joblib", dst_path=tmp)
        shutil.copy(local, target / "champion.tmp")
    os.replace(target / "champion.tmp", target / "champion.joblib")
    old = client.get_registered_model(MODEL_NAME).aliases.get("champion")
    if old and old != str(version):
        client.set_registered_model_alias(MODEL_NAME, "previous", old)
    client.set_registered_model_alias(MODEL_NAME, "champion", str(version))
    save_json(target / "manifest.json", {"model_name": MODEL_NAME, "version": str(version),
                                         "run_id": mv.run_id, "previous": old})
    print(f"Champion = version {version}. Reconstruire l'image pour déployer.")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--version", required=True)
    main(p.parse_args().version)
