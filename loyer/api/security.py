"""Authentification : mots de passe argon2, jetons JWT (30 min), rôles."""
import os
from datetime import datetime, timedelta, UTC

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .db import User, get_db

ROLES = ("utilisateur", "analyste", "admin")
TOKEN_MINUTES = 30
_hasher = PasswordHasher()
_bearer = HTTPBearer(auto_error=False)


def secret():
    value = os.getenv("JWT_SECRET", "")
    if len(value) < 32:
        raise RuntimeError("JWT_SECRET absent ou trop court (32 caractères minimum)")
    return value


def hash_password(password):
    return _hasher.hash(password)


def verify_password(hashed, password):
    try:
        return _hasher.verify(hashed, password)
    except VerifyMismatchError:
        return False


def create_token(user):
    exp = datetime.now(UTC) + timedelta(minutes=TOKEN_MINUTES)
    return jwt.encode({"sub": user.id, "role": user.role, "exp": exp}, secret(), algorithm="HS256")


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = Depends(get_db)):
    if creds is None:
        raise HTTPException(401, "Jeton absent", headers={"WWW-Authenticate": "Bearer"})
    try:
        claims = jwt.decode(creds.credentials, secret(), algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Jeton invalide ou expiré", headers={"WWW-Authenticate": "Bearer"}) from None
    user = db.get(User, claims.get("sub"))
    if user is None:
        raise HTTPException(401, "Utilisateur inconnu")
    return user


def require(*roles):
    def checker(user: User = Depends(current_user)):
        if user.role not in roles:
            raise HTTPException(403, "Droits insuffisants")
        return user
    return checker
