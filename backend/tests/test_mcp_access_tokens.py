"""Access tokens let agents on another machine use the hosted MCP without a browser redirect."""

import json
import sqlite3
import uuid
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from jose import jwt as jose_jwt
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.types import ARRAY

sqlite3.register_adapter(uuid.UUID, lambda u: str(u))
sqlite3.register_converter("GUID", lambda b: uuid.UUID(b.decode()))
sqlite3.register_adapter(list, json.dumps)
sqlite3.register_adapter(dict, json.dumps)


@compiles(ARRAY, "sqlite")
def _array_sqlite(type_, compiler, **kw):
    return "JSON"


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(type_, compiler, **kw):
    return "JSON"

from src.api import cli_auth as cli_auth_api
from src.core.config import settings
from src.core.database import get_db
from src.main import app
from src.mcp.server import mcp_server
from src.models.cli_auth import CliDeviceCode, CliToken
from src.models.generation import Generation, SupportRateLimit, UserCreditOverride, UserRateLimit
from src.models.user import Base, User

TABLES = [
    User.__table__,
    CliToken.__table__,
    CliDeviceCode.__table__,
    SupportRateLimit.__table__,
    UserRateLimit.__table__,
    UserCreditOverride.__table__,
    Generation.__table__,
]

MCP_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}
INITIALIZE = {
    "jsonrpc": "2.0",
    "method": "initialize",
    "params": {
        "protocolVersion": "2024-11-05",
        "capabilities": {},
        "clientInfo": {"name": "remote-agent", "version": "1.0"},
    },
    "id": 1,
}


@pytest.fixture
async def async_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=TABLES))
    session_maker = async_sessionmaker(engine, expire_on_commit=False)

    import src.mcp.server
    original = src.mcp.server.AsyncSessionLocal
    src.mcp.server.AsyncSessionLocal = session_maker
    async with session_maker() as session:
        yield session
    src.mcp.server.AsyncSessionLocal = original
    await engine.dispose()


@pytest.fixture
async def client(async_db: AsyncSession):
    async def override_get_db():
        yield async_db

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        yield ac
    app.dependency_overrides.clear()


def web_headers(user: User) -> dict[str, str]:
    token = jose_jwt.encode(
        {"sub": str(user.id), "email": user.email, "provider": user.provider or "google"},
        settings.JWT_SECRET,
        algorithm=settings.JWT_ALGORITHM,
    )
    return {"Authorization": f"Bearer {token}"}


async def make_user(db: AsyncSession, email: str = "remote@example.com") -> User:
    user = User(email=email, name="Remote Agent User", provider="google")
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def create_token(client: AsyncClient, user: User, name: str | None = None) -> dict:
    res = await client.post(
        "/cli-auth/tokens", json={"name": name} if name else {}, headers=web_headers(user)
    )
    assert res.status_code == 201, res.text
    return res.json()


async def test_create_access_token_from_web_session(client: AsyncClient, async_db: AsyncSession):
    user = await make_user(async_db)

    body = await create_token(client, user, name="  Agent on my VPS  ")
    assert body["token"].startswith("rsm_")
    assert body["token_prefix"] == body["token"][:12]
    assert body["name"] == "Agent on my VPS"

    default = await create_token(client, user)
    assert default["name"] == cli_auth_api.DEFAULT_ACCESS_TOKEN_NAME

    listed = await client.get("/cli-auth/tokens", headers=web_headers(user))
    assert listed.status_code == 200
    items = {item["id"]: item for item in listed.json()}
    assert items[body["id"]]["client_name"] == cli_auth_api.ACCESS_TOKEN_CLIENT_NAME
    # The plaintext is shown once and never listed again.
    assert "token" not in items[body["id"]]

    row = (await async_db.execute(select(CliToken).where(CliToken.id == uuid.UUID(body["id"])))).scalar_one()
    assert row.token_hash != body["token"]


