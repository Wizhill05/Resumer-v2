import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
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


from src.core.auth import generate_cli_token, hash_cli_token
from src.core.config import settings
from src.core.database import get_db
from src.main import app
from src.models.cli_auth import CliDeviceCode, CliToken
from src.models.generation import Generation, SupportRateLimit, UserCreditOverride, UserRateLimit
from src.models.profile import Profile, UserEducation, UserExperience, UserExtracurricular, UserProject
from src.models.user import Base, User

TABLES = [
    User.__table__,
    Profile.__table__,
    UserExperience.__table__,
    UserProject.__table__,
    UserEducation.__table__,
    UserExtracurricular.__table__,
    CliToken.__table__,
    CliDeviceCode.__table__,
    Generation.__table__,
    UserRateLimit.__table__,
    UserCreditOverride.__table__,
    SupportRateLimit.__table__,
]


@pytest.fixture
async def async_db(monkeypatch):
    original_processor = ARRAY.result_processor

    def array_result_processor(self, dialect, coltype):
        if dialect.name == "sqlite":
            return lambda value: json.loads(value) if isinstance(value, str) else value
        return original_processor(self, dialect, coltype)

    monkeypatch.setattr(ARRAY, "result_processor", array_result_processor)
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


async def seed_user_and_token(
    db: AsyncSession,
    *,
    email: str = "cli@example.com",
    deletion_scheduled_for: datetime | None = None,
    revoked_at: datetime | None = None,
) -> tuple[User, CliToken, str]:
    user = User(
        email=email,
        name="CLI User",
        provider="google",
        deletion_scheduled_for=deletion_scheduled_for,
    )
    db.add(user)
    await db.flush()

    db.add(
        Profile(
            user_id=user.id,
            full_name="CLI User",
            email=email,
            github_url="https://github.com/cliuser",
            skills=["Python", "FastAPI", "PostgreSQL"],
        )
    )
    for i in range(2):
        db.add(UserProject(user_id=user.id, name=f"Proj {i}", bullet_points=[f"Built proj {i}"]))
        db.add(
            UserExperience(
                user_id=user.id,
                role=f"Engineer {i}",
                organization=f"Org {i}",
                bullet_points=[f"Shipped exp {i}"],
            )
        )

    plaintext = generate_cli_token()
    cli_tok = CliToken(
        user_id=user.id,
        token_hash=hash_cli_token(plaintext),
        token_prefix=plaintext[:12],
        name="test-laptop",
        client_name="resumer-cli",
        platform="linux",
        revoked_at=revoked_at,
    )
    db.add(cli_tok)
    await db.commit()
    await db.refresh(user)
    await db.refresh(cli_tok)
    return user, cli_tok, plaintext


