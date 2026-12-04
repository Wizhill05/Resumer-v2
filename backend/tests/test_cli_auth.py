import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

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


from src.core.config import settings
from src.core.database import get_db
from src.main import app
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


@pytest.fixture
async def async_db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=TABLES))
    session_maker = async_sessionmaker(engine, expire_on_commit=False)
    async with session_maker() as session:
        yield session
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


def bare_jwt_headers(user: User) -> dict[str, str]:
    """JWT without a `provider` claim — not a web session."""
    token = jose_jwt.encode(
        {"sub": str(user.id), "email": user.email},
        settings.JWT_SECRET,
        algorithm=settings.JWT_ALGORITHM,
    )
    return {"Authorization": f"Bearer {token}"}


async def make_user(db: AsyncSession, email: str = "cli-user@example.com", name: str = "Aryan") -> User:
    user = User(email=email, name=name, provider="google")
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


# ── Full Device Flow ──────────────────────────────────────────────────────────


async def test_full_device_flow_including_slow_down_and_once_only_minting(
    client: AsyncClient, async_db: AsyncSession, monkeypatch
):
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://resumer.buzz")
    monkeypatch.setattr(settings, "BACKEND_URL", "https://api.resumer.buzz")
    user = await make_user(async_db)

    # 1. Start device login
    start = await client.post(
        "/cli-auth/device",
        json={
            "client_name": "resumer-cli",
            "device_name": "aryan-macbook",
            "platform": "darwin",
            "cli_version": "0.1.0",
        },
    )
    assert start.status_code == 200, start.text
    body = start.json()
    device_code = body["device_code"]
    user_code = body["user_code"]
    assert len(device_code) >= 32
    assert len(user_code) == 9 and user_code[4] == "-"
    assert body["verification_uri"] == "https://resumer.buzz/cli-auth"
    assert body["verification_uri_complete"] == f"https://resumer.buzz/cli-auth?code={user_code}"
    assert body["expires_in"] == 600
    assert body["interval"] == 5

    # 2. First poll -> authorization_pending
    p1 = await client.post("/cli-auth/poll", json={"device_code": device_code})
    assert p1.status_code == 200
    assert p1.json() == {"status": "authorization_pending", "interval": 5}

    # 3. Immediate second poll -> slow_down and interval bumped to 10
    p2 = await client.post("/cli-auth/poll", json={"device_code": device_code})
    assert p2.status_code == 200
    assert p2.json() == {"status": "slow_down", "interval": 10}

    # 4. Web user inspects device code (also tests normalization: lowercase, no dash, spaces)
    inspect_res = await client.get(
        f"/cli-auth/device/ {user_code.replace('-', '').lower()} ",
        headers=web_headers(user),
    )
    assert inspect_res.status_code == 200, inspect_res.text
    info = inspect_res.json()
    assert info["user_code"] == user_code
    assert info["device_name"] == "aryan-macbook"
    assert info["platform"] == "darwin"
    assert info["cli_version"] == "0.1.0"
    assert info["status"] == "pending"

    # 5. Web user approves
    approve = await client.post(
        "/cli-auth/approve",
        json={"user_code": user_code.lower().replace("-", " "), "decision": "approve"},
        headers=web_headers(user),
    )
    assert approve.status_code == 200
    assert approve.json() == {"status": "approved"}

    # Re-approving returns 409 already_decided
    re_approve = await client.post(
        "/cli-auth/approve",
        json={"user_code": user_code, "decision": "approve"},
        headers=web_headers(user),
    )
    assert re_approve.status_code == 409
    assert re_approve.json()["detail"]["code"] == "already_decided"
    assert re_approve.json()["detail"]["status"] == "approved"

    # 6. Poll returns plaintext token exactly once
    p3 = await client.post("/cli-auth/poll", json={"device_code": device_code})
    assert p3.status_code == 200, p3.text
    approved = p3.json()
    assert approved["status"] == "approved"
    assert approved["access_token"].startswith("rsm_")
    assert approved["token_type"] == "bearer"
    assert approved["user"] == {"id": str(user.id), "email": user.email, "name": user.name}
    assert approved["api_url"] == "https://api.resumer.buzz"

    # Verify token is stored hashed, never plaintext
    db_token = (await async_db.execute(select(CliToken).where(CliToken.user_id == user.id))).scalar_one()
    assert db_token.token_hash != approved["access_token"]
    assert db_token.token_prefix == approved["access_token"][:12]

    # 7. Next poll returns expired_token (consumed)
    p4 = await client.post("/cli-auth/poll", json={"device_code": device_code})
    assert p4.status_code == 200
    assert p4.json() == {"status": "expired_token"}


