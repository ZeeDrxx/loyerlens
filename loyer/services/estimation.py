"""Service d'estimation : modèle champion, fourchette conforme, SHAP, comparables, niveau de fiabilité.

Sans état et sans base : il se réplique (`docker compose up --scale estimation=3`) et se redéploie seul
quand un nouveau modèle est promu.
"""
import json
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

import joblib
from fastapi import Depends, FastAPI
from prometheus_client import Counter, Histogram

from ..common import BASE
from .common import Principal, instrument, principal, secret
from .schemas import EstimationIn

BUNDLE = Path(os.getenv("MODEL_PATH", str(BASE / "artifacts/champion.joblib")))
REPORTS = Path(os.getenv("REPORTS_DIR", str(BASE / "reports")))

ESTIMATIONS = Counter("loyer_estimations_total", "Estimations réussies", ["fiabilite"])
LATENCY = Histogram("loyer_estimation_seconds", "Latence d'une estimation (modèle + SHAP + comparables)",
                    buckets=(.01, .025, .05, .1, .2, .3, .5, 1, 2))
PREDICTED = Histogram("loyer_predicted_rent_usd", "Distribution des loyers estimés",
                      buckets=(500, 750, 1000, 1250, 1500, 2000, 2500, 3000, 4000, 6000))
STATE = {}


@asynccontextmanager
async def lifespan(app):
    secret()
    STATE["estimator"] = joblib.load(BUNDLE)  # bundle construit par notre pipeline, figé dans l'image
    manifest = BUNDLE.parent / "manifest.json"
    STATE["version"] = str(json.loads(manifest.read_text()).get("version")) if manifest.exists() else "dev"
    evaluation = REPORTS / "evaluation.json"
    STATE["evaluation"] = json.loads(evaluation.read_text(encoding="utf-8")) if evaluation.exists() else {}
    STATE["estimator"].explainer()  # préchauffe SHAP pour la première requête
    yield


app = FastAPI(title="LoyerLens · service estimation", version="2.0.0", lifespan=lifespan,
              docs_url="/docs/estimation", openapi_url="/docs/estimation/openapi.json", redoc_url=None,
              description="Estimation d'un loyer. Données : UCI Apartment for Rent Classified (CC BY 4.0).")
instrument(app, "estimation", ready=lambda: {"model_version": STATE.get("version")})


@app.post("/api/v1/estimate", tags=["estimation"])
def estimate(body: EstimationIn, _: Principal = Depends(principal)):
    started = time.perf_counter()
    payload = body.to_payload(time.time())
    result = STATE["estimator"].estimate(payload)
    elapsed = time.perf_counter() - started
    ESTIMATIONS.labels(result["fiabilite"]).inc()
    LATENCY.observe(elapsed)
    PREDICTED.observe(result["loyer_estime"])
    return result | {"model_version": STATE["version"], "latency_ms": round(elapsed * 1000, 2),
                     "zone": f"{payload['cityname']}, {payload['state']}", "state": payload["state"]}


@app.get("/api/v1/model", tags=["estimation"])
def model_info(_: Principal = Depends(principal)):
    est, ev = STATE["estimator"], STATE["evaluation"]
    return {"version": STATE["version"], "algorithme": est.metadata.get("algorithm"),
            "run_id": est.metadata.get("run_id"), "donnees_sha256": est.metadata.get("data_sha256"),
            "mae_test": ev.get("model", {}).get("mae"), "mae_reference": ev.get("baseline", {}).get("mae"),
            "couverture_intervalle_80": ev.get("coverage_80"),
            "source": "UCI Apartment for Rent Classified, DOI 10.24432/C5X623, CC BY 4.0"}


@app.get("/internal/evaluation", include_in_schema=False)
def evaluation():
    """Évaluation hors ligne du modèle servi, lue par le service historique."""
    return STATE["evaluation"]
