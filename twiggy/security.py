"""Passwords, bearer tokens and rate limits."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from . import db
from .errors import TwiggyError

_hasher = PasswordHasher()
LIFETIMES = {
    "session": timedelta(days=30),
    "eval": timedelta(days=7),
    "personal": timedelta(days=90),
    "oauth_access": timedelta(hours=12),
    "oauth_refresh": timedelta(days=60),
}


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def password_matches(password_hash: str | None, password: str) -> bool:
    try:
        # Verify against a dummy hash for unknown emails, so timing does not reveal who has an account.
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


_DUMMY_HASH = hash_password(secrets.token_hex(8))


def digest(secret: str) -> bytes:
    """Tokens are 256-bit random strings, so a plain SHA-256 is enough to store them safely."""
    return hashlib.sha256(secret.encode()).digest()


async def issue_token(connection, user_id, kind: str, client_id: str | None = None) -> str:
    token = f"twg_{kind.split('_')[0]}_{secrets.token_urlsafe(32)}"
    await connection.execute(
        "INSERT INTO access_tokens (token_hash, user_id, kind, client_id, expires_at) VALUES ($1, $2, $3, $4, $5)",
        digest(token), user_id, kind, client_id, datetime.now(UTC) + LIFETIMES[kind],
    )  # fmt: skip
    return token


async def user_for_token(token: str) -> dict | None:
    """Resolve a bearer token to its user. Refresh tokens are not accepted as access tokens."""
    async with db.connect() as c:
        row = await c.fetchrow(
            "SELECT user_id, kind, client_id, expires_at FROM access_tokens "
            "WHERE token_hash = $1 AND expires_at > now() AND kind <> 'oauth_refresh'",
            digest(token),
        )
    return dict(row) if row else None


async def limit(bucket: str, most: int, per_seconds: int) -> None:
    """Fixed-window limiter in Postgres, because serverless instances share no memory."""
    async with db.connect() as c:
        hits = await c.fetchval(
            "INSERT INTO rate_limits VALUES ($1, to_timestamp(floor(extract(epoch FROM now()) / $2::int) * $2::int), 1) "
            "ON CONFLICT (bucket, window_start) DO UPDATE SET hits = rate_limits.hits + 1 RETURNING hits",
            bucket, per_seconds,
        )  # fmt: skip
        if hits == 1:
            await c.execute("DELETE FROM rate_limits WHERE window_start < now() - interval '1 day'")
    if hits > most:
        raise TwiggyError("RATE_LIMITED", "Too many requests. Please wait a little and try again.", 429)
