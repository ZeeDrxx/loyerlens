"""API LoyerLens : estimation authentifiée, historique, retours, analyses et métriques."""
import json
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

import joblib
import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..common import BASE
from . import db as dbm
from .db import Estimation, Feedback, User, get_db
from .schemas import EstimationIn, EstimationOut, FeedbackIn, Login, Register, RoleIn, Token
from .security import TOKEN_MINUTES, create_token, current_user, hash_password, require, secret, verify_password

BUNDLE = Path(os.getenv("MODEL_PATH", str(BASE / "artifacts/champion.joblib")))
MANIFEST = BUNDLE.parent / "manifest.json"
REPORTS = Path(os.getenv("REPORTS_DIR", str(BASE / "reports")))

ESTIMATIONS = Counter("loyer_estimations_total", "Estimations réussies", ["fiabilite"])
LATENCY = Histogram("loyer_estimation_seconds", "Latence d'une estimation (modèle + SHAP + comparables)",
                    buckets=(.01, .025, .05, .1, .2, .3, .5, 1, 2))
ERRORS = Counter("loyer_errors_total", "Réponses HTTP en erreur", ["status"])
REQUESTS = Counter("loyer_http_requests_total", "Requêtes HTTP", ["method", "route", "status"])
REQ_SECONDS = Histogram("loyer_http_request_seconds", "Durée des requêtes HTTP", ["route"],
                        buckets=(.005, .01, .025, .05, .1, .2, .3, .5, 1, 2))
PREDICTED = Histogram("loyer_predicted_rent_usd", "Distribution des loyers estimés",
                      buckets=(500, 750, 1000, 1250, 1500, 2000, 2500, 3000, 4000, 6000))
FEEDBACKS = Counter("loyer_feedback_total", "Loyers réels reçus (labels différés)")
FEEDBACK_ERR = Histogram("loyer_feedback_abs_pct_error", "Erreur absolue en % sur les labels reçus",
                         buckets=(2, 5, 10, 15, 20, 30, 50, 100))


def bootstrap_admin(session):
    email, password = os.getenv("ADMIN_EMAIL"), os.getenv("ADMIN_PASSWORD")
    if email and password and not session.scalar(select(User).where(User.email == email.lower())):
        session.add(User(email=email.lower(), password_hash=hash_password(password), role="admin"))
        try:
            session.commit()
        except IntegrityError:  # plusieurs workers démarrent en même temps : un seul crée l'admin
            session.rollback()


@asynccontextmanager
async def lifespan(app):
    secret()  # échoue tôt si JWT_SECRET manque
    app.state.estimator = joblib.load(BUNDLE)  # bundle construit par notre pipeline, figé dans l'image
    manifest = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {"version": "dev"}
    app.state.version = str(manifest.get("version"))
    evaluation = REPORTS / "evaluation.json"
    app.state.evaluation = json.loads(evaluation.read_text(encoding="utf-8")) if evaluation.exists() else {}
    if os.getenv("DB_AUTO_CREATE", "1") == "1":
        dbm.Base.metadata.create_all(dbm.engine)  # en production : `alembic upgrade head`
    with dbm.SessionLocal() as session:
        bootstrap_admin(session)
    app.state.estimator.explainer()  # préchauffe SHAP pour la première requête
    yield


app = FastAPI(title="LoyerLens API", version="1.0.0", lifespan=lifespan,
              description="Estimation et comparaison de loyers — sujet 14, SmartDev EMSI. "
                          "Données : UCI Apartment for Rent Classified (CC BY 4.0).")


@app.middleware("http")
async def observe(request: Request, call_next):
    started = time.perf_counter()
    response = await call_next(request)
    route = request.scope.get("route")
    path = getattr(route, "path", "inconnue")
    REQUESTS.labels(request.method, path, str(response.status_code)).inc()
    REQ_SECONDS.labels(path).observe(time.perf_counter() - started)
    if response.status_code >= 400:
        ERRORS.labels(str(response.status_code)).inc()
    return response


