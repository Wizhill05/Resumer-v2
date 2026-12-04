"""Tests for LocalStore, unified tool registry, PDF import, tailor loop, and cloud sync."""

from __future__ import annotations

import json
import os
import sqlite3
import stat
from pathlib import Path

import httpx
import pytest
import weasyprint

from resumer import tools
from resumer.cloud import CloudClient, Credentials, save_credentials
from resumer.store import LocalStore
from resumer_core.schemas.profile import EMPTY_PROFILE_REVISION, ProfileDocument, profile_revision


def _populate_ready_profile(ctx: tools.ToolContext) -> None:
    tools.call_tool(
        ctx,
        "profile_update",
        {
            "contact": {
                "full_name": "Priya Raman",
                "email": "priya@example.com",
                "phone": "+1 415 555 0142",
                "location": "Oakland, CA",
                "github_url": "https://github.com/priya",
                "linkedin_url": "https://linkedin.com/in/priya",
            },
            "summary": "Backend engineer focused on Python APIs and distributed systems.",
            "skills": ["Python", "SQL", "FastAPI", "PostgreSQL", "Redis", "Docker", "Kubernetes", "AWS"],
        },
    )
    for role, org, bullets in [
        (
            "Senior Software Engineer",
            "Lattice Freight",
            [
                "Rebuilt the shipment-pricing API in FastAPI and PostgreSQL, cutting p95 latency from 820ms to 140ms for 3,000 RPS.",
                "Introduced Redis read-through caching and query plans review, lowering database CPU usage by 45%.",
                "Moved 14 services to Kubernetes on AWS with Terraform modules and GitHub Actions deployment pipelines.",
            ],
        ),
        (
            "Software Engineer",
            "Brightline Health",
            [
                "Built Kafka consumers that streamed 12M lab events per day into the analytics data warehouse.",
                "Wrote Airflow DAGs for nightly claims reconciliation, replacing a manual 6-hour operations process.",
                "Added Prometheus metrics and Grafana dashboards for every patient-facing backend API service.",
            ],
        ),
    ]:
        tools.call_tool(
            ctx,
            "add_experience",
            {
                "role": role,
                "organization": org,
                "location": "San Francisco, CA",
                "start_date": "2020-01-01",
                "end_date": None,
                "bullet_points": bullets,
            },
        )
    for name, desc, techs, bullets in [
        (
            "FeatureLake",
            "Open-source feature store serving ML features over gRPC with Redis caching.",
            ["Python", "gRPC", "Redis", "PostgreSQL"],
            [
                "Serves 25K feature lookups per second on a single node with 4ms p99 response latency.",
                "Implemented point-in-time joins for training sets backed by partitioned PostgreSQL tables.",
            ],
        ),
        (
            "QueryScope",
            "Postgres query regression checker running automatically in CI pipelines.",
            ["Python", "PostgreSQL", "GitHub Actions"],
            [
                "Captures EXPLAIN plans for 300 critical queries and fails builds on 2x cost regressions.",
                "Adopted by 3 engineering teams at Lattice Freight to catch slow migrations before deploy.",
            ],
        ),
        (
            "Driftwatch",
            "Model drift monitor for tabular ML pipelines with Prometheus alerting.",
            ["Python", "FastAPI", "Prometheus"],
            [
                "Computes population stability index across 40 production model features every hour.",
            ],
        ),
    ]:
        tools.call_tool(
            ctx,
            "add_project",
            {
                "name": name,
                "description": desc,
                "technologies": techs,
                "bullet_points": bullets,
            },
        )
    tools.call_tool(
        ctx,
        "add_education",
        {
            "degree": "B.S. in Computer Science",
            "institution": "University of Washington",
            "location": "Seattle, WA",
            "start_date": "2014-09-01",
            "end_date": "2018-06-01",
            "gpa": "3.8/4.0",
        },
    )