# ── Deny, Expiry, Unknown Codes ───────────────────────────────────────────────


async def test_device_deny_flow(client: AsyncClient, async_db: AsyncSession):
    user = await make_user(async_db, email="deny@example.com")
    start = (await client.post("/cli-auth/device", json={})).json()

    deny = await client.post(
        "/cli-auth/approve",
        json={"user_code": start["user_code"], "decision": "deny"},
        headers=web_headers(user),
    )
    assert deny.status_code == 200
    assert deny.json() == {"status": "denied"}

    poll = await client.post("/cli-auth/poll", json={"device_code": start["device_code"]})
    assert poll.status_code == 200
    assert poll.json() == {"status": "access_denied"}


async def test_device_expiry(client: AsyncClient, async_db: AsyncSession):
    user = await make_user(async_db, email="exp@example.com")
    start = (await client.post("/cli-auth/device", json={})).json()

    row = (
        await async_db.execute(select(CliDeviceCode).where(CliDeviceCode.user_code == start["user_code"]))
    ).scalar_one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    await async_db.commit()

    inspect_res = await client.get(f"/cli-auth/device/{start['user_code']}", headers=web_headers(user))
    assert inspect_res.status_code == 200
    assert inspect_res.json()["status"] == "expired"

    approve = await client.post(
        "/cli-auth/approve",
        json={"user_code": start["user_code"], "decision": "approve"},
        headers=web_headers(user),
    )
    assert approve.status_code == 410
    assert approve.json()["detail"]["code"] == "expired"

    poll = await client.post("/cli-auth/poll", json={"device_code": start["device_code"]})
    assert poll.status_code == 200
    assert poll.json() == {"status": "expired_token"}


async def test_unknown_codes_and_web_session_enforcement(client: AsyncClient, async_db: AsyncSession):
    user = await make_user(async_db, email="unk@example.com")

    poll = await client.post("/cli-auth/poll", json={"device_code": "does-not-exist"})
    assert poll.status_code == 400
    assert poll.json()["detail"]["code"] == "invalid_device_code"

    insp = await client.get("/cli-auth/device/ZZZZ-ZZZZ", headers=web_headers(user))
    assert insp.status_code == 404
    assert insp.json()["detail"]["code"] == "unknown_code"

    app_res = await client.post(
        "/cli-auth/approve",
        json={"user_code": "ZZZZ-ZZZZ", "decision": "approve"},
        headers=web_headers(user),
    )
    assert app_res.status_code == 404
    assert app_res.json()["detail"]["code"] == "unknown_code"

    # Bare JWT without `provider` rejected with 403 web_session_required
    bare = await client.get("/cli-auth/tokens", headers=bare_jwt_headers(user))
    assert bare.status_code == 403
    assert bare.json()["detail"]["code"] == "web_session_required"


# ── Rate Limits ───────────────────────────────────────────────────────────────


async def test_device_start_rate_limit(client: AsyncClient, async_db: AsyncSession):
    for i in range(20):
        res = await client.post("/cli-auth/device", json={"device_name": f"dev-{i}"})
        assert res.status_code == 200
    blocked = await client.post("/cli-auth/device", json={"device_name": "dev-20"})
    assert blocked.status_code == 429
    assert blocked.json()["detail"]["code"] == "rate_limited"


