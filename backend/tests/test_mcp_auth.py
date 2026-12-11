import json
import sqlite3
import uuid
from time import time
import pytest
from httpx import ASGITransport, AsyncClient
from jose import jwt
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

sqlite3.register_adapter(uuid.UUID, lambda u: str(u))
sqlite3.register_converter("GUID", lambda b: uuid.UUID(b.decode()))
sqlite3.register_adapter(list, json.dumps)
sqlite3.register_adapter(dict, json.dumps)

from src.core.config import settings
settings.JWT_SECRET = "test-jwt-secret-rotated-12345"
from src.core.database import get_db
from src.core.oauth import create_oauth_access_token
from src.main import app
from src.mcp.server import mcp_server
from src.models.cli_auth import CliToken
from src.models.user import Base, User

TEST_DB_URL = "sqlite+aiosqlite:///:memory:"


@pytest.fixture
async def async_db():
    engine = create_async_engine(TEST_DB_URL, echo=False)
    tables = [User.__table__, CliToken.__table__]
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: Base.metadata.create_all(sync_conn, tables=tables))

    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    import src.mcp.server
    orig_mcp_session = src.mcp.server.AsyncSessionLocal
    src.mcp.server.AsyncSessionLocal = session_maker

    async with session_maker() as session:
        yield session

    src.mcp.server.AsyncSessionLocal = orig_mcp_session
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: Base.metadata.drop_all(sync_conn, tables=tables))
    await engine.dispose()

@pytest.fixture
async def client(async_db: AsyncSession):
    async def override_get_db():
        yield async_db

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_mcp_unauthenticated_request_returns_401(client: AsyncClient):
    res = await client.post("/mcp", json={
        "jsonrpc": "2.0",
        "method": "tools/list",
        "id": 1,
    })
    assert res.status_code == 401
    assert "WWW-Authenticate" in res.headers
    assert 'Bearer realm="Resumer"' in res.headers["WWW-Authenticate"]


@pytest.mark.asyncio
async def test_mcp_invalid_token_returns_401(client: AsyncClient):
    res = await client.post(
        "/mcp",
        headers={"Authorization": "Bearer invalid_garbage_token"},
        json={"jsonrpc": "2.0", "method": "tools/list", "id": 1},
    )
    assert res.status_code == 401
    assert 'error="invalid_token"' in res.headers["WWW-Authenticate"]


@pytest.mark.asyncio
@pytest.mark.parametrize("claims", [
    {"token_use": "oauth_handoff", "aud": "resumer-oauth-authorize"},
    {"token_use": "oauth_handoff"},
    {"aud": "resumer-oauth-authorize"},
    {"aud": None},
])
async def test_mcp_rejects_handoff_or_audience_tokens(client, async_db, claims):
    user = User(email="handoff@example.com")
    async_db.add(user)
    await async_db.commit()
    now = int(time())
    token = jwt.encode(
        {"sub": str(user.id), "email": user.email, "iat": now, "exp": now + 300, **claims},
        settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM,
    )
    response = await client.post(
        "/mcp", headers={"Authorization": f"Bearer {token}"},
        json={"jsonrpc": "2.0", "method": "tools/list", "id": 1},
    )
    assert response.status_code == 401
    assert 'error="invalid_token"' in response.headers["WWW-Authenticate"]


@pytest.mark.asyncio
async def test_mcp_authenticated_token_resolves_user(client: AsyncClient, async_db: AsyncSession):
    # Create user
    user = User(
        email="mcp_user@example.com",
        name="MCP User",
        provider="oauth-mcp",
    )
    async_db.add(user)
    await async_db.commit()
    await async_db.refresh(user)

    # Mint OAuth access token
    access_tok, _ = create_oauth_access_token(
        user_id=user.id,
        email=user.email,
        scope="profile:read profile:write resume:generate resume:edit",
        client_id="client_test",
    )

    # Initialize MCP protocol request
    mcp_server.session_manager._has_started = False
    async with mcp_server.session_manager.run():
        res = await client.post(
            "/mcp",
            headers={
                "Authorization": f"Bearer {access_tok}",
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
            json={
                "jsonrpc": "2.0",
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "test-client", "version": "1.0.0"},
                },
                "id": 1,
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert "result" in data
        assert data["result"]["serverInfo"]["name"] == "Resumer MCP Server"

@pytest.mark.asyncio
async def test_mcp_sse_unauthenticated_request_returns_401(client: AsyncClient):
    res = await client.get("/sse")
    assert res.status_code == 401
    assert "WWW-Authenticate" in res.headers
    assert 'Bearer realm="Resumer"' in res.headers["WWW-Authenticate"]


@pytest.mark.asyncio
async def test_mcp_sse_invalid_token_returns_401(client: AsyncClient):
    res = await client.get("/sse", headers={"Authorization": "Bearer invalid_garbage_token"})
    assert res.status_code == 401
    assert 'error="invalid_token"' in res.headers["WWW-Authenticate"]


@pytest.mark.asyncio
async def test_mcp_messages_unauthenticated_request_returns_401(client: AsyncClient):
    res = await client.post("/messages", json={"jsonrpc": "2.0", "method": "tools/list", "id": 1})
    assert res.status_code == 401
    assert "WWW-Authenticate" in res.headers


@pytest.mark.asyncio
async def test_mcp_and_oauth_userinfo_reject_cli_tokens(client: AsyncClient):
    """An unknown rsm_ token is rejected by the MCP, and OAuth userinfo never takes rsm_ tokens.

    Real access tokens on the hosted MCP are covered in test_mcp_access_tokens.py.
    """
    headers = {"Authorization": "Bearer rsm_" + "a" * 43}

    mcp_res = await client.post(
        "/mcp", headers=headers, json={"jsonrpc": "2.0", "method": "tools/list", "id": 1}
    )
    assert mcp_res.status_code == 401
    assert 'error="invalid_token"' in mcp_res.headers["WWW-Authenticate"]

    userinfo = await client.get("/oauth/userinfo", headers=headers)
    assert userinfo.status_code == 401


@pytest.mark.asyncio
async def test_oauth_access_token_rejected_on_web_session_routes(
    client: AsyncClient, async_db: AsyncSession
):
    user = User(email="oauth-web@example.com", name="Oauth Web", provider="google")
    async_db.add(user)
    await async_db.commit()
    token, _ = create_oauth_access_token(
        user_id=user.id, email=user.email, client_id="client-1", scope="profile:read"
    )
    res = await client.put(
        "/inference-mode",
        headers={"Authorization": f"Bearer {token}"},
        json={"mode": "own_model"},
    )
    assert res.status_code == 403
    assert res.json()["detail"]["code"] == "web_session_required"