async def test_cli_token_works_across_user_and_hosted_generation_endpoints(
    client: AsyncClient, async_db: AsyncSession, monkeypatch
):
    user, cli_tok, plaintext = await seed_user_and_token(async_db)
    headers = {"Authorization": f"Bearer {plaintext}"}

    # 1. /profile
    prof = await client.get("/profile", headers=headers)
    assert prof.status_code == 200, prof.text
    assert prof.json()["full_name"] == "CLI User"

    # 2. /templates (get_optional_user)
    tpl = await client.get("/templates", headers=headers)
    assert tpl.status_code == 200

    # 3. /sync/profile and /sync/generations
    assert (await client.get("/sync/profile", headers=headers)).status_code == 200
    assert (await client.get("/sync/generations", headers=headers)).status_code == 200

    # 4. /cli-auth/whoami
    who = await client.get("/cli-auth/whoami", headers=headers)
    assert who.status_code == 200
    assert who.json()["token"]["id"] == str(cli_tok.id)

    # 5. POST /generate (mock job runner & reaper)
    triggered = []

    async def mock_noop(*args, **kwargs):
        return None

    async def mock_trigger(gen_id: str):
        triggered.append(gen_id)

    monkeypatch.setattr("src.api.generation.reap_stuck_generations", mock_noop)
    monkeypatch.setattr("src.api.generation.trigger_pipeline", mock_trigger)

    created = await client.post(
        "/generate",
        json={
            "template_id": "personal-classic",
            "job_description": "Senior Backend Engineer with Python and PostgreSQL.",
            "job_title": "Backend Engineer",
            "company": "Acme",
            "creativity_mode": "proper",
            "send_email": False,
        },
        headers=headers,
    )
    assert created.status_code == 200, created.text
    gen_id = created.json()["id"]
    assert triggered == [gen_id]

    # 6. GET /generate/{id}
    fetched = await client.get(f"/generate/{gen_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["id"] == gen_id

    # 7. GET /generate/{id}/download
    gen_row = (await async_db.execute(select(Generation).where(Generation.id == uuid.UUID(gen_id)))).scalar_one()
    gen_row.status = "completed"
    gen_row.pdf_storage_key = f"runs/{gen_id}/resume.pdf"
    await async_db.commit()

    class FakeStorage:
        enabled = True

        def file_exists(self, key: str) -> bool:
            return key == f"runs/{gen_id}/resume.pdf"

        def get_presigned_url(self, key: str, **kwargs) -> str:
            return f"https://storage.example.test/{key}"

    monkeypatch.setattr("src.api.generation.StorageService", FakeStorage)
    dl = await client.get(f"/generate/{gen_id}/download", headers=headers, follow_redirects=False)
    assert dl.status_code == 307, dl.text
    assert dl.headers["location"] == f"https://storage.example.test/runs/{gen_id}/resume.pdf"

    # 8. GET /generate/summary
    summary = await client.get("/generate/summary", headers=headers)
    assert summary.status_code == 200
    assert summary.json()["total"] == 1
    assert summary.json()["used_today"] == 1


async def test_cli_token_rejected_on_web_session_and_admin_routes(
    client: AsyncClient, async_db: AsyncSession, monkeypatch
):
    user, _tok, plaintext = await seed_user_and_token(async_db, email="admin@example.com")
    # Even when the user is an admin, CLI tokens must be rejected on admin routes!
    monkeypatch.setattr(settings, "ADMIN_EMAILS", "admin@example.com")
    headers = {"Authorization": f"Bearer {plaintext}"}

    # Web-session-only routes
    for method, path, body in [
        ("GET", "/cli-auth/tokens", None),
        ("POST", "/cli-auth/approve", {"user_code": "BCDF-GHJK", "decision": "approve"}),
        ("GET", "/account/deletion", None),
        ("POST", "/account/deletion", {"confirm_email": user.email}),
    ]:
        res = await client.request(method, path, json=body, headers=headers)
        assert res.status_code == 403, f"{method} {path} returned {res.status_code}: {res.text}"
        assert res.json()["detail"]["code"] == "web_session_required"

    # Admin routes
    for path in ["/admin/users", "/admin/llm/config"]:
        res = await client.get(path, headers=headers)
        assert res.status_code == 403, f"GET {path} returned {res.status_code}: {res.text}"
        assert res.json()["detail"]["code"] == "web_session_required"

    # Support routes grant admins access to every ticket; an admin's CLI token must not.
    ticket_path = f"/feedback/support/{uuid.uuid4()}"
    for method, path, body in [
        ("GET", ticket_path, None),
        ("POST", f"{ticket_path}/messages", {"message": "hello"}),
    ]:
        res = await client.request(method, path, json=body, headers=headers)
        assert res.status_code == 403, f"{method} {path} returned {res.status_code}: {res.text}"
        assert res.json()["detail"]["code"] == "web_session_required"


async def test_cli_token_header_only_and_revoked_and_pending_deletion(
    client: AsyncClient, async_db: AsyncSession
):
    # Revoked token -> 401
    _u1, _t1, revoked_plain = await seed_user_and_token(
        async_db, email="revoked@example.com", revoked_at=datetime.now(timezone.utc)
    )
    res_rev = await client.get("/profile", headers={"Authorization": f"Bearer {revoked_plain}"})
    assert res_rev.status_code == 401
    assert res_rev.json()["detail"] == "Invalid token"

    # Unknown rsm_ token -> 401
    res_unk = await client.get("/profile", headers={"Authorization": "Bearer rsm_totally_unknown_token"})
    assert res_unk.status_code == 401

    # Pending deletion user -> 401 with X-Account-Status: pending_deletion
    _u2, _t2, pending_plain = await seed_user_and_token(
        async_db,
        email="pending@example.com",
        deletion_scheduled_for=datetime.now(timezone.utc) + timedelta(days=5),
    )
    res_pend = await client.get("/profile", headers={"Authorization": f"Bearer {pending_plain}"})
    assert res_pend.status_code == 401
    assert res_pend.headers["x-account-status"] == "pending_deletion"

    # CLI token in query param or cookie must NOT authenticate get_optional_user
    user, cli_tok, valid_plain = await seed_user_and_token(async_db, email="hdr@example.com")
    user.preferred_projects = 3
    user.preferred_experience = 2
    await async_db.commit()

    # Query param / cookie ignored -> default split (2, 2), last_used_at stays None
    r_qp = await client.get(f"/templates?token={valid_plain}")
    assert r_qp.status_code == 200
    classic_qp = next(t for t in r_qp.json() if t["id"] == "personal-classic")
    assert classic_qp["default_content_split"]["projects"] == 2

    r_ck = await client.get("/templates", cookies={"token": valid_plain})
    assert r_ck.status_code == 200
    await async_db.refresh(cli_tok)
    assert cli_tok.last_used_at is None

    # Header accepted -> personalized split (3, 2) and last_used_at updated
    r_hdr = await client.get("/templates", headers={"Authorization": f"Bearer {valid_plain}"})
    assert r_hdr.status_code == 200
    classic_hdr = next(t for t in r_hdr.json() if t["id"] == "personal-classic")
    assert classic_hdr["default_content_split"]["projects"] == 3
    await async_db.refresh(cli_tok)
    assert cli_tok.last_used_at is not None


async def test_cli_token_last_used_at_throttled(client: AsyncClient, async_db: AsyncSession):
    _u, cli_tok, plaintext = await seed_user_and_token(async_db, email="throttle@example.com")
    headers = {"Authorization": f"Bearer {plaintext}"}

    assert (await client.get("/profile", headers=headers)).status_code == 200
    await async_db.refresh(cli_tok)
    first_seen = cli_tok.last_used_at
    assert first_seen is not None

    # Set last_used_at to 1 minute ago (< 5 min throttle) -> should NOT update
    one_min_ago = datetime.now(timezone.utc) - timedelta(minutes=1)
    cli_tok.last_used_at = one_min_ago
    await async_db.commit()

    assert (await client.get("/profile", headers=headers)).status_code == 200
    await async_db.refresh(cli_tok)
    assert abs((cli_tok.last_used_at.replace(tzinfo=timezone.utc) - one_min_ago).total_seconds()) < 2

    # Set last_used_at to 6 minutes ago (> 5 min throttle) -> SHOULD update
    six_min_ago = datetime.now(timezone.utc) - timedelta(minutes=6)
    cli_tok.last_used_at = six_min_ago
    await async_db.commit()

    assert (await client.get("/profile", headers=headers)).status_code == 200
    await async_db.refresh(cli_tok)
    assert cli_tok.last_used_at.replace(tzinfo=timezone.utc) > six_min_ago + timedelta(minutes=5)
