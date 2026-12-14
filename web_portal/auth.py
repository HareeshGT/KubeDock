"""Google sign-in and server-side sessions for KubeDock Web.

The browser sends Google's ID token once. The server verifies it, then issues its
own random session ID. Only a SHA-256 hash of that ID is stored on disk. No
cookies are used.
"""
from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
import time
from functools import lru_cache
from pathlib import Path

import jwt

GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ["https://accounts.google.com", "accounts.google.com"]
SESSION_SECONDS = 8 * 60 * 60


class AuthError(Exception):
    """The sign-in attempt must be refused."""


def client_id() -> str:
    return os.environ.get("KUBEDOCK_GOOGLE_CLIENT_ID", "").strip()


def _allowed_entries() -> set[str]:
    raw = os.environ.get("KUBEDOCK_ALLOWED_EMAILS", "")
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def is_allowed(email: str) -> bool:
    """Entries are full addresses or whole domains written as @example.com."""
    email = email.lower()
    entries = _allowed_entries()
    return email in entries or "@" + email.rpartition("@")[2] in entries


def is_configured() -> bool:
    return bool(client_id() and _allowed_entries())


@lru_cache(maxsize=1)
def _jwks() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(GOOGLE_JWKS_URL, timeout=10)


def verify_google_credential(credential: str) -> dict[str, str]:
    try:
        key = _jwks().get_signing_key_from_jwt(credential).key
        claims = jwt.decode(
            credential, key, algorithms=["RS256"], audience=client_id(),
            issuer=GOOGLE_ISSUERS, leeway=30,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthError("Google sign-in could not be verified") from exc
    email = str(claims.get("email", ""))
    if not email or claims.get("email_verified") is not True:
        raise AuthError("Your Google email address is not verified")
    if not is_allowed(email):
        raise AuthError(email + " is not allowed to use this KubeDock server")
    return {"sub": str(claims["sub"]), "email": email, "name": str(claims.get("name", email))}


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _table(db: sqlite3.Connection) -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS sessions (
        token_hash TEXT PRIMARY KEY, sub TEXT NOT NULL, email TEXT NOT NULL,
        name TEXT NOT NULL, expires_at REAL NOT NULL)""")


def create_session(db: sqlite3.Connection, user: dict[str, str]) -> str:
    token = secrets.token_urlsafe(48)
    with db:
        _table(db)
        db.execute("DELETE FROM sessions WHERE expires_at < ?", (time.time(),))
        db.execute("INSERT INTO sessions VALUES (?,?,?,?,?)", (
            _digest(token), user["sub"], user["email"], user["name"],
            time.time() + SESSION_SECONDS))
    return token


def find_session(database: Path, token: str) -> dict[str, str] | None:
    if not token or not database.exists():
        return None
    db = sqlite3.connect(database, timeout=5)
    try:
        _table(db)
        row = db.execute(
            "SELECT sub,email,name FROM sessions WHERE token_hash=? AND expires_at>?",
            (_digest(token), time.time())).fetchone()
    finally:
        db.close()
    # Re-check the allow list so removing an address takes effect immediately.
    if not row or not is_allowed(row[1]):
        return None
    return {"sub": row[0], "email": row[1], "name": row[2]}


def delete_session(db: sqlite3.Connection, token: str) -> None:
    with db:
        _table(db)
        db.execute("DELETE FROM sessions WHERE token_hash=?", (_digest(token),))
