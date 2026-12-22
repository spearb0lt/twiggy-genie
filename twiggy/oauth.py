"""OAuth 2.1 for MCP clients, so "add https://.../mcp" in Claude or ChatGPT just works.

The SDK serves the endpoints and checks PKCE; this class only stores things. Flow:
client registers -> /authorize -> our /connect page (login + consent) -> code -> /token.
"""

import secrets
from datetime import UTC, datetime, timedelta

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from . import db
from .config import settings
from .errors import TwiggyError
from .security import LIFETIMES, digest, issue_token, user_for_token

SCOPE = "order"


class TwiggyOAuth(OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]):
    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        async with db.connect() as c:
            stored = await c.fetchval("SELECT metadata FROM oauth_clients WHERE client_id = $1", client_id)
        return OAuthClientInformationFull.model_validate(stored) if stored else None

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        async with db.connect() as c:
            await c.execute(
                "INSERT INTO oauth_clients (client_id, metadata) VALUES ($1, $2)",
                client_info.client_id, client_info.model_dump(mode="json", exclude_none=True),
            )  # fmt: skip

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        request_id = secrets.token_urlsafe(24)
        async with db.connect() as c:
            await c.execute(
                "INSERT INTO oauth_grants (request_id, client_id, params, expires_at) VALUES ($1, $2, $3, $4)",
                request_id, client.client_id, params.model_dump(mode="json"), datetime.now(UTC) + timedelta(minutes=15),
            )  # fmt: skip
        return f"{settings().base_url}/connect?request={request_id}"

    async def load_authorization_code(self, client, authorization_code: str) -> AuthorizationCode | None:
        async with db.connect() as c:
            row = await c.fetchrow(
                "SELECT * FROM oauth_grants WHERE code_hash = $1 AND client_id = $2", digest(authorization_code), client.client_id
            )
        if row is None:
            return None
        p = row["params"]
        return AuthorizationCode(
            code=authorization_code, scopes=p["scopes"] or [SCOPE], expires_at=row["expires_at"].timestamp(),
            client_id=client.client_id, code_challenge=p["code_challenge"], redirect_uri=p["redirect_uri"],
            redirect_uri_provided_explicitly=p["redirect_uri_provided_explicitly"], resource=p["resource"],
            subject=str(row["user_id"]),
        )  # fmt: skip

    async def exchange_authorization_code(self, client, authorization_code: AuthorizationCode) -> OAuthToken:
        async with db.transaction() as c:
            user_id = await c.fetchval(  # DELETE ... RETURNING makes the code single use
                "DELETE FROM oauth_grants WHERE code_hash = $1 RETURNING user_id", digest(authorization_code.code)
            )
            if user_id is None:
                raise _invalid_grant()
            return await _token_pair(c, user_id, client.client_id)

    async def load_refresh_token(self, client, refresh_token: str) -> RefreshToken | None:
        async with db.connect() as c:
            row = await c.fetchrow(
                "SELECT user_id, expires_at FROM access_tokens WHERE token_hash = $1 AND client_id = $2 "
                "AND kind = 'oauth_refresh' AND expires_at > now()",
                digest(refresh_token), client.client_id,
            )  # fmt: skip
        if row is None:
            return None
        return RefreshToken(
            token=refresh_token, client_id=client.client_id, scopes=[SCOPE], expires_at=int(row["expires_at"].timestamp()),
            subject=str(row["user_id"]),
        )  # fmt: skip

    async def exchange_refresh_token(self, client, refresh_token: RefreshToken, scopes: list[str]) -> OAuthToken:
        async with db.transaction() as c:  # rotation: the old refresh token dies here
            user_id = await c.fetchval(
                "DELETE FROM access_tokens WHERE token_hash = $1 RETURNING user_id", digest(refresh_token.token)
            )
            if user_id is None:
                raise _invalid_grant()
            return await _token_pair(c, user_id, client.client_id)

    async def load_access_token(self, token: str) -> AccessToken | None:
        """Every MCP request lands here: eval, personal, session and OAuth tokens are all rows in one table."""
        row = await user_for_token(token)
        if row is None:
            return None
        return AccessToken(
            token=token, client_id=row["client_id"] or row["kind"], scopes=[SCOPE],
            expires_at=int(row["expires_at"].timestamp()), subject=str(row["user_id"]),
        )  # fmt: skip

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        async with db.connect() as c:
            await c.execute(
                "DELETE FROM access_tokens WHERE client_id = $1 AND user_id = $2::uuid", token.client_id, token.subject
            )


def _invalid_grant() -> Exception:
    from mcp.server.auth.provider import TokenError

    return TokenError("invalid_grant", "This code or refresh token was already used.")


async def _token_pair(connection, user_id, client_id: str) -> OAuthToken:
    return OAuthToken(
        access_token=await issue_token(connection, user_id, "oauth_access", client_id),
        refresh_token=await issue_token(connection, user_id, "oauth_refresh", client_id),
        expires_in=int(LIFETIMES["oauth_access"].total_seconds()), scope=SCOPE,
    )  # fmt: skip


async def describe_request(request_id: str) -> dict:
    """What the consent page shows: who is asking, and where the user will be sent back to."""
    async with db.connect() as c:
        row = await c.fetchrow(
            "SELECT c.metadata, g.params FROM oauth_grants g JOIN oauth_clients c USING (client_id) "
            "WHERE g.request_id = $1 AND g.code_hash IS NULL AND g.expires_at > now()",
            request_id,
        )
    if row is None:
        raise TwiggyError("REQUEST_EXPIRED", "This connection request has expired. Start again from your assistant.", 404)
    return {"client_name": row["metadata"].get("client_name") or "An MCP client", "redirect_uri": row["params"]["redirect_uri"]}


async def decide(request_id: str, user_id: str, approve: bool) -> str:
    """Record the user's decision and return the URL to send the browser back to."""
    code = secrets.token_urlsafe(32)
    async with db.connect() as c:
        params = await c.fetchval(
            "UPDATE oauth_grants SET user_id = $2::uuid, code_hash = $3, expires_at = now() + interval '5 minutes' "
            "WHERE request_id = $1 AND code_hash IS NULL AND expires_at > now() RETURNING params",
            request_id, user_id, digest(code) if approve else digest(secrets.token_hex(32)),
        )  # fmt: skip
    if params is None:
        raise TwiggyError("REQUEST_EXPIRED", "This connection request has expired. Start again from your assistant.", 404)
    answer = {"code": code} if approve else {"error": "access_denied"}
    return construct_redirect_uri(params["redirect_uri"], **answer, state=params["state"])
