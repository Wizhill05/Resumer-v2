"""Editor routes must run WeasyPrint off the event loop.

Saving an edit (and the live PDF preview) used to call the synchronous
font-fitting render inside the async handler, which froze every other request
for seconds. These tests fake the renderer with one that blocks until the event
loop itself releases it: if the render ran on the loop, the loop could never
release it and the fake would time out.
"""

import asyncio
import json
import sqlite3
import threading
import uuid
from dataclasses import dataclass

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.types import ARRAY

sqlite3.register_adapter(uuid.UUID, lambda u: str(u))
sqlite3.register_adapter(list, json.dumps)
sqlite3.register_adapter(dict, json.dumps)


@compiles(ARRAY, "sqlite")
def _array_sqlite(type_, compiler, **kw):
    return "JSON"


@compiles(JSONB, "sqlite")
def _jsonb_sqlite(type_, compiler, **kw):
    return "JSON"


from src.core.auth import get_current_user
from src.core.database import get_db
from src.main import app
from src.models.generation import Generation
from src.models.profile import Profile
from src.models.user import Base, User

TABLES = [User.__table__, Profile.__table__, Generation.__table__]

RESUME = {
    "summary": "Backend engineer.",
    "skills": {"Languages": ["Python"]},
    "experiences": [],
    "projects": [],
    "education": [],
    "extracurriculars": [],
}
PROFILE = {"full_name": "Edit User", "email": "edit@example.com"}


@dataclass
class FakeFitResult:
    font_size: float = 10.5
    page_count: int = 1
    fits_target: bool = True


class FakeStorage:
    uploads: dict[str, bytes] = {}

    def __init__(self):
        self.enabled = True

    def upload_bytes(self, data: bytes, key: str, content_type: str = "application/octet-stream") -> bool:
        FakeStorage.uploads[key] = data
        return True


class LoopProbe:
    """A fake render step that only finishes once the event loop releases it."""

    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.released_by_loop: bool | None = None
        self.ran_on_loop_thread: bool | None = None

    def block(self):
        try:
            asyncio.get_running_loop()
            self.ran_on_loop_thread = True
        except RuntimeError:
            self.ran_on_loop_thread = False
        self.started.set()
        self.released_by_loop = self.release.wait(timeout=2)

    async def release_when_started(self):
        # Runs on the event loop. It only gets scheduled while the render is in
        # flight if the render isn't hogging the loop.
        for _ in range(400):
            if self.started.is_set():
                self.release.set()
                return
            await asyncio.sleep(0.005)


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
async def editor_setup(async_db: AsyncSession):
    user = User(email="edit@example.com", name="Edit User", provider="google")
    async_db.add(user)
    await async_db.flush()
    gen = Generation(
        user_id=user.id,
        template_id="personal-classic",
        job_description="Build APIs.",
        status="completed",
        render_metadata={
            "tailored_resume": RESUME,
            "profile": PROFILE,
            "font_size": 11.0,
            "page_count": 1,
            "editor_revision": 0,
        },
    )
    async_db.add(gen)
    await async_db.commit()

    async def override_get_db():
        yield async_db

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = lambda: user
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        yield client, gen
    app.dependency_overrides.clear()


async def test_editor_save_renders_off_event_loop(editor_setup, async_db: AsyncSession, monkeypatch):
    client, gen = editor_setup
    probe = LoopProbe()
    FakeStorage.uploads = {}

    def fake_fit_and_render(**kwargs):
        probe.block()
        return b"%PDF-1.4 edited", FakeFitResult(font_size=10.25)

    monkeypatch.setattr("src.api.generation.StorageService", FakeStorage)
    monkeypatch.setattr("resumer_core.render.fit_and_render_pdf", fake_fit_and_render)
    monkeypatch.setattr("resumer_core.pdfium.render_thumbnail", lambda pdf: b"WEBP")

    edited = {**RESUME, "summary": "Edited summary."}
    res, _ = await asyncio.gather(
        client.post(f"/generate/{gen.id}/save", json={"resume": edited, "expected_revision": 0}),
        probe.release_when_started(),
    )

    assert res.status_code == 200, res.text
    assert probe.ran_on_loop_thread is False
    assert probe.released_by_loop is True, "render blocked the event loop"
    body = res.json()
    assert body["editor_revision"] == 1
    assert body["font_size"] == 10.25
    assert FakeStorage.uploads[f"runs/{gen.id}/resume.pdf"] == b"%PDF-1.4 edited"

    gen_id = gen.id
    async_db.expire_all()
    saved = (await async_db.execute(select(Generation).where(Generation.id == gen_id))).scalar_one()
    assert saved.render_metadata["tailored_resume"]["summary"] == "Edited summary."
    assert saved.render_metadata["editor_revision"] == 1
    assert saved.pdf_storage_key == f"runs/{gen_id}/resume.pdf"