def test_store_permissions_wal_and_migrations(tmp_path: Path) -> None:
    home = tmp_path / "resumer-home"
    store = LocalStore(home=home)
    try:
        mode = stat.S_IMODE(home.stat().st_mode)
        assert mode == 0o700
        assert store.db_path.exists()

        conn = sqlite3.connect(str(store.db_path))
        try:
            assert conn.execute("PRAGMA user_version;").fetchone()[0] == 1
            assert conn.execute("PRAGMA journal_mode;").fetchone()[0].lower() == "wal"
        finally:
            conn.close()

        stored = store.get_profile()
        assert stored.revision == EMPTY_PROFILE_REVISION
        assert stored.document == ProfileDocument()
    finally:
        store.close()


def test_profile_crud_tools_and_partial_merge(tmp_path: Path) -> None:
    store = LocalStore(home=tmp_path / "r")
    ctx = tools.ToolContext(store=store, env={})
    try:
        r1 = tools.call_tool(
            ctx,
            "profile_update",
            {
                "contact": {"full_name": "Ada Lovelace", "email": "ada@example.com"},
                "skills": ["Python", "python", "Math", "SQL"],
            },
        )
        assert r1["document"]["contact"]["full_name"] == "Ada Lovelace"
        assert r1["document"]["skills"] == ["Python", "Math", "SQL"]

        # Partial contact update keeps full_name intact
        r2 = tools.call_tool(ctx, "profile_update", {"contact": {"github_url": "https://github.com/ada"}})
        assert r2["document"]["contact"]["full_name"] == "Ada Lovelace"
        assert r2["document"]["contact"]["github_url"] == "https://github.com/ada"
        assert r2["revision"] == profile_revision(ProfileDocument.model_validate(r2["document"]))

        # Add / update / delete each section type
        exp = tools.call_tool(
            ctx,
            "add_experience",
            {"role": "Engineer", "organization": "Acme", "bullet_points": ["Built APIs."]},
        )
        exp_id = exp["entry"]["id"]
        exp_u = tools.call_tool(ctx, "update_experience", {"id": exp_id, "role": "Senior Engineer"})
        assert exp_u["entry"]["role"] == "Senior Engineer"
        assert exp_u["entry"]["organization"] == "Acme"
        exp_d = tools.call_tool(ctx, "delete_experience", {"id": exp_id})
        assert exp_d["deleted"] == exp_id

        proj = tools.call_tool(ctx, "add_project", {"name": "Engine", "description": "Fast"})
        proj_id = proj["entry"]["id"]
        assert tools.call_tool(ctx, "update_project", {"id": proj_id, "name": "Engine v2"})["entry"]["name"] == "Engine v2"
        assert tools.call_tool(ctx, "delete_project", {"id": proj_id})["deleted"] == proj_id

        edu = tools.call_tool(ctx, "add_education", {"degree": "BS", "institution": "MIT"})
        edu_id = edu["entry"]["id"]
        assert tools.call_tool(ctx, "update_education", {"id": edu_id, "gpa": "4.0"})["entry"]["gpa"] == "4.0"
        assert tools.call_tool(ctx, "delete_education", {"id": edu_id})["deleted"] == edu_id

        ext = tools.call_tool(ctx, "add_extracurricular", {"title": "Speaker", "organization": "PyCon"})
        ext_id = ext["entry"]["id"]
        assert tools.call_tool(ctx, "update_extracurricular", {"id": ext_id, "description": "Talk"})["entry"]["description"] == "Talk"
        assert tools.call_tool(ctx, "delete_extracurricular", {"id": ext_id})["deleted"] == ext_id

        with pytest.raises(tools.ToolError) as exc:
            tools.call_tool(ctx, "delete_experience", {"id": "nonexistent"})
        assert exc.value.code == "not_found"
    finally:
        store.close()


