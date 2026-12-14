"""Service historique : enregistre les estimations, les loyers réels, et calcule la qualité réelle.

Base propre : loyerlens_history (tables estimations, feedback). Il appelle le service d'estimation
avec le jeton de l'utilisateur, puis enregistre le résultat avec la version du modèle qui l'a produit.
"""
import os
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pandas as pd
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import Response
from prometheus_client import Counter, Histogram
from sqlalchemy import JSON, Float, ForeignKey, String, delete, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from ..common import BASE
from .common import (Peers, Principal, ensure_database, instrument, internal_token, make_engine, principal,
                     require, require_internal, secret, upstream_error)
from .schemas import EstimationIn, EstimationOut, FeedbackIn

DATABASE_URL = os.getenv("HISTORY_DATABASE_URL", "sqlite:///./.state/history.db")
REPORTS = Path(os.getenv("REPORTS_DIR", str(BASE / "reports")))
FEEDBACKS = Counter("loyer_feedback_total", "Loyers réels reçus (labels différés)")
FEEDBACK_ERR = Histogram("loyer_feedback_abs_pct_error", "Erreur absolue en % sur les labels reçus",
                         buckets=(2, 5, 10, 15, 20, 30, 50, 100))


def now():
    return datetime.now(UTC)


def new_id():
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class Estimation(Base):
    __tablename__ = "estimations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(String(36), index=True)  # identifiant du service auth, sans clé étrangère
    created_at: Mapped[datetime] = mapped_column(default=now, index=True)
    model_version: Mapped[str] = mapped_column(String(20), index=True)
    zone: Mapped[str] = mapped_column(String(120), index=True)
    state: Mapped[str] = mapped_column(String(2), index=True)
    inputs: Mapped[dict] = mapped_column(JSON)
    loyer_estime: Mapped[float] = mapped_column(Float)
    borne_basse: Mapped[float] = mapped_column(Float)
    borne_haute: Mapped[float] = mapped_column(Float)
    fiabilite: Mapped[str] = mapped_column(String(20))
    details: Mapped[dict] = mapped_column(JSON)
    latency_ms: Mapped[float] = mapped_column(Float)
    feedback: Mapped["Feedback | None"] = relationship(back_populates="estimation", cascade="all, delete-orphan",
                                                       uselist=False)


class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    estimation_id: Mapped[str] = mapped_column(ForeignKey("estimations.id", ondelete="CASCADE"), unique=True)
    loyer_reel: Mapped[float] = mapped_column(Float)
    commentaire: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=now)
    estimation: Mapped[Estimation] = relationship(back_populates="feedback")


