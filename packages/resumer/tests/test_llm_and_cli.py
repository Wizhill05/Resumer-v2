"""Tests for telemetry allowlist, BYOK LLM loop, and CLI commands."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from resumer import cli, telemetry, tools
from resumer.cloud import CloudClient, Credentials, save_credentials
from resumer.llm import LLMError, generate_resume_byok, resolve_model_spec
from resumer.store import LocalStore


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
            ["Computes population stability index across 40 production model features every hour."],
        ),
    ]:
        tools.call_tool(
            ctx,
            "add_project",
            {"name": name, "description": desc, "technologies": techs, "bullet_points": bullets},
        )


def test_telemetry_allowlist_and_disable_flags(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    store = LocalStore(home=tmp_path / "r")
    try:
        # Disabled flags
        assert telemetry.telemetry_status(store, env={"RESUMER_TELEMETRY": "0", "RESUMER_POSTHOG_KEY": "k"})[0] is False
        assert telemetry.telemetry_status(store, env={"DO_NOT_TRACK": "1", "RESUMER_POSTHOG_KEY": "k"})[0] is False
        # The public project key is baked in; an explicit empty override disables sending.
        assert telemetry.telemetry_status(store, env={"RESUMER_POSTHOG_KEY": ""})[0] is False
        assert telemetry.get_posthog_key({}).startswith("phc_")

        store.set_kv("telemetry_enabled", False)
        assert telemetry.telemetry_status(store, env={"RESUMER_POSTHOG_KEY": "k"})[0] is False

        store.set_kv("telemetry_enabled", True)
        assert telemetry.telemetry_status(store, env={"RESUMER_POSTHOG_KEY": "k"}) == (True, "enabled")

        # Strict allowlist strips any sensitive / unknown keys
        payload = telemetry.build_event_payload(
            "cli_command",
            distinct_id="install-123",
            api_key="phc_test",
            env={"RESUMER_AGENT": "claude-code"},
            properties={
                "command": "generate",
                "success": True,
                "error_code": None,
                "duration_ms": 420,
                "template_id": "personal-classic",
                "resume_text": "SECRET RESUME",
                "job_description": "SECRET JD",
                "email": "user@example.com",
                "file_path": "/home/user/secret.pdf",
                "error_message": "sensitive path",
            },
        )
        assert payload is not None
        props = payload["properties"]
        allowed = telemetry.COMMON_PROPERTIES_ALLOWLIST | telemetry.EVENT_PROPERTY_ALLOWLIST["cli_command"]
        assert set(props.keys()) <= allowed
        assert props["$process_person_profile"] is False
        assert "resume_text" not in props
        assert "email" not in props
        assert "file_path" not in props
        assert "error_message" not in props

        # Unknown event is rejected
        assert telemetry.build_event_payload("arbitrary_event", distinct_id="x", api_key="k") is None

        # capture_event posts via httpx and never raises even if transport errors
        sent: list[dict] = []

        def fake_post(url: str, *, json: dict, timeout: float):
            sent.append({"url": url, "json": json, "timeout": timeout})
            return httpx.Response(200)

        monkeypatch.setattr(httpx, "post", fake_post)
        ok = telemetry.capture_event(
            "mcp_tool",
            store=store,
            env={"RESUMER_POSTHOG_KEY": "phc_test"},
            properties={"tool": "profile_get", "success": True, "duration_ms": 12, "client": "cursor"},
            wait=True,
        )
        assert ok is True
        assert len(sent) == 1
        assert sent[0]["url"] == "https://us.i.posthog.com/i/v0/e/"
        assert set(sent[0]["json"]["properties"].keys()) <= (
            telemetry.COMMON_PROPERTIES_ALLOWLIST | telemetry.EVENT_PROPERTY_ALLOWLIST["mcp_tool"]
        )
    finally:
        store.close()


def test_resolve_model_spec_priority_and_errors() -> None:
    s1 = resolve_model_spec(
        env={"ANTHROPIC_API_KEY": "a", "OPENAI_API_KEY": "o", "GEMINI_API_KEY": "g"}
    )
    assert s1.provider == "anthropic" and s1.model == "claude-sonnet-5-5"

    s2 = resolve_model_spec(env={"OPENAI_API_KEY": "o", "GEMINI_API_KEY": "g"})
    assert s2.provider == "openai" and s2.model == "gpt-5.1"

    s3 = resolve_model_spec(env={"GOOGLE_API_KEY": "g"})
    assert s3.provider == "gemini" and s3.model == "gemini-3-flash"

    s4 = resolve_model_spec("openai:gpt-4o", env={"OPENAI_API_KEY": "o"})
    assert s4.provider == "openai" and s4.model == "gpt-4o"

    # Ollama fallback when reachable
    ollama_transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"models": []}))
    s5 = resolve_model_spec(env={}, transport=ollama_transport)
    assert s5.provider == "ollama"

    # Nothing available -> clear error naming env vars and --cloud
    dead_transport = httpx.MockTransport(lambda req: (_ for _ in ()).throw(httpx.ConnectError("refused")))
    with pytest.raises(LLMError) as exc:
        resolve_model_spec(env={}, transport=dead_transport)
    msg = str(exc.value)
    assert "ANTHROPIC_API_KEY" in msg and "OPENAI_API_KEY" in msg and "--cloud" in msg


def test_byok_generate_with_fake_llm_loop(tmp_path: Path) -> None:
    store = LocalStore(home=tmp_path / "r")
    ctx = tools.ToolContext(store=store, env={"OPENAI_API_KEY": "sk-test"})
    try:
        _populate_ready_profile(ctx)
        calls = {"n": 0}

        def llm_handler(request: httpx.Request) -> httpx.Response:
            calls["n"] += 1
            if calls["n"] == 1:
                draft = {
                    "job_analysis": {"job_title": "Senior Backend Engineer", "company": "Northwind", "extracted_skills": ["Python", "FastAPI"]},
                    "summary": "Backend engineer experienced with Python, FastAPI, PostgreSQL, and Kubernetes.",
                    "skills": {
                        "Languages": ["Python", "SQL", "Bash"],
                        "Backend": ["FastAPI", "PostgreSQL", "Redis"],
                        "Cloud": ["Docker", "Kubernetes", "AWS"],
                        "Data": ["Kafka", "Airflow", "gRPC"],
                    },
                    "experiences": [
                        {
                            "source_id": "exp_1",
                            "bullet_points": [
                                "Rebuilt pricing API.",  # Intentional short orphan on round 1
                                "Introduced **Redis** read-through caching and query plans review across core endpoints, lowering database CPU usage by 45% in production.",
                                "Moved 14 production services to **Kubernetes** on **AWS** using automated Terraform modules and continuous GitHub Actions deployment pipelines.",
                            ],
                        },
                        {
                            "source_id": "exp_2",
                            "bullet_points": [
                                "Built resilient Kafka consumers streaming 12M lab events per day into our PostgreSQL analytics warehouse for real-time reporting.",
                                "Wrote Airflow DAGs for nightly claims reconciliation across billing pipelines, replacing a slow manual 6-hour engineering operations task.",
                                "Added Prometheus metrics and Grafana alerting dashboards across every patient-facing backend API service to cut incident resolution time.",
                            ],
                        },
                    ],
                    "projects": [
                        {
                            "source_id": "proj_1",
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
                            "source_id": "proj_2",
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
                content = f"```json\n{json.dumps(draft)}\n```"
            else:
                revisions = {
                    "revisions": [
                        {
                            "path": "experiences[0].bullet_points[0]",
                            "text": "Rebuilt the shipment-pricing API in **FastAPI** and **PostgreSQL**, cutting p95 latency from 820ms to 140ms for 3,000 requests every single second.",
                        }
                    ]
                }
                content = json.dumps(revisions)
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

        progress: list[str] = []
        result = generate_resume_byok(
            ctx,
            job_description="Hiring Senior Backend Engineer for Python FastAPI PostgreSQL Redis Kubernetes AWS.",
            template_id="personal-classic",
            model="openai:gpt-5.1",
            transport=httpx.MockTransport(llm_handler),
            echo=progress.append,
        )
        assert result["status"] == "completed"
        assert calls["n"] >= 2
        assert Path(result["pdf_path"]).exists()
        assert Path(result["png_paths"][0]).exists()
        assert any("Evaluation 1:" in line for line in progress)
    finally:
        store.close()


def test_cli_smoke_commands_and_cloud_generate(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    home = tmp_path / "r"
    env = {"RESUMER_HOME": str(home), "RESUMER_TELEMETRY": "0", "PATH": ""}

    # --version & templates & doctor
    assert cli.main(["--version"], home=home, env=env) == 0
    assert "resumer 0.1.0" in capsys.readouterr().out

    assert cli.main(["templates", "--json"], home=home, env=env) == 0
    tmpls = json.loads(capsys.readouterr().out)
    assert len(tmpls) == 2

    assert cli.main(["doctor", "--json"], home=home, env=env) == 0
    doc_out = json.loads(capsys.readouterr().out)
    assert doc_out["ok"] is True

    # telemetry off/on/status
    assert cli.main(["telemetry", "off", "--json"], home=home, env=env) == 0
    assert json.loads(capsys.readouterr().out)["enabled"] is False

    # profile import json, show, export
    sample_doc = {
        "schema_version": 1,
        "contact": {
            "full_name": "Priya Raman",
            "email": "priya@example.com",
            "github_url": "https://github.com/priya",
        },
        "summary": "Backend engineer.",
        "skills": ["Python", "FastAPI", "PostgreSQL"],
        "experiences": [
            {
                "id": "11111111-1111-1111-1111-111111111111",
                "role": "Senior Engineer",
                "organization": "Lattice Freight",
                "bullet_points": ["Built FastAPI services."],
                "sort_order": 0,
            },
            {
                "id": "22222222-2222-2222-2222-222222222222",
                "role": "Engineer",
                "organization": "Brightline",
                "bullet_points": ["Built Kafka consumers."],
                "sort_order": 1,
            },
        ],
        "projects": [
            {
                "id": "33333333-3333-3333-3333-333333333333",
                "name": "FeatureLake",
                "description": "Feature store",
                "bullet_points": ["Served 25K RPS."],
                "sort_order": 0,
            },
            {
                "id": "44444444-4444-4444-4444-444444444444",
                "name": "QueryScope",
                "description": "Query checker",
                "bullet_points": ["Checked 300 queries."],
                "sort_order": 1,
            },
            {
                "id": "55555555-5555-5555-5555-555555555555",
                "name": "Driftwatch",
                "description": "Drift monitor",
                "bullet_points": ["Monitored 40 features."],
                "sort_order": 2,
            },
        ],
        "education": [],
        "extracurriculars": [],
    }
    prof_file = tmp_path / "profile.json"
    prof_file.write_text(json.dumps(sample_doc), encoding="utf-8")
    assert cli.main(["profile", "import", str(prof_file), "--json"], home=home, env=env) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    # brief + render (pipeline-shape) + generations list
    brief_file = tmp_path / "brief.json"
    assert cli.main(["brief", "--jd", "Python backend engineer", "-o", str(brief_file), "--json"], home=home, env=env) == 0
    brief = json.loads(capsys.readouterr().out)
    assert brief_file.exists() and brief["generation_id"]

    resume_file = tmp_path / "tailored.json"
    resume_file.write_text(
        json.dumps(
            {
                "summary": "Backend engineer.",
                "skills": {"Languages": ["Python", "SQL"], "Backend": ["FastAPI"]},
                "experiences": [
                    {"role": "Senior Engineer", "organization": "Lattice Freight", "bullet_points": ["Built FastAPI services."]}
                ],
                "projects": [
                    {"name": "FeatureLake", "project_summary": "Feature store", "bullet_points": ["Served 25K RPS."]}
                ],
                "education": [],
                "extracurriculars": [],
            }
        ),
        encoding="utf-8",
    )
    out_pdf = tmp_path / "out.pdf"
    assert cli.main(["render", str(resume_file), "-o", str(out_pdf), "--png", "--json"], home=home, env=env) == 0
    rendered = json.loads(capsys.readouterr().out)
    assert out_pdf.exists() and Path(rendered["png_paths"][0]).exists()

    # tool escape hatch error -> exit 1 + JSON error
    assert cli.main(["tool", "unknown_tool", "--json"], home=home, env=env) == 1
    err_json = json.loads(capsys.readouterr().out)
    assert err_json["ok"] is False and err_json["error"]["code"] == "unknown_tool"

    # invalid JSON args -> exit 2
    assert cli.main(["tool", "profile_get", "--args", "{bad", "--json"], home=home, env=env) == 2
    usage_json = json.loads(capsys.readouterr().out)
    assert usage_json["ok"] is False and usage_json["error"]["code"] == "usage_error"

    # generate --cloud with mock CloudClient
    save_credentials(home, Credentials(api_url="https://api.resumer.buzz", token="rsm_tok"))
    poll_count = {"n": 0}

    def cloud_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/sync/profile":
            body = json.loads(request.content)
            return httpx.Response(200, json={"revision": "rev-1", "updated_at": "2026-01-01T00:00:00Z", "document": body["document"], "stats": {"created": 0, "updated": 1, "deleted": 0}})
        if request.method == "POST" and request.url.path == "/generate":
            return httpx.Response(202, json={"id": "cloud-g1", "status": "queued", "created_at": "2026-01-01T00:00:00Z"})
        if request.method == "GET" and request.url.path == "/generate/cloud-g1":
            poll_count["n"] += 1
            return httpx.Response(200, json={"id": "cloud-g1", "status": "completed", "job_title": "Backend", "company": "Acme"})
        if request.method == "GET" and request.url.path == "/generate/cloud-g1/download":
            return httpx.Response(200, content=b"%PDF-1.4 cloud")
        if request.method == "GET" and request.url.path == "/sync/generations":
            return httpx.Response(200, json={"items": [{"id": "cloud-g1", "resume_json": {"summary": "Cloud"}}], "next_cursor": None})
        return httpx.Response(404)

    cloud_pdf = tmp_path / "cloud.pdf"
    code = cli.main(
        ["generate", "--cloud", "--jd", "Backend engineer", "--prefer", "local", "-o", str(cloud_pdf), "--json"],
        home=home,
        env=env,
        cloud_client_factory=lambda url, tok: CloudClient(api_url=url, token=tok, transport=httpx.MockTransport(cloud_handler)),
    )
    assert code == 0
    cloud_out = json.loads(capsys.readouterr().out)
    assert cloud_out["cloud_id"] == "cloud-g1"
    assert cloud_pdf.read_bytes() == b"%PDF-1.4 cloud"


def test_cli_subprocess_entrypoint(tmp_path: Path) -> None:
    proc = subprocess.run(
        [sys.executable, "-m", "resumer.cli", "--version"],
        capture_output=True,
        text=True,
        env={**os.environ, "RESUMER_HOME": str(tmp_path), "RESUMER_TELEMETRY": "0"},
        check=False,
    )
    assert proc.returncode == 0
    assert "resumer 0.1.0" in proc.stdout


def test_provider_payloads_omit_unsupported_sampling_params() -> None:
    """claude-sonnet-5-5 and GPT-5 models reject non-default temperatures with HTTP 400."""
    from resumer.llm import ModelSpec, invoke_json_chat

    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        if request.url.host == "api.anthropic.com":
            return httpx.Response(200, json={"content": [{"type": "text", "text": '{"ok": true}'}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"ok": true}'}}]})

    transport = httpx.MockTransport(handler)
    kwargs = {"system_prompt": "Return JSON.", "messages": [{"role": "user", "content": "JSON please"}], "transport": transport}
    invoke_json_chat(ModelSpec("anthropic", "claude-sonnet-5-5", api_key="k"), **kwargs)
    invoke_json_chat(ModelSpec("openai", "gpt-5.1", api_key="k"), **kwargs)
    invoke_json_chat(ModelSpec("ollama", "llama3.3", base_url="http://localhost:11434"), **kwargs)

    anthropic_body, openai_body, ollama_body = seen
    assert "temperature" not in anthropic_body and anthropic_body["max_tokens"] >= 16000
    assert "temperature" not in openai_body
    assert ollama_body["temperature"] == 0.2


def test_ollama_host_without_scheme_is_normalized() -> None:
    from resumer.llm import _ollama_host

    assert _ollama_host({"OLLAMA_HOST": "0.0.0.0:11434"}) == "http://0.0.0.0:11434"
    assert _ollama_host({"OLLAMA_HOST": "https://ollama.example/"}) == "https://ollama.example"


def test_telemetry_drops_non_template_shaped_template_ids() -> None:
    ok = telemetry.build_event_payload(
        "cli_command", distinct_id="d", api_key="k", properties={"template_id": "personal-classic"}, env={}
    )
    assert ok is not None and ok["properties"]["template_id"] == "personal-classic"
    bad = telemetry.build_event_payload(
        "cli_command", distinct_id="d", api_key="k", properties={"template_id": "/home/me/My Resume.json"}, env={}
    )
    assert bad is not None and "template_id" not in bad["properties"]


def test_cli_generate_cloud_network_error_is_a_json_error_not_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "r"
    env = {"RESUMER_HOME": str(home), "RESUMER_TELEMETRY": "0", "PATH": ""}
    save_credentials(home, Credentials(api_url="https://api.resumer.buzz", token="rsm_tok"))
    monkeypatch.setattr(cli.time, "sleep", lambda _s: None)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/sync/profile":
            body = json.loads(request.content)
            return httpx.Response(200, json={"revision": "rev-1", "updated_at": None, "document": body["document"], "stats": {}})
        if request.method == "POST" and request.url.path == "/generate":
            return httpx.Response(200, json={"id": "cloud-g2", "status": "pending", "created_at": "2026-01-01T00:00:00Z"})
        raise httpx.ConnectError("connection reset", request=request)

    code = cli.main(
        ["generate", "--cloud", "--jd", "Backend engineer", "--prefer", "local", "--json"],
        home=home,
        env=env,
        cloud_client_factory=lambda url, tok: CloudClient(api_url=url, token=tok, transport=httpx.MockTransport(handler)),
    )
    assert code == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and out["error"]["code"] == "network_error"
