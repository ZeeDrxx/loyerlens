"""Persistance SQLAlchemy : utilisateurs, estimations (avec version du modèle) et retours."""
import os
import uuid
from datetime import datetime, UTC

from sqlalchemy import JSON, Float, ForeignKey, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./.state/loyerlens.db")


def now():
    return datetime.now(UTC)


def new_id():
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="utilisateur")
    consent_at: Mapped[datetime] = mapped_column(default=now)
    created_at: Mapped[datetime] = mapped_column(default=now)
    estimations: Mapped[list["Estimation"]] = relationship(back_populates="user", cascade="all, delete-orphan")


class Estimation(Base):
    __tablename__ = "estimations"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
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
    user: Mapped[User] = relationship(back_populates="estimations")
    feedback: Mapped["Feedback | None"] = relationship(back_populates="estimation", cascade="all, delete-orphan", uselist=False)


class Feedback(Base):
    __tablename__ = "feedback"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    estimation_id: Mapped[str] = mapped_column(ForeignKey("estimations.id", ondelete="CASCADE"), unique=True)
    loyer_reel: Mapped[float] = mapped_column(Float)
    commentaire: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(default=now)
    estimation: Mapped[Estimation] = relationship(back_populates="feedback")


def make_engine(url=None):
    url = url or DATABASE_URL
    if url.startswith("sqlite:///./"):
        os.makedirs(".state", exist_ok=True)
    kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {"pool_pre_ping": True}
    return create_engine(url, **kwargs)


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
