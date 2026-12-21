"""JWT authentication, short-lived stream tokens, and signed visitor sessions."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import jwt
from fastapi import HTTPException, status
from fastapi.security import OAuth2PasswordBearer

from app.config import Settings, get_settings

__all__ = [
    "oauth2_scheme",
    "create_access_token",
    "decode_access_token",
    "create_stream_token",
    "decode_stream_token",
    "create_visitor_session_token",
    "verify_visitor_session_token",
    "hash_session_token",
    "TokenPayload",
    "VISITOR_SESSION_COOKIE",
    "VISITOR_SESSION_HEADER",
]

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/v1/users/login", auto_error=False)

TOKEN_TYPE = "access"
STREAM_TOKEN_TYPE = "stream"
VISITOR_SESSION_COOKIE = "edunotes_session"
VISITOR_SESSION_HEADER = "X-Visitor-Session"


class TokenPayload:
    """Decoded, validated claims from an access token."""

    __slots__ = ("user_id", "email", "expires_at")

    def __init__(self, *, user_id: int, email: str, expires_at: datetime) -> None:
        self.user_id = user_id
        self.email = email
        self.expires_at = expires_at


def create_access_token(*, user_id: int, email: str, settings: Optional[Settings] = None) -> str:
    """Issue a signed JWT access token for a user."""
    settings = settings or get_settings()
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.security.access_token_expire_minutes)
    claims: dict[str, Any] = {
        "sub": str(user_id),
        "email": email,
        "type": TOKEN_TYPE,
        "iat": now,
        "exp": expires_at,
    }
    return jwt.encode(
        claims,
        settings.security.secret_key.get_secret_value(),
        algorithm=settings.security.jwt_algorithm,
    )


def decode_access_token(token: str, *, settings: Optional[Settings] = None) -> TokenPayload:
    """Decode and validate a JWT access token."""
    settings = settings or get_settings()
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        claims = jwt.decode(
            token,
            settings.security.secret_key.get_secret_value(),
            algorithms=[settings.security.jwt_algorithm],
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise credentials_error from exc

    if claims.get("type") != TOKEN_TYPE:
        raise credentials_error

    subject = claims.get("sub")
    email = claims.get("email")
    exp = claims.get("exp")
    if subject is None or email is None or exp is None:
        raise credentials_error

    try:
        user_id = int(subject)
    except (TypeError, ValueError) as exc:
        raise credentials_error from exc

    return TokenPayload(
        user_id=user_id,
        email=email,
        expires_at=datetime.fromtimestamp(exp, tz=timezone.utc),
    )


def create_stream_token(*, user_id: int, video_id: int, settings: Optional[Settings] = None) -> str:
    """Issue a short-lived signed token scoped to streaming one unpublished video."""
    settings = settings or get_settings()
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.security.stream_token_expire_minutes)
    claims: dict[str, Any] = {
        "sub": str(user_id),
        "vid": int(video_id),
        "type": STREAM_TOKEN_TYPE,
        "iat": now,
        "exp": expires_at,
    }
    return jwt.encode(
        claims,
        settings.security.secret_key.get_secret_value(),
        algorithm=settings.security.jwt_algorithm,
    )


def decode_stream_token(token: str, *, expected_video_id: int, settings: Optional[Settings] = None) -> int:
    """Verify a stream token matches ``expected_video_id`` and return its ``user_id``."""
    settings = settings or get_settings()
    try:
        claims = jwt.decode(
            token,
            settings.security.secret_key.get_secret_value(),
            algorithms=[settings.security.jwt_algorithm],
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or expired stream token.",
        ) from exc

    if claims.get("type") != STREAM_TOKEN_TYPE:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid stream token type.")
    if int(claims.get("vid", -1)) != int(expected_video_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Stream token video mismatch.")
    try:
        return int(claims["sub"])
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid stream token subject.") from exc


def create_visitor_session_token(*, settings: Optional[Settings] = None) -> str:
    """Create an HMAC-signed anonymous visitor session token (never guessable)."""
    settings = settings or get_settings()
    raw_id = secrets.token_urlsafe(24)
    sig = hmac.new(
        settings.security.secret_key.get_secret_value().encode("utf-8"),
        raw_id.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{raw_id}.{sig}"


def verify_visitor_session_token(token: Optional[str], *, settings: Optional[Settings] = None) -> Optional[str]:
    """Return the token if its HMAC signature is valid, else ``None``."""
    if not token or "." not in token or len(token) > 256:
        return None
    parts = token.split(".", 1)
    if len(parts) != 2:
        return None
    raw_id, sig = parts
    if not raw_id or not sig:
        return None
    settings = settings or get_settings()
    expected = hmac.new(
        settings.security.secret_key.get_secret_value().encode("utf-8"),
        raw_id.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    return token


def hash_session_token(token: str) -> str:
    """One-way SHA-256 hash stored in DB instead of the raw session token."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