def test_import_pdf_extracts_text_and_detected_fields(tmp_path: Path) -> None:
    pdf_file = tmp_path / "sample.pdf"
    html = """
    <html><body>
      <h1>Priya Raman</h1>
      <p>priya@example.com | +1 415 555 0142 | https://github.com/priya</p>
      <h2>Experience</h2>
      <p>Senior Engineer at Lattice Freight</p>
      <h2>Skills</h2>
      <p>Python, FastAPI, PostgreSQL</p>
    </body></html>
    """
    pdf_file.write_bytes(weasyprint.HTML(string=html).write_pdf())

    store = LocalStore(home=tmp_path / "r")
    ctx = tools.ToolContext(store=store, env={})
    try:
        res = tools.call_tool(ctx, "import_pdf", {"path": str(pdf_file)})
        assert res["pages"] == 1
        assert "Priya Raman" in res["text"]
        assert "priya@example.com" in res["detected"]["emails"]
        assert "https://github.com/priya" in res["detected"]["urls"]
        assert any("Experience" in h for h in res["detected"]["headings"])
    finally:
        store.close()


def test_full_local_tailor_loop_and_artifacts(tmp_path: Path) -> None:
    store = LocalStore(home=tmp_path / "r")
    ctx = tools.ToolContext(store=store, env={})
    try:
        # Empty profile -> profile_not_ready
        with pytest.raises(tools.ToolError) as exc:
            tools.call_tool(ctx, "start_brief", {"job_description": "Hiring Python backend engineer."})
        assert exc.value.code == "profile_not_ready"

        templates = tools.call_tool(ctx, "list_templates")
        assert [t["id"] for t in templates] == ["personal-classic", "professional-sans"]

        _populate_ready_profile(ctx)
        brief = tools.call_tool(
            ctx,
            "start_brief",
            {
                "job_description": "Hiring Senior Backend Engineer for Python FastAPI PostgreSQL Redis Kubernetes AWS.",
                "template_id": "personal-classic",
                "job_title": "Senior Backend Engineer",
                "company": "Northwind",
                "creativity_mode": "proper",
            },
        )
        gen_id = brief["generation_id"]
        assert brief["next_tool"] == "evaluate_draft"

        candidate = brief["candidate_data"]
        exp_ids = [e["source_id"] for e in candidate["experiences"]]
        proj_ids = [p["source_id"] for p in candidate["projects"]]
        draft_payload = {
            "job_analysis": {"job_title": "Senior Backend Engineer", "company": "Northwind", "extracted_skills": ["Python", "FastAPI"]},
            "summary": "Backend engineer with deep Python, FastAPI, and PostgreSQL experience.",
            "skills": {
                "Languages": ["Python", "SQL", "Bash"],
                "Backend": ["FastAPI", "PostgreSQL", "Redis"],
                "Cloud": ["Docker", "Kubernetes", "AWS"],
                "Data": ["Kafka", "Airflow", "gRPC"],
            },
            "experiences": [
                {
                    "source_id": exp_ids[0],
                    "bullet_points": [
                        "Rebuilt the shipment-pricing API in **FastAPI** and **PostgreSQL**, cutting p95 latency from 820ms to 140ms for 3,000 requests every single second.",
                        "Introduced **Redis** read-through caching and query plans review across core endpoints, lowering database CPU utilization by 45% in production.",
                        "Moved 14 production services to **Kubernetes** on **AWS** using automated Terraform modules and continuous GitHub Actions deployment pipelines.",
                    ],
                },
                {
                    "source_id": exp_ids[1],
                    "bullet_points": [
                        "Built resilient Kafka consumers streaming 12M lab events per day into our PostgreSQL analytics warehouse for real-time reporting.",
                        "Wrote Airflow DAGs for nightly claims reconciliation across billing pipelines, replacing a slow manual 6-hour engineering operations task.",
                        "Added Prometheus metrics and Grafana alerting dashboards across every patient-facing backend API service to cut incident resolution time.",
                    ],
                },
            ],
            "projects": [
                {
                    "source_id": proj_ids[0],
                    "project_summary": "ML Feature Store",
                    "description": "Open-source feature store serving ML features over gRPC with Redis caching.",
                    "technologies": ["Python", "gRPC", "Redis"],
                    "bullet_points": [
                        "Built a low-latency **Python** and **Redis** feature store serving 25K lookups per second on a single node at 4ms p99.",
                        "Implemented point-in-time joins for ML training datasets backed by partitioned **PostgreSQL** tables and gRPC endpoints.",
                        "Automated feature schema validation and integration test coverage in CI before every production container release.",
                    ],
                },
                {
                    "source_id": proj_ids[1],
                    "project_summary": "CI Query Checker",
                    "description": "Postgres query regression checker running automatically in CI pipelines.",
                    "technologies": ["Python", "PostgreSQL", "GitHub Actions"],
                    "bullet_points": [
                        "Captures **PostgreSQL** EXPLAIN plans for 300 critical queries and fails CI builds automatically on 2x query cost regressions.",
                        "Adopted by 3 engineering teams at Lattice Freight to catch slow database schema migrations cleanly before production deployment.",
                        "Published detailed query cost diffs directly on pull requests so reviewers spot sequential scans prior to merging.",
                    ],
                },
            ],
            "extracurriculars": [],
        }

        ev = tools.call_tool(ctx, "evaluate_draft", {"generation_id": gen_id, "resume_json": draft_payload})
        assert ev["status"] in ("needs_revision", "ready")

        orphans = tools.call_tool(ctx, "detect_orphans", {"generation_id": gen_id})
        assert "orphans" in orphans and "oversize" in orphans

        preview_draft = tools.call_tool(ctx, "render_preview", {"generation_id": gen_id, "pages": [1]})
        assert Path(preview_draft["pdf_path"]).exists()
        assert Path(preview_draft["png_paths"][0]).exists()

        final = tools.call_tool(ctx, "finalize_resume", {"generation_id": gen_id, "force": True})
        assert final["status"] == "completed"
        assert Path(final["pdf_path"]).exists()
        assert Path(final["markdown_path"]).exists()
        assert Path(final["png_paths"][0]).exists()
        assert (store.generation_dir(gen_id) / "draft.json").exists()

        gens = tools.call_tool(ctx, "list_generations", {"status": "completed"})
        assert len(gens) == 1
        assert gens[0]["id"] == gen_id

        detail = tools.call_tool(ctx, "get_generation", {"generation_id": gen_id, "include_brief": True})
        assert detail["status"] == "completed"
        assert "brief" in detail
    finally:
        store.close()