@app.get("/health", tags=["exploitation"])
def health():
    return {"status": "ok"}


@app.get("/ready", tags=["exploitation"])
def ready(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {"ready": True, "model_version": app.state.version}


@app.get("/metrics", include_in_schema=False)
def metrics():
    return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})


# --- Authentification ---------------------------------------------------------------------------
@app.post("/api/v1/auth/register", status_code=201, tags=["auth"])
def register(body: Register, db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "Adresse déjà utilisée")
    user = User(email=email, password_hash=hash_password(body.password))
    db.add(user)
    db.commit()
    return {"id": user.id, "email": user.email, "role": user.role}


@app.post("/api/v1/auth/login", response_model=Token, tags=["auth"])
def login(body: Login, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not verify_password(user.password_hash, body.password):
        raise HTTPException(401, "Identifiants invalides")
    return Token(access_token=create_token(user), expires_in=TOKEN_MINUTES * 60, role=user.role)


@app.get("/api/v1/me", tags=["auth"])
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    n = db.scalar(select(func.count()).select_from(Estimation).where(Estimation.user_id == user.id))
    return {"id": user.id, "email": user.email, "role": user.role, "created_at": user.created_at, "estimations": n}


@app.delete("/api/v1/me", status_code=204, tags=["auth"])
def delete_me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Droit à l'effacement : supprime le compte, ses estimations et ses retours."""
    db.delete(db.merge(user))
    db.commit()
    return Response(status_code=204)


@app.patch("/api/v1/users/{user_id}/role", tags=["auth"])
def set_role(user_id: str, body: RoleIn, _: User = Depends(require("admin")), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "Utilisateur introuvable")
    user.role = body.role
    db.commit()
    return {"id": user.id, "role": user.role}


# --- Estimations --------------------------------------------------------------------------------
def to_out(e: Estimation):
    return EstimationOut(id=e.id, created_at=e.created_at, model_version=e.model_version, zone=e.zone,
                         inputs=e.inputs, loyer_estime=e.loyer_estime, intervalle_80=[e.borne_basse, e.borne_haute],
                         fiabilite=e.fiabilite, details=e.details,
                         loyer_reel=e.feedback.loyer_reel if e.feedback else None)


@app.post("/api/v1/estimations", status_code=201, response_model=EstimationOut, tags=["estimations"])
def create_estimation(body: EstimationIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    started = time.perf_counter()
    payload = body.to_payload(time.time())
    result = app.state.estimator.estimate(payload)
    elapsed = time.perf_counter() - started
    e = Estimation(user_id=user.id, model_version=app.state.version, zone=f"{payload['cityname']}, {payload['state']}",
                   state=payload["state"], inputs=body.model_dump(), loyer_estime=result["loyer_estime"],
                   borne_basse=result["intervalle_80"][0], borne_haute=result["intervalle_80"][1],
                   fiabilite=result["fiabilite"], latency_ms=round(elapsed * 1000, 2),
                   details={k: result[k] for k in ["raisons", "explication", "comparables", "reference_prix_m2"]})
    db.add(e)
    db.commit()
    ESTIMATIONS.labels(result["fiabilite"]).inc()
    LATENCY.observe(elapsed)
    PREDICTED.observe(result["loyer_estime"])
    return to_out(e)


def owned(estimation_id, user, db):
    e = db.get(Estimation, estimation_id)
    if e is None or (e.user_id != user.id and user.role == "utilisateur"):
        raise HTTPException(404, "Estimation introuvable")
    return e


@app.get("/api/v1/estimations", response_model=list[EstimationOut], tags=["estimations"])
def list_estimations(limit: int = Query(50, ge=1, le=500), all_users: bool = False,
                     user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(Estimation).order_by(Estimation.created_at.desc()).limit(limit)
    if not (all_users and user.role in ("analyste", "admin")):
        q = q.where(Estimation.user_id == user.id)
    return [to_out(e) for e in db.scalars(q)]


@app.get("/api/v1/estimations/{estimation_id}", response_model=EstimationOut, tags=["estimations"])
def get_estimation(estimation_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return to_out(owned(estimation_id, user, db))


@app.post("/api/v1/estimations/{estimation_id}/feedback", status_code=201, tags=["estimations"])
def add_feedback(estimation_id: str, body: FeedbackIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    e = owned(estimation_id, user, db)
    if e.feedback is not None:
        raise HTTPException(409, "Un loyer réel est déjà enregistré pour cette estimation")
    db.add(Feedback(estimation_id=e.id, loyer_reel=body.loyer_reel, commentaire=body.commentaire))
    db.commit()
    FEEDBACKS.inc()
    FEEDBACK_ERR.observe(abs(e.loyer_estime - body.loyer_reel) / body.loyer_reel * 100)
    return {"estimation_id": e.id, "loyer_reel": body.loyer_reel,
            "erreur_abs": round(abs(e.loyer_estime - body.loyer_reel), 2)}


# --- Analyses (analyste / admin) ----------------------------------------------------------------
def feedback_frame(db):
    rows = db.execute(select(Estimation.model_version, Estimation.zone, Estimation.state, Estimation.fiabilite,
                             Estimation.loyer_estime, Estimation.borne_basse, Estimation.borne_haute,
                             Feedback.loyer_reel).join(Feedback, isouter=True)).all()
    return pd.DataFrame(rows, columns=["model_version", "zone", "state", "fiabilite", "pred", "low", "high", "reel"])


@app.get("/api/v1/analytics/feedback", tags=["analyses"])
def analytics_feedback(_: User = Depends(require("analyste", "admin")), db: Session = Depends(get_db)):
    """Vraie qualité en production : seulement là où le loyer réel est connu (labels différés)."""
    df = feedback_frame(db)
    out = []
    for version, g in df.groupby("model_version"):
        known = g.dropna(subset=["reel"])
        item = {"model_version": version, "estimations": len(g), "labels": len(known),
                "couverture_labels": round(len(known) / len(g), 3) if len(g) else 0}
        if len(known):
            err = (known["pred"] - known["reel"]).abs()
            item |= {"mae": round(float(err.mean()), 1), "mape": round(float((err / known["reel"]).mean() * 100), 1),
                     "couverture_intervalle": round(float(((known["reel"] >= known["low"]) & (known["reel"] <= known["high"])).mean()), 3)}
        out.append(item)
    return {"par_version": out, "evaluation_hors_ligne": app.state.evaluation.get("model", {})}


@app.get("/api/v1/analytics/zones", tags=["analyses"])
def analytics_zones(_: User = Depends(require("analyste", "admin")), db: Session = Depends(get_db)):
    offline = REPORTS / "erreur_par_etat.csv"
    offline_rows = pd.read_csv(offline).round(1).to_dict("records") if offline.exists() else []
    df = feedback_frame(db)
    online = []
    for zone, g in df.groupby("zone"):
        known = g.dropna(subset=["reel"])
        online.append({"zone": zone, "estimations": len(g), "labels": len(known),
                       "mae": round(float((known["pred"] - known["reel"]).abs().mean()), 1) if len(known) else None,
                       "part_signalee": round(float((g["fiabilite"] != "fiable").mean()), 3)})
    online.sort(key=lambda r: r["estimations"], reverse=True)
    return {"hors_ligne_par_etat": offline_rows, "en_ligne_par_zone": online}


@app.get("/api/v1/model", tags=["exploitation"])
def model_info(_: User = Depends(current_user)):
    est = app.state.estimator
    ev = app.state.evaluation
    return {"version": app.state.version, "algorithme": est.metadata.get("algorithm"),
            "run_id": est.metadata.get("run_id"), "donnees_sha256": est.metadata.get("data_sha256"),
            "mae_test": ev.get("model", {}).get("mae"), "mae_reference": ev.get("baseline", {}).get("mae"),
            "couverture_intervalle_80": ev.get("coverage_80"),
            "source": "UCI Apartment for Rent Classified, DOI 10.24432/C5X623, CC BY 4.0"}