async def test_unknown_code_lookup_rate_limit(client: AsyncClient, async_db: AsyncSession):
    user = await make_user(async_db, email="rl@example.com")
    headers = web_headers(user)
    for i in range(20):
        res = await client.get(f"/cli-auth/device/AAAA-AA{i:02d}", headers=headers)
        assert res.status_code == 404
    blocked = await client.get("/cli-auth/device/AAAA-AA99", headers=headers)
    assert blocked.status_code == 429
    assert blocked.json()["detail"]["code"] == "rate_limited"


# ── Token Listing, Revocation, Whoami, Logout ─────────────────────────────────


async def test_tokens_list_revoke_whoami_and_logout(client: AsyncClient, async_db: AsyncSession):
    user1 = await make_user(async_db, email="u1@example.com", name="User One")
    user2 = await make_user(async_db, email="u2@example.com", name="User Two")

    async def mint_for(u: User, device_name: str) -> tuple[str, str]:
        s = (await client.post("/cli-auth/device", json={"device_name": device_name, "platform": "linux"})).json()
        await client.post(
            "/cli-auth/approve",
            json={"user_code": s["user_code"], "decision": "approve"},
            headers=web_headers(u),
        )
        p = (await client.post("/cli-auth/poll", json={"device_code": s["device_code"]})).json()
        return p["access_token"], p["token_id"]

    tok1, id1 = await mint_for(user1, "laptop-1")
    tok2, id2 = await mint_for(user1, "laptop-2")
    _tok_other, id_other = await mint_for(user2, "other-box")

    # List active tokens for user1 (newest first)
    listed = await client.get("/cli-auth/tokens", headers=web_headers(user1))
    assert listed.status_code == 200
    items = listed.json()
    assert [it["id"] for it in items] == [id2, id1]
    assert items[0]["name"] == "laptop-2"
    assert items[0]["token_prefix"] == tok2[:12]

    # Whoami with CLI token returns token info + quota
    who_cli = await client.get("/cli-auth/whoami", headers={"Authorization": f"Bearer {tok1}"})
    assert who_cli.status_code == 200
    who_data = who_cli.json()
    assert who_data["user"]["id"] == str(user1.id)
    assert who_data["token"]["id"] == id1
    assert who_data["token"]["name"] == "laptop-1"
    assert who_data["quota"]["limit"] == settings.DEFAULT_DAILY_CAP
    assert who_data["quota"]["used"] == 0

    # Whoami with web JWT returns token: null
    who_web = await client.get("/cli-auth/whoami", headers=web_headers(user1))
    assert who_web.status_code == 200
    assert who_web.json()["token"] is None

    # Logout with web JWT -> 400 not_a_cli_token
    bad_logout = await client.post("/cli-auth/logout", headers=web_headers(user1))
    assert bad_logout.status_code == 400
    assert bad_logout.json()["detail"]["code"] == "not_a_cli_token"

    # Logout with CLI token -> 204 and revokes tok1
    ok_logout = await client.post("/cli-auth/logout", headers={"Authorization": f"Bearer {tok1}"})
    assert ok_logout.status_code == 204
    after_logout = await client.get("/cli-auth/whoami", headers={"Authorization": f"Bearer {tok1}"})
    assert after_logout.status_code == 401

    # Cannot delete another user's token or already-revoked token
    assert (await client.delete(f"/cli-auth/tokens/{id_other}", headers=web_headers(user1))).status_code == 404
    assert (await client.delete(f"/cli-auth/tokens/{id1}", headers=web_headers(user1))).status_code == 404

    # Revoke tok2 via DELETE -> 204, then tok2 is rejected with 401
    assert (await client.delete(f"/cli-auth/tokens/{id2}", headers=web_headers(user1))).status_code == 204
    assert (await client.get("/cli-auth/whoami", headers={"Authorization": f"Bearer {tok2}"})).status_code == 401
    assert (await client.get("/cli-auth/tokens", headers=web_headers(user1))).json() == []