def test_sync_tools_with_mock_cloud(tmp_path: Path) -> None:
    home = tmp_path / "r"
    store = LocalStore(home=home)

    remote_state = {
        "revision": EMPTY_PROFILE_REVISION,
        "document": ProfileDocument().model_dump(mode="json"),
        "generations": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/cli-auth/whoami":
            return httpx.Response(200, json={"user": {"id": "u1", "email": "a@b.com", "name": "A"}})
        if request.method == "GET" and request.url.path == "/sync/profile":
            return httpx.Response(
                200,
                json={
                    "revision": remote_state["revision"],
                    "updated_at": "2026-01-01T00:00:00+00:00",
                    "document": remote_state["document"],
                },
            )
        if request.method == "POST" and request.url.path == "/sync/profile":
            body = json.loads(request.content)
            if not body["force"] and body["base_revision"] != remote_state["revision"] and not (
                body["base_revision"] is None and remote_state["revision"] == EMPTY_PROFILE_REVISION
            ):
                return httpx.Response(
                    409,
                    json={
                        "detail": {
                            "code": "revision_conflict",
                            "message": "Conflict",
                            "revision": remote_state["revision"],
                            "document": remote_state["document"],
                        }
                    },
                )
            doc = ProfileDocument.model_validate(body["document"])
            remote_state["document"] = doc.model_dump(mode="json")
            remote_state["revision"] = profile_revision(doc)
            return httpx.Response(
                200,
                json={
                    "revision": remote_state["revision"],
                    "updated_at": "2026-01-01T00:00:01+00:00",
                    "document": remote_state["document"],
                    "stats": {"created": 1, "updated": 0, "deleted": 0},
                },
            )
        if request.method == "GET" and request.url.path == "/sync/generations":
            return httpx.Response(200, json={"items": remote_state["generations"], "next_cursor": None})
        if request.method == "POST" and request.url.path == "/sync/generations":
            body = json.loads(request.content)
            cloud_id = f"cloud-{body['local_id']}"
            remote_state["generations"].append(
                {
                    "id": cloud_id,
                    "local_id": body["local_id"],
                    "origin": "local",
                    "template_id": body["template_id"],
                    "job_title": body.get("job_title"),
                    "company": body.get("company"),
                    "job_description": body["job_description"],
                    "creativity_mode": body["creativity_mode"],
                    "resume_json": body["resume_json"],
                    "font_size": 10.5,
                    "page_count": 1,
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "updated_at": "2026-01-01T00:00:00+00:00",
                    "completed_at": "2026-01-01T00:00:00+00:00",
                    "pdf_path": f"/generate/{cloud_id}/download",
                }
            )
            return httpx.Response(201, json={"id": cloud_id, "created": True, "pdf_path": f"/generate/{cloud_id}/download"})
        if request.method == "GET" and request.url.path.endswith("/download"):
            return httpx.Response(200, content=b"%PDF-1.4 mock")
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    ctx = tools.ToolContext(
        store=store,
        env={},
        cloud_client_factory=lambda url, tok: CloudClient(api_url=url, token=tok, transport=transport),
    )

    try:
        # Not logged in
        s0 = tools.call_tool(ctx, "sync_status")
        assert s0["logged_in"] is False

        save_credentials(home, Credentials(api_url="https://api.resumer.buzz", token="rsm_test"))
        tools.call_tool(ctx, "profile_update", {"contact": {"full_name": "Priya"}})

        s1 = tools.call_tool(ctx, "sync_status")
        assert s1["logged_in"] is True
        assert s1["profile"]["state"] == "local_ahead"

        pushed = tools.call_tool(ctx, "sync_push", {"what": "profile"})
        assert pushed["profile"]["revision"] == remote_state["revision"]

        s2 = tools.call_tool(ctx, "sync_status")
        assert s2["profile"]["state"] == "in_sync"

        # Remote advances
        remote_doc = ProfileDocument.model_validate(remote_state["document"])
        remote_doc.summary = "Updated on web"
        remote_state["document"] = remote_doc.model_dump(mode="json")
        remote_state["revision"] = profile_revision(remote_doc)

        # Remote also has a new cloud generation
        remote_state["generations"].append(
            {
                "id": "cloud-web-1",
                "local_id": None,
                "origin": "cloud",
                "template_id": "personal-classic",
                "job_title": "Staff Eng",
                "company": "WebCo",
                "job_description": "Build systems",
                "creativity_mode": "proper",
                "resume_json": {"summary": "Staff eng", "skills": {}, "experiences": [], "projects": [], "education": [], "extracurriculars": []},
                "font_size": 10.5,
                "page_count": 1,
                "created_at": "2026-01-02T00:00:00+00:00",
                "updated_at": "2026-01-02T00:00:00+00:00",
                "completed_at": "2026-01-02T00:00:00+00:00",
                "pdf_path": "/generate/cloud-web-1/download",
            }
        )

        pulled = tools.call_tool(ctx, "sync_pull", {"what": "all"})
        assert pulled["profile"]["revision"] == remote_state["revision"]
        assert pulled["generations"]["pulled"] == 1
        assert store.get_profile().document.summary == "Updated on web"
        pulled_gen = store.get_generation_by_cloud_id("cloud-web-1")
        assert pulled_gen is not None
        assert Path(pulled_gen["pdf_path"]).read_bytes() == b"%PDF-1.4 mock"
    finally:
        store.close()