async def test_editor_save_render_failure_still_maps_to_500(editor_setup, async_db: AsyncSession, monkeypatch):
    client, gen = editor_setup

    def broken_render(**kwargs):
        raise RuntimeError("pango exploded")

    monkeypatch.setattr("src.api.generation.StorageService", FakeStorage)
    monkeypatch.setattr("resumer_core.render.fit_and_render_pdf", broken_render)

    res = await client.post(f"/generate/{gen.id}/save", json={"resume": RESUME, "expected_revision": 0})
    assert res.status_code == 500
    assert res.json()["detail"] == "PDF render failed: pango exploded"

    gen_id = gen.id
    async_db.expire_all()
    saved = (await async_db.execute(select(Generation).where(Generation.id == gen_id))).scalar_one()
    assert saved.render_metadata["editor_revision"] == 0


async def test_editor_pdf_preview_renders_off_event_loop(editor_setup, monkeypatch):
    client, gen = editor_setup
    probe = LoopProbe()

    def fake_fit_and_render(**kwargs):
        probe.block()
        return b"%PDF-1.4 preview", FakeFitResult(page_count=2, fits_target=False)

    monkeypatch.setattr("resumer_core.render.fit_and_render_pdf", fake_fit_and_render)
    monkeypatch.setattr("resumer_core.pdfium.render_page_images", lambda pdf, **kw: ["page-1", "page-2"])

    res, _ = await asyncio.gather(
        client.post(f"/generate/{gen.id}/render-pdf-preview", json={"resume": RESUME}),
        probe.release_when_started(),
    )

    assert res.status_code == 200, res.text
    assert probe.ran_on_loop_thread is False
    assert probe.released_by_loop is True, "preview render blocked the event loop"
    assert res.json() == {
        "page_images": ["page-1", "page-2"],
        "font_size": 10.5,
        "page_count": 2,
        "fit_warning": True,
    }


async def test_editor_pdf_preview_failure_still_maps_to_500(editor_setup, monkeypatch):
    client, gen = editor_setup

    def broken_render(**kwargs):
        raise RuntimeError("no fonts")

    monkeypatch.setattr("resumer_core.render.fit_and_render_pdf", broken_render)

    res = await client.post(f"/generate/{gen.id}/render-pdf-preview", json={"resume": RESUME})
    assert res.status_code == 500
    assert res.json()["detail"] == "Preview render failed: no fonts"


async def test_editor_detect_orphans_runs_off_event_loop(editor_setup, monkeypatch):
    client, gen = editor_setup
    probe = LoopProbe()

    def fake_detect(**kwargs):
        probe.block()
        return {
            "success": True,
            "template_id": kwargs["template_id"],
            "font_size": 10.5,
            "page_count": 1,
            "target_pages": 1,
            "fits_target": True,
            "has_orphans": False,
            "orphan_count": 0,
            "orphans": [],
            "actionable_instructions_for_ai": "",
        }

    monkeypatch.setattr("resumer_core.render.detect_resume_orphans", fake_detect)

    res, _ = await asyncio.gather(
        client.post(f"/generate/{gen.id}/detect-orphans", json={}),
        probe.release_when_started(),
    )

    assert res.status_code == 200, res.text
    assert probe.ran_on_loop_thread is False
    assert probe.released_by_loop is True, "orphan detection blocked the event loop"
    assert res.json()["generation_id"] == str(gen.id)
