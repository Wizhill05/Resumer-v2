import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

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
from src.core.database import get_db
from src.main import app
from src.models.cli_auth import CliToken
from src.models.generation import Generation, SupportRateLimit, UserCreditOverride, UserRateLimit
from src.models.profile import (
    Profile,
    UserEducation,
    UserExperience,
    UserExtracurricular,
    UserProject,
)
from src.models.user import Base, User
from src.schemas.sync import EMPTY_PROFILE_REVISION, profile_revision

TABLES = [
    User.__table__,
    Profile.__table__,
    UserExperience.__table__,
    UserProject.__table__,
    UserEducation.__table__,
    UserExtracurricular.__table__,
    CliToken.__table__,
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


async def make_user_with_cli_token(db: AsyncSession, email: str = "sync@example.com") -> tuple[User, dict[str, str]]:
    user = User(email=email, name="Sync User", provider="google")
    db.add(user)
    await db.flush()
    plaintext = generate_cli_token()
    db.add(
        CliToken(
            user_id=user.id,
            token_hash=hash_cli_token(plaintext),
            token_prefix=plaintext[:12],
            name="sync-box",
            client_name="resumer-cli",
            platform="linux",
        )
    )
    await db.commit()
    await db.refresh(user)
    return user, {"Authorization": f"Bearer {plaintext}"}


def sample_profile_doc(exp_id: str | None = None, proj_id: str | None = None) -> dict:
    return {
        "schema_version": 1,
        "contact": {
            "full_name": "Aryan Singh",
            "email": "aryan@example.com",
            "phone": "555-0100",
            "location": "Toronto, ON",
            "linkedin_url": "https://linkedin.com/in/aryan",
            "github_url": "https://github.com/aryan",
            "portfolio_url": "https://aryan.dev",
            "subtitle": "Backend Engineer",
        },
        "summary": "Builds fast APIs.",
        "skills": ["Python", "FastAPI", "PostgreSQL"],
        "experiences": [
            {
                "id": exp_id or str(uuid.uuid4()),
                "role": "Software Engineer",
                "organization": "Acme Corp",
                "location": "Remote",
                "start_date": "2023-01-01",
                "end_date": None,
                "bullet_points": ["Built **high-throughput** APIs serving 10k RPS."],
                "sort_order": 0,
            }
        ],
        "projects": [
            {
                "id": proj_id or str(uuid.uuid4()),
                "name": "Resumer",
                "description": "Resume tailoring engine",
                "technologies": ["Python", "WeasyPrint"],
                "github_url": "https://github.com/aryan/resumer",
                "live_url": "https://resumer.buzz",
                "start_date": "2024-01-01",
                "end_date": "2024-06-01",
                "bullet_points": ["Engineered PDF fitting algorithm."],
                "sort_order": 0,
            }
        ],
        "education": [
            {
                "id": str(uuid.uuid4()),
                "degree": "B.Sc. Computer Science",
                "institution": "State University",
                "location": "Toronto",
                "start_date": "2019-09-01",
                "end_date": "2023-05-01",
                "gpa": "3.9",
                "coursework": ["Algorithms", "Databases"],
                "sort_order": 0,
            }
        ],
        "extracurriculars": [
            {
                "id": str(uuid.uuid4()),
                "title": "Tech Lead",
                "organization": "CS Club",
                "description": "Mentored students",
                "start_date": "2022-01-01",
                "end_date": "2023-01-01",
                "bullet_points": ["Ran weekly workshops."],
                "sort_order": 0,
            }
        ],
    }


def sample_resume_json() -> dict:
    return {
        "summary": "Backend engineer focused on Python and distributed systems.",
        "skills": {"Languages": ["Python", "SQL"], "Backend": ["FastAPI", "PostgreSQL"]},
        "experiences": [
            {
                "role": "Software Engineer",
                "organization": "Acme Corp",
                "location": "Remote",
                "start_date": "Jan 2023",
                "end_date": "Present",
                "bullet_points": ["Built FastAPI services handling **10k RPS**."],
            }
        ],
        "projects": [
            {
                "name": "Resumer",
                "project_summary": "Resume Engine",
                "description": "Tailors resumes to job descriptions.",
                "technologies": ["Python", "WeasyPrint"],
                "bullet_points": ["Reduced render latency by **40%**."],
            }
        ],
        "education": [
            {
                "degree": "B.Sc. Computer Science",
                "institution": "State University",
                "location": "Toronto",
                "start_date": "2019",
                "end_date": "2023",
            }
        ],
        "extracurriculars": [],
    }


@dataclass
class FakeFitResult:
    font_size: float = 10.5
    page_count: int = 1
    fits_target: bool = True


class FakeStorage:
    uploads: dict[str, tuple[bytes, str]] = {}

    def __init__(self):
        self.enabled = True

    def upload_bytes(self, data: bytes, key: str, content_type: str = "application/octet-stream") -> bool:
        FakeStorage.uploads[key] = (data, content_type)
        return True


# ── Profile Sync ──────────────────────────────────────────────────────────────


async def test_profile_sync_empty_first_push_roundtrip_and_revision_stability(
    client: AsyncClient, async_db: AsyncSession
):
    user, headers = await make_user_with_cli_token(async_db)

    # Empty account returns empty ProfileDocument
    empty = await client.get("/sync/profile", headers=headers)
    assert empty.status_code == 200
    empty_data = empty.json()
    assert empty_data["revision"] == EMPTY_PROFILE_REVISION
    assert empty_data["updated_at"] is None
    assert empty_data["document"]["skills"] == []
    assert empty_data["document"]["experiences"] == []

    # First push with base_revision: null succeeds
    doc = sample_profile_doc()
    push1 = await client.post(
        "/sync/profile",
        json={"base_revision": None, "force": False, "document": doc},
        headers=headers,
    )
    assert push1.status_code == 200, push1.text
    p1_data = push1.json()
    assert p1_data["stats"] == {"created": 4, "updated": 0, "deleted": 0}
    assert p1_data["revision"] == profile_revision(p1_data["document"])

    # Round trip GET returns identical document & revision
    get1 = await client.get("/sync/profile", headers=headers)
    assert get1.status_code == 200
    assert get1.json()["revision"] == p1_data["revision"]
    assert get1.json()["document"] == p1_data["document"]

    # New rows got source="cli"
    exp_row = (await async_db.execute(select(UserExperience).where(UserExperience.user_id == user.id))).scalar_one()
    proj_row = (await async_db.execute(select(UserProject).where(UserProject.user_id == user.id))).scalar_one()
    assert exp_row.source == "cli"
    assert proj_row.source == "cli"


async def test_profile_sync_conflict_force_and_deletions_and_source_preservation(
    client: AsyncClient, async_db: AsyncSession
):
    user, headers = await make_user_with_cli_token(async_db, email="conflict@example.com")

    # Seed one manual experience and one manual project
    manual_exp = UserExperience(
        user_id=user.id,
        role="Manual Role",
        organization="Manual Org",
        bullet_points=["Did stuff"],
        source="manual",
    )
    manual_proj = UserProject(
        user_id=user.id,
        name="To Be Deleted",
        bullet_points=["Old"],
        source="manual",
    )
    async_db.add_all([manual_exp, manual_proj])
    await async_db.commit()

    current = (await client.get("/sync/profile", headers=headers)).json()

    # base_revision: null fails on non-empty profile -> 409
    doc = sample_profile_doc(exp_id=str(manual_exp.id))
    doc["projects"] = []  # will delete manual_proj
    c1 = await client.post(
        "/sync/profile",
        json={"base_revision": None, "force": False, "document": doc},
        headers=headers,
    )
    assert c1.status_code == 409
    assert c1.json()["detail"]["code"] == "revision_conflict"
    assert c1.json()["detail"]["revision"] == current["revision"]
    assert c1.json()["detail"]["document"] == current["document"]

    # Wrong base_revision -> 409
    c2 = await client.post(
        "/sync/profile",
        json={"base_revision": "0" * 64, "force": False, "document": doc},
        headers=headers,
    )
    assert c2.status_code == 409

    # force: true overrides conflict
    forced = await client.post(
        "/sync/profile",
        json={"base_revision": "0" * 64, "force": True, "document": doc},
        headers=headers,
    )
    assert forced.status_code == 200, forced.text
    # 1 exp updated, 1 edu created, 1 extra created, 1 proj deleted
    assert forced.json()["stats"] == {"created": 2, "updated": 1, "deleted": 1}

    # Existing row kept its original source="manual"
    await async_db.refresh(manual_exp)
    assert manual_exp.source == "manual"
    assert manual_exp.role == "Software Engineer"
    remaining_projs = (await async_db.execute(select(UserProject).where(UserProject.user_id == user.id))).scalars().all()
    assert remaining_projs == []


async def test_profile_sync_foreign_and_invalid_id_reassignment_and_limits(
    client: AsyncClient, async_db: AsyncSession
):
    other_user, _ = await make_user_with_cli_token(async_db, email="other@example.com")
    foreign_exp = UserExperience(
        user_id=other_user.id, role="Other Role", organization="Other Org", bullet_points=["Secret"]
    )
    async_db.add(foreign_exp)
    await async_db.commit()
    foreign_id = str(foreign_exp.id)

    _user, headers = await make_user_with_cli_token(async_db, email="caller@example.com")
    doc = sample_profile_doc(exp_id=foreign_id, proj_id="not-a-valid-uuid")
    res = await client.post(
        "/sync/profile",
        json={"base_revision": None, "force": False, "document": doc},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    returned = res.json()["document"]

    # Foreign UUID and invalid UUID both got fresh valid UUIDs
    new_exp_id = returned["experiences"][0]["id"]
    new_proj_id = returned["projects"][0]["id"]
    assert new_exp_id != foreign_id
    assert uuid.UUID(new_exp_id)
    assert new_proj_id != "not-a-valid-uuid"
    assert uuid.UUID(new_proj_id)

    # Other user's row is completely untouched
    await async_db.refresh(foreign_exp)
    assert foreign_exp.role == "Other Role"

    # >100 entries in a section -> 422
    too_many = sample_profile_doc()
    too_many["experiences"] = [
        {
            "id": str(uuid.uuid4()),
            "role": f"Role {i}",
            "organization": "Org",
            "bullet_points": [],
            "sort_order": i,
        }
        for i in range(101)
    ]
    res_101 = await client.post(
        "/sync/profile",
        json={"base_revision": None, "force": True, "document": too_many},
        headers=headers,
    )
    assert res_101.status_code == 422

    # Body > 1 MB -> 413
    oversized = b'{"base_revision":null,"force":true,"document":{"summary":"' + (b"x" * 1_100_000) + b'"}}'
    res_big = await client.post(
        "/sync/profile",
        content=oversized,
        headers={**headers, "Content-Type": "application/json"},
    )
    assert res_big.status_code == 413
    assert res_big.json()["detail"]["code"] == "payload_too_large"


async def test_profile_sync_reads_and_round_trips_web_profiles_without_sync_limits(
    client: AsyncClient, async_db: AsyncSession
):
    """/profile* sets no length limits, so legacy web data (empty or very long strings, >100 rows)
    must read back over /sync and push back unchanged. Regression: these used to 500."""
    user, headers = await make_user_with_cli_token(async_db, email="legacy@example.com")
    async_db.add(Profile(user_id=user.id, full_name="L" * 400, summary="s" * 9000, skills=["Python"]))
    async_db.add(UserExperience(user_id=user.id, role="Engineer", organization="", bullet_points=["b"]))
    async_db.add(UserProject(user_id=user.id, name="P" * 300, description="d" * 6000))
    for i in range(101):
        async_db.add(UserEducation(user_id=user.id, degree=f"Degree {i}", institution="Uni", sort_order=i))
    await async_db.commit()

    res = await client.get("/sync/profile", headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["document"]["experiences"][0]["organization"] == ""
    assert len(body["document"]["education"]) == 101

    # An unchanged pull -> push round trip within the push cap is accepted.
    doc = body["document"]
    doc["education"] = doc["education"][:100]
    res_push = await client.post(
        "/sync/profile",
        json={"base_revision": body["revision"], "force": False, "document": doc},
        headers=headers,
    )
    assert res_push.status_code == 200, res_push.text
    stored = res_push.json()["document"]
    assert stored["contact"]["full_name"] == "L" * 400
    assert stored["projects"][0]["description"] == "d" * 6000


# ── Generations Sync ──────────────────────────────────────────────────────────


async def test_sync_generations_push_idempotency_quota_isolation_and_list(
    client: AsyncClient, async_db: AsyncSession, monkeypatch
):
    user, headers = await make_user_with_cli_token(async_db, email="gensync@example.com")
    FakeStorage.uploads = {}
    render_calls = []

    def fake_fit_and_render(**kwargs):
        render_calls.append(kwargs)
        return b"%PDF-1.4 rendered", FakeFitResult(font_size=10.25, page_count=1, fits_target=True)

    monkeypatch.setattr("src.api.generation.StorageService", FakeStorage)
    monkeypatch.setattr("resumer_core.render.fit_and_render_pdf", fake_fit_and_render)
    monkeypatch.setattr("resumer_core.pdfium.render_thumbnail", lambda pdf: b"WEBP-THUMB")

    push_body = {
        "local_id": "local_run_001",
        "template_id": "personal-classic",
        "job_title": "Staff Backend Engineer",
        "company": "Stripe",
        "job_description": "Build reliable payment APIs in Python.",
        "creativity_mode": "proper",
        "resume_json": sample_resume_json(),
        "client_model": "claude-sonnet-4",
        "created_at": "2026-10-01T12:00:00Z",
    }

    # First push -> 201 created: true
    r1 = await client.post("/sync/generations", json=push_body, headers=headers)
    assert r1.status_code == 201, r1.text
    d1 = r1.json()
    assert d1["created"] is True
    assert d1["pdf_path"] == f"/generate/{d1['id']}/download"
    assert len(render_calls) == 1
    assert f"runs/{d1['id']}/resume.pdf" in FakeStorage.uploads
    assert f"runs/{d1['id']}/resume.md" in FakeStorage.uploads
    assert f"runs/{d1['id']}/thumb.webp" in FakeStorage.uploads

    # Verify DB fields
    gen = (await async_db.execute(select(Generation).where(Generation.id == uuid.UUID(d1["id"])))).scalar_one()
    assert gen.status == "completed"
    assert gen.inference_source == "local"
    assert gen.model_used == "local:claude-sonnet-4"
    assert gen.local_id == "local_run_001"
    assert gen.send_email is False

    # Repeat push with same local_id -> 200 created: false, no re-render
    r2 = await client.post("/sync/generations", json=push_body, headers=headers)
    assert r2.status_code == 200
    assert r2.json() == {"id": d1["id"], "created": False, "pdf_path": d1["pdf_path"]}
    assert len(render_calls) == 1

    # Hosted generation quota is completely unchanged!
    summary = await client.get("/generate/summary", headers=headers)
    assert summary.status_code == 200
    assert summary.json()["used_today"] == 0
    assert summary.json()["this_month"] == 0

    # Invalid resume_json or local_id -> 422
    bad_local = await client.post(
        "/sync/generations",
        json={**push_body, "local_id": "bad id with spaces!"},
        headers=headers,
    )
    assert bad_local.status_code == 422
    bad_resume = await client.post(
        "/sync/generations",
        json={**push_body, "local_id": "local_run_002", "resume_json": {"experiences": "not-a-list"}},
        headers=headers,
    )
    assert bad_resume.status_code == 422


async def test_sync_generations_list_origin_filtering_and_pagination(
    client: AsyncClient, async_db: AsyncSession
):
    user, headers = await make_user_with_cli_token(async_db, email="page@example.com")
    base = datetime(2026, 10, 1, 10, 0, 0, tzinfo=timezone.utc)

    # Seed 3 completed (2 cloud, 1 local) + 1 failed + 1 pending
    rows = [
        Generation(
            user_id=user.id,
            template_id="personal-classic",
            job_description="JD 1",
            job_title="Role 1",
            company="Co 1",
            status="completed",
            inference_source="server",
            render_metadata={"tailored_resume": {"summary": "Edited cloud 1"}, "font_size": 10.5, "page_count": 1},
            created_at=base,
            updated_at=base + timedelta(minutes=1),
            completed_at=base + timedelta(minutes=1),
        ),
        Generation(
            user_id=user.id,
            template_id="personal-classic",
            job_description="JD 2",
            job_title="Role 2",
            company="Co 2",
            status="completed",
            inference_source="local",
            local_id="loc-2",
            render_metadata={"tailored_resume": {"summary": "Local 2"}, "font_size": 10.0, "page_count": 1},
            created_at=base + timedelta(minutes=2),
            updated_at=base + timedelta(minutes=2),
            completed_at=base + timedelta(minutes=2),
        ),
        Generation(
            user_id=user.id,
            template_id="personal-classic",
            job_description="JD 3",
            job_title="Role 3",
            company="Co 3",
            status="completed",
            inference_source="server",
            render_metadata={"tailored_resume": {"summary": "Cloud 3"}, "font_size": 9.8, "page_count": 1},
            created_at=base + timedelta(minutes=3),
            updated_at=base + timedelta(minutes=3),
            completed_at=base + timedelta(minutes=3),
        ),
        Generation(
            user_id=user.id,
            template_id="personal-classic",
            job_description="Failed JD",
            status="failed",
            inference_source="server",
            created_at=base + timedelta(minutes=4),
            updated_at=base + timedelta(minutes=4),
        ),
        Generation(
            user_id=user.id,
            template_id="personal-classic",
            job_description="Pending JD",
            status="pending",
            inference_source="server",
            created_at=base + timedelta(minutes=5),
            updated_at=base + timedelta(minutes=5),
        ),
    ]
    async_db.add_all(rows)
    await async_db.commit()

    # Page 1 (limit=2)
    p1 = await client.get("/sync/generations?limit=2", headers=headers)
    assert p1.status_code == 200, p1.text
    d1 = p1.json()
    assert len(d1["items"]) == 2
    assert d1["next_cursor"] is not None
    assert [it["job_title"] for it in d1["items"]] == ["Role 1", "Role 2"]
    assert [it["origin"] for it in d1["items"]] == ["cloud", "local"]
    assert d1["items"][0]["resume_json"] == {"summary": "Edited cloud 1"}
    assert d1["items"][1]["local_id"] == "loc-2"
    assert d1["items"][1]["pdf_path"] == f"/generate/{d1['items'][1]['id']}/download"

    # Page 2 using cursor
    p2 = await client.get(f"/sync/generations?limit=2&cursor={d1['next_cursor']}", headers=headers)
    assert p2.status_code == 200, p2.text
    d2 = p2.json()
    assert len(d2["items"]) == 1
    assert d2["items"][0]["job_title"] == "Role 3"
    assert d2["items"][0]["origin"] == "cloud"
    assert d2["next_cursor"] is None

    # `since` filter
    since_ts = (base + timedelta(minutes=2)).isoformat()
    ps = await client.get("/sync/generations", params={"since": since_ts}, headers=headers)
    assert ps.status_code == 200
    assert [it["job_title"] for it in ps.json()["items"]] == ["Role 2", "Role 3"]


async def test_sync_generations_daily_rate_limit(
    client: AsyncClient, async_db: AsyncSession, monkeypatch
):
    user, headers = await make_user_with_cli_token(async_db, email="synclimit@example.com")
    # Pre-seed the sync-push rate limit bucket at 60
    async_db.add(
        SupportRateLimit(
            key=f"sync-push:{user.id}",
            request_count=60,
            reset_at=datetime.now(timezone.utc) + timedelta(hours=12),
        )
    )
    await async_db.commit()

    res = await client.post(
        "/sync/generations",
        json={
            "local_id": "over-limit-1",
            "template_id": "personal-classic",
            "job_description": "Engineer",
            "resume_json": sample_resume_json(),
        },
        headers=headers,
    )
    assert res.status_code == 429
    assert res.json()["detail"]["code"] == "rate_limited"