async def test_create_access_token_requires_web_session(client: AsyncClient, async_db: AsyncSession):
    user = await make_user(async_db)

    anonymous = await client.post("/cli-auth/tokens", json={})
    assert anonymous.status_code == 401

    # A token can't mint more tokens.
    token = (await create_token(client, user))["token"]
    from_token = await client.post("/cli-auth/tokens", json={}, headers={"Authorization": f"Bearer {token}"})
    assert from_token.status_code == 403
    assert from_token.json()["detail"]["code"] == "web_session_required"


async def test_create_access_token_caps_active_tokens(client: AsyncClient, async_db: AsyncSession, monkeypatch):
    monkeypatch.setattr(cli_auth_api, "MAX_ACTIVE_TOKENS", 2)
    user = await make_user(async_db)
    first = await create_token(client, user)
    await create_token(client, user)

    blocked = await client.post("/cli-auth/tokens", json={}, headers=web_headers(user))
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "too_many_tokens"

    revoke = await client.delete(f"/cli-auth/tokens/{first['id']}", headers=web_headers(user))
    assert revoke.status_code == 204
    await create_token(client, user)


async def test_create_access_token_rate_limited(client: AsyncClient, async_db: AsyncSession, monkeypatch):
    monkeypatch.setattr(cli_auth_api, "ACCESS_TOKEN_HOURLY_LIMIT", 1)
    user = await make_user(async_db)
    await create_token(client, user)
    limited = await client.post("/cli-auth/tokens", json={}, headers=web_headers(user))
    assert limited.status_code == 429


async def test_hosted_mcp_accepts_access_token_header(client: AsyncClient, async_db: AsyncSession):
    user = await make_user(async_db)
    body = await create_token(client, user)

    mcp_server.session_manager._has_started = False
    async with mcp_server.session_manager.run():
        res = await client.post(
            "/mcp",
            headers={**MCP_HEADERS, "Authorization": f"Bearer {body['token']}"},
            json=INITIALIZE,
        )
    assert res.status_code == 200, res.text
    assert res.json()["result"]["serverInfo"]

    row = (await async_db.execute(select(CliToken).where(CliToken.id == uuid.UUID(body["id"])))).scalar_one()
    await async_db.refresh(row)
    assert row.last_used_at is not None


async def test_hosted_mcp_rejects_access_token_in_url(client: AsyncClient, async_db: AsyncSession):
    user = await make_user(async_db)
    body = await create_token(client, user)

    res = await client.post(f"/mcp?token={body['token']}", headers=MCP_HEADERS, json=INITIALIZE)
    assert res.status_code == 401
    assert 'error="invalid_token"' in res.headers["WWW-Authenticate"]


async def test_hosted_mcp_rejects_revoked_unknown_and_pending_deletion(client: AsyncClient, async_db: AsyncSession):
    user = await make_user(async_db)
    body = await create_token(client, user)

    unknown = await client.post(
        "/mcp", headers={**MCP_HEADERS, "Authorization": "Bearer rsm_not-a-real-token"}, json=INITIALIZE
    )
    assert unknown.status_code == 401
    assert 'error="invalid_token"' in unknown.headers["WWW-Authenticate"]

    user.deletion_scheduled_for = datetime.now(timezone.utc)
    await async_db.commit()
    pending = await client.post(
        "/mcp", headers={**MCP_HEADERS, "Authorization": f"Bearer {body['token']}"}, json=INITIALIZE
    )
    assert pending.status_code == 401

    user.deletion_scheduled_for = None
    await async_db.commit()
    await client.delete(f"/cli-auth/tokens/{body['id']}", headers=web_headers(user))
    revoked = await client.post(
        "/mcp", headers={**MCP_HEADERS, "Authorization": f"Bearer {body['token']}"}, json=INITIALIZE
    )
    assert revoked.status_code == 401
    assert 'error="invalid_token"' in revoked.headers["WWW-Authenticate"]