engine = make_engine(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db():
    with SessionLocal() as db:
        yield db


@asynccontextmanager
async def lifespan(app):
    secret(), internal_token()
    ensure_database(DATABASE_URL)
    if os.getenv("DB_AUTO_CREATE", "1") == "1":
        Base.metadata.create_all(engine)  # en production : `alembic -n history upgrade head`
    yield


app = FastAPI(title="LoyerLens · service historique", version="2.0.0", lifespan=lifespan,
              docs_url="/docs/history", openapi_url="/docs/history/openapi.json", redoc_url=None,
              description="Historique des estimations, loyers réels et analyses de qualité.")
instrument(app, "history")


def to_out(e: Estimation):
    return EstimationOut(id=e.id, created_at=e.created_at, model_version=e.model_version, zone=e.zone,
                         inputs=e.inputs, loyer_estime=e.loyer_estime, intervalle_80=[e.borne_basse, e.borne_haute],
                         fiabilite=e.fiabilite, details=e.details,
                         loyer_reel=e.feedback.loyer_reel if e.feedback else None)


@app.post("/api/v1/estimations", status_code=201, response_model=EstimationOut, tags=["estimations"])
def create_estimation(body: EstimationIn, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    try:
        r = Peers.get("estimation").post("/api/v1/estimate", json=body.model_dump(),
                                         headers={"Authorization": f"Bearer {p.token}"})
    except httpx.HTTPError as exc:
        raise upstream_error(exc) from None
    if r.status_code != 200:
        raise HTTPException(r.status_code if r.status_code < 500 else 503, r.json().get("detail", "Erreur d'estimation"))
    res = r.json()
    e = Estimation(user_id=p.id, model_version=res["model_version"], zone=res["zone"], state=res["state"],
                   inputs=body.model_dump(), loyer_estime=res["loyer_estime"], borne_basse=res["intervalle_80"][0],
                   borne_haute=res["intervalle_80"][1], fiabilite=res["fiabilite"], latency_ms=res["latency_ms"],
                   details={k: res[k] for k in ["raisons", "explication", "comparables", "reference_prix_m2"]})
    db.add(e)
    db.commit()
    return to_out(e)


def owned(estimation_id, p: Principal, db):
    e = db.get(Estimation, estimation_id)
    if e is None or (e.user_id != p.id and p.role == "utilisateur"):
        raise HTTPException(404, "Estimation introuvable")
    return e


@app.get("/api/v1/estimations", response_model=list[EstimationOut], tags=["estimations"])
def list_estimations(limit: int = Query(50, ge=1, le=500), all_users: bool = False,
                     p: Principal = Depends(principal), db: Session = Depends(get_db)):
    q = select(Estimation).order_by(Estimation.created_at.desc()).limit(limit)
    if not (all_users and p.role in ("analyste", "admin")):
        q = q.where(Estimation.user_id == p.id)
    return [to_out(e) for e in db.scalars(q)]


@app.get("/api/v1/estimations/{estimation_id}", response_model=EstimationOut, tags=["estimations"])
def get_estimation(estimation_id: str, p: Principal = Depends(principal), db: Session = Depends(get_db)):
    return to_out(owned(estimation_id, p, db))


@app.post("/api/v1/estimations/{estimation_id}/feedback", status_code=201, tags=["estimations"])
def add_feedback(estimation_id: str, body: FeedbackIn, p: Principal = Depends(principal),
                 db: Session = Depends(get_db)):
    e = owned(estimation_id, p, db)
    if e.feedback is not None:
        raise HTTPException(409, "Un loyer réel est déjà enregistré pour cette estimation")
    db.add(Feedback(estimation_id=e.id, loyer_reel=body.loyer_reel, commentaire=body.commentaire))
    db.commit()
    FEEDBACKS.inc()
    FEEDBACK_ERR.observe(abs(e.loyer_estime - body.loyer_reel) / body.loyer_reel * 100)
    return {"estimation_id": e.id, "loyer_reel": body.loyer_reel,
            "erreur_abs": round(abs(e.loyer_estime - body.loyer_reel), 2)}


@app.delete("/internal/users/{user_id}", status_code=204, include_in_schema=False,
            dependencies=[Depends(require_internal)])
def purge_user(user_id: str, db: Session = Depends(get_db)):
    """Appelé par le service auth quand un compte est supprimé."""
    ids = select(Estimation.id).where(Estimation.user_id == user_id)
    db.execute(delete(Feedback).where(Feedback.estimation_id.in_(ids)))
    db.execute(delete(Estimation).where(Estimation.user_id == user_id))
    db.commit()
    return Response(status_code=204)


# --- analyses (analyste / admin) -----------------------------------------------------------------
def feedback_frame(db):
    rows = db.execute(select(Estimation.model_version, Estimation.zone, Estimation.state, Estimation.fiabilite,
                             Estimation.loyer_estime, Estimation.borne_basse, Estimation.borne_haute,
                             Feedback.loyer_reel).join(Feedback, isouter=True)).all()
    return pd.DataFrame(rows, columns=["model_version", "zone", "state", "fiabilite", "pred", "low", "high", "reel"])


def offline_evaluation():
    try:
        return Peers.get("estimation").get("/internal/evaluation").json().get("model", {})
    except (httpx.HTTPError, ValueError):
        return {}


@app.get("/api/v1/analytics/feedback", tags=["analyses"])
def analytics_feedback(_: Principal = Depends(require("analyste", "admin")), db: Session = Depends(get_db)):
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
    return {"par_version": out, "evaluation_hors_ligne": offline_evaluation()}


@app.get("/api/v1/analytics/zones", tags=["analyses"])
def analytics_zones(_: Principal = Depends(require("analyste", "admin")), db: Session = Depends(get_db)):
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
