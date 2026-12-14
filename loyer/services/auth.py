"""Service d'authentification : comptes, mots de passe argon2, jetons JWT, rôles, droit à l'effacement.

Base propre : loyerlens_auth (table users). Seul service qui connaît les mots de passe.
"""
import os
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import httpx
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import Response
from sqlalchemy import String, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from .common import (TOKEN_MINUTES, Peers, Principal, ensure_database, instrument, internal_token, make_engine,
                     principal, require, secret, upstream_error)
from .schemas import Login, Register, RoleIn, Token

DATABASE_URL = os.getenv("AUTH_DATABASE_URL", "sqlite:///./.state/auth.db")
_hasher = PasswordHasher()


def now():
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="utilisateur")
    consent_at: Mapped[datetime] = mapped_column(default=now)
    created_at: Mapped[datetime] = mapped_column(default=now)


engine = make_engine(DATABASE_URL)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db():
    with SessionLocal() as db:
        yield db


def hash_password(password):
    return _hasher.hash(password)


def verify_password(hashed, password):
    try:
        return _hasher.verify(hashed, password)
    except VerifyMismatchError:
        return False


def create_token(user):
    exp = now() + timedelta(minutes=TOKEN_MINUTES)
    return jwt.encode({"sub": user.id, "role": user.role, "exp": exp}, secret(), algorithm="HS256")


def bootstrap_admin():
    email, password = os.getenv("ADMIN_EMAIL"), os.getenv("ADMIN_PASSWORD")
    if not (email and password):
        return
    with SessionLocal() as db:
        if not db.scalar(select(User).where(User.email == email.lower())):
            db.add(User(email=email.lower(), password_hash=hash_password(password), role="admin"))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()


@asynccontextmanager
async def lifespan(app):
    secret(), internal_token()  # échoue tôt si un secret manque
    ensure_database(DATABASE_URL)
    if os.getenv("DB_AUTO_CREATE", "1") == "1":
        Base.metadata.create_all(engine)  # en production : `alembic -n auth upgrade head`
    bootstrap_admin()
    yield


app = FastAPI(title="LoyerLens · service auth", version="2.0.0", lifespan=lifespan,
              docs_url="/docs/auth", openapi_url="/docs/auth/openapi.json", redoc_url=None,
              description="Comptes, jetons JWT (30 min), rôles utilisateur / analyste / admin.")
instrument(app, "auth")


def current_user(p: Principal = Depends(principal), db: Session = Depends(get_db)) -> User:
    user = db.get(User, p.id)
    if user is None:
        raise HTTPException(401, "Utilisateur inconnu")
    return user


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
def me(user: User = Depends(current_user)):
    return {"id": user.id, "email": user.email, "role": user.role, "created_at": user.created_at}


@app.delete("/api/v1/me", status_code=204, tags=["auth"])
def delete_me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Droit à l'effacement (loi 09-08) : l'historique est purgé d'abord, puis le compte."""
    try:
        r = Peers.get("history").delete(f"/internal/users/{user.id}", headers={"X-Internal-Token": internal_token()})
        r.raise_for_status()
    except httpx.HTTPError as exc:
        raise upstream_error(exc) from None
    db.delete(user)
    db.commit()
    return Response(status_code=204)


@app.patch("/api/v1/users/{user_id}/role", tags=["auth"])
def set_role(user_id: str, body: RoleIn, _: Principal = Depends(require("admin")), db: Session = Depends(get_db)):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "Utilisateur introuvable")
    user.role = body.role
    db.commit()
    return {"id": user.id, "role": user.role}
