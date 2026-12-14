"""Briques partagées par les trois services : base de données, jeton JWT, rôles, métriques, appels internes.

Chaque service vérifie lui-même le jeton (secret partagé) : pas d'appel au service d'authentification
à chaque requête. Le rôle voyage dans le jeton, signé, valable 30 minutes.
"""
import hmac
import os
import time
from dataclasses import dataclass

import httpx
import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROLES = ("utilisateur", "analyste", "admin")
TOKEN_MINUTES = 30

REQUESTS = Counter("loyer_http_requests_total", "Requêtes HTTP", ["service", "method", "route", "status"])
REQ_SECONDS = Histogram("loyer_http_request_seconds", "Durée des requêtes HTTP", ["service", "route"],
                        buckets=(.005, .01, .025, .05, .1, .2, .3, .5, 1, 2))
ERRORS = Counter("loyer_errors_total", "Réponses HTTP en erreur", ["service", "status"])
_bearer = HTTPBearer(auto_error=False)


def secret():
    value = os.getenv("JWT_SECRET", "")
    if len(value) < 32:
        raise RuntimeError("JWT_SECRET absent ou trop court (32 caractères minimum)")
    return value


def internal_token():
    value = os.getenv("INTERNAL_TOKEN", "")
    if len(value) < 32:
        raise RuntimeError("INTERNAL_TOKEN absent ou trop court (32 caractères minimum)")
    return value


def require_internal(x_internal_token: str = Header(default="")):
    """Routes /internal/* : appelées par un autre service, jamais exposées par la passerelle."""
    if not hmac.compare_digest(x_internal_token, internal_token()):
        raise HTTPException(403, "Appel interne refusé")


# --- base de données (une base par service sur le même serveur PostgreSQL) -----------------------
def make_engine(url):
    if url.startswith("sqlite:///./"):
        os.makedirs(".state", exist_ok=True)
    kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {"pool_pre_ping": True}
    return create_engine(url, **kwargs)


def ensure_database(url):
    """Crée la base du service si elle n'existe pas encore (PostgreSQL uniquement)."""
    u = make_url(url)
    if not u.drivername.startswith("postgresql"):
        return
    admin = create_engine(u.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        if not c.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": u.database}):
            c.execute(text(f'CREATE DATABASE "{u.database}"'))
    admin.dispose()


# --- identité portée par le jeton ----------------------------------------------------------------
@dataclass
class Principal:
    id: str
    role: str
    token: str


def principal(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> Principal:
    if creds is None:
        raise HTTPException(401, "Jeton absent", headers={"WWW-Authenticate": "Bearer"})
    try:
        claims = jwt.decode(creds.credentials, secret(), algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Jeton invalide ou expiré", headers={"WWW-Authenticate": "Bearer"}) from None
    if claims.get("role") not in ROLES or not claims.get("sub"):
        raise HTTPException(401, "Jeton invalide")
    return Principal(claims["sub"], claims["role"], creds.credentials)


def require(*roles):
    def checker(p: Principal = Depends(principal)):
        if p.role not in roles:
            raise HTTPException(403, "Droits insuffisants")
        return p
    return checker


# --- observabilité commune -----------------------------------------------------------------------
def instrument(app: FastAPI, service: str, ready=None):
    """Ajoute /health, /ready, /metrics et le comptage des requêtes, étiqueté par service."""

    @app.middleware("http")
    async def observe(request: Request, call_next):
        started = time.perf_counter()
        response = await call_next(request)
        path = getattr(request.scope.get("route"), "path", "inconnue")
        REQUESTS.labels(service, request.method, path, str(response.status_code)).inc()
        REQ_SECONDS.labels(service, path).observe(time.perf_counter() - started)
        if response.status_code >= 400:
            ERRORS.labels(service, str(response.status_code)).inc()
        return response

    @app.get("/health", tags=["exploitation"])
    def health():
        return {"status": "ok", "service": service}

    @app.get("/ready", tags=["exploitation"])
    def ready_route():
        return {"ready": True, "service": service} | (ready() if ready else {})

    @app.get("/metrics", include_in_schema=False)
    def metrics():
        return Response(generate_latest(), headers={"Content-Type": CONTENT_TYPE_LATEST})


# --- clients HTTP entre services (remplaçables dans les tests) ------------------------------------
class Peers:
    """Clients vers les autres services. Les tests les remplacent par des TestClient."""
    estimation: httpx.Client | None = None
    history: httpx.Client | None = None

    @classmethod
    def get(cls, name):
        client = getattr(cls, name)
        if client is None:
            url = os.getenv(f"{name.upper()}_URL", f"http://{name}:8000")
            client = httpx.Client(base_url=url, timeout=10)
            setattr(cls, name, client)
        return client


def upstream_error(exc: httpx.HTTPError):
    return HTTPException(503, f"Service dépendant indisponible : {type(exc).__name__}")
