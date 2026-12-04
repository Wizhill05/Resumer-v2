"""Tests for resumer.cloud (credentials, CloudClient, errors, and device login flow)."""

from __future__ import annotations

import json
from pathlib import Path
import stat
import webbrowser

import httpx
import pytest

from resumer import __version__
from resumer.cloud import (
    DEFAULT_API_URL,
    CloudClient,
    CloudError,
    Credentials,
    clear_credentials,
    credentials_path,
    load_credentials,
    login_flow,
    resolve_api_url,
    resolve_token,
    save_credentials,
)


def test_credentials_save_load_clear_and_mode_0600(tmp_path: Path) -> None:
    resumer_home = tmp_path / ".resumer"
    assert load_credentials(resumer_home, env={}) is None

    creds = Credentials(
        api_url="https://api.resumer.buzz",
        token="rsm_secret_token_123",
        token_id="tok-1",
        user={"id": "u-1", "email": "a@example.com", "name": "Aryan"},
        created_at="2026-01-01T00:00:00+00:00",
    )
    save_credentials(resumer_home, creds)

    cpath = credentials_path(resumer_home)
    assert cpath.exists()
    mode = stat.S_IMODE(cpath.stat().st_mode)
    assert mode == 0o600

    loaded = load_credentials(resumer_home, env={})
    assert loaded == creds

    # Env overrides take precedence over saved credentials
    override_env = {
        "RESUMER_TOKEN": "rsm_override",
        "RESUMER_API_URL": "https://staging.resumer.buzz/",
    }
    overridden = load_credentials(resumer_home, env=override_env)
    assert overridden is not None
    assert overridden.token == "rsm_override"
    assert overridden.api_url == "https://staging.resumer.buzz"
    assert resolve_api_url(resumer_home, override_env) == "https://staging.resumer.buzz"
    assert resolve_token(resumer_home, override_env) == "rsm_override"

    # Clear removes file cleanly and is idempotent
    clear_credentials(resumer_home)
    assert not cpath.exists()
    clear_credentials(resumer_home)

    # Env-only token without file still loads
    env_only = load_credentials(resumer_home, env={"RESUMER_TOKEN": "rsm_env_only"})
    assert env_only is not None
    assert env_only.token == "rsm_env_only"
    assert env_only.api_url == DEFAULT_API_URL


def test_cloud_client_headers_and_endpoints() -> None:
    seen_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(request)
        if request.url.path == "/cli-auth/whoami":
            return httpx.Response(200, json={"user": {"email": "a@example.com"}})
        if request.url.path == "/cli-auth/logout":
            return httpx.Response(204)
        if request.url.path == "/sync/profile" and request.method == "GET":
            return httpx.Response(200, json={"revision": "abc", "updated_at": None, "document": {}})
        if request.url.path == "/sync/profile" and request.method == "POST":
            return httpx.Response(200, json={"revision": "def", "stats": {"created": 1}})
        if request.url.path == "/sync/generations" and request.method == "GET":
            return httpx.Response(200, json={"items": [], "next_cursor": None})
        if request.url.path == "/sync/generations" and request.method == "POST":
            return httpx.Response(201, json={"id": "g1", "created": True, "pdf_path": "/generate/g1/download"})
        if request.url.path == "/generate" and request.method == "POST":
            return httpx.Response(201, json={"id": "g2", "status": "queued"})
        if request.url.path == "/generate/g2" and request.method == "GET":
            return httpx.Response(200, json={"id": "g2", "status": "completed"})
        if request.url.path == "/generate/summary":
            return httpx.Response(200, json={"limit": 5, "used": 1, "remaining": 4})
        if request.url.path == "/generate/g2/download":
            return httpx.Response(302, headers={"Location": "https://r2.example.com/resume.pdf"})
        if str(request.url) == "https://r2.example.com/resume.pdf":
            return httpx.Response(200, content=b"%PDF-1.4 sample")
        return httpx.Response(404, json={"detail": "not found"})

    client = CloudClient(
        "https://api.resumer.buzz",
        token="rsm_abc",
        transport=httpx.MockTransport(handler),
    )
    try:
        assert client.whoami()["user"]["email"] == "a@example.com"
        assert client.get_profile()["revision"] == "abc"
        assert client.put_profile({"schema_version": 1}, "abc")["revision"] == "def"
        assert client.list_generations(since="2026-01-01T00:00:00Z", limit=10)["items"] == []
        assert client.push_generation({"local_id": "loc1"})["created"] is True
        assert client.start_generation({"template_id": "personal-classic"})["id"] == "g2"
        assert client.get_generation("g2")["status"] == "completed"
        assert client.generation_summary()["remaining"] == 4
        assert client.download("/generate/g2/download") == b"%PDF-1.4 sample"
        client.logout()
    finally:
        client.close()

    first = seen_requests[0]
    assert first.headers["user-agent"] == f"resumer-cli/{__version__}"
    assert first.headers["authorization"] == "Bearer rsm_abc"


def test_cloud_client_errors_and_revision_conflict() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/sync/profile":
            return httpx.Response(
                409,
                json={
                    "detail": {
                        "code": "revision_conflict",
                        "message": "Cloud profile changed",
                        "revision": "rev-cloud",
                        "document": {"schema_version": 1},
                    }
                },
            )
        if request.url.path == "/cli-auth/whoami":
            return httpx.Response(429, json={"detail": {"code": "rate_limited", "message": "Slow down"}})
        if request.url.path == "/generate/summary":
            return httpx.Response(503, text="Service unavailable")
        raise httpx.ConnectError("connection refused", request=request)

    client = CloudClient(
        "https://api.resumer.buzz",
        token="rsm_abc",
        transport=httpx.MockTransport(handler),
    )
    try:
        with pytest.raises(CloudError) as conflict_exc:
            client.put_profile({"schema_version": 1}, "rev-old")
        assert conflict_exc.value.code == "revision_conflict"
        assert conflict_exc.value.status == 409
        assert conflict_exc.value.detail["revision"] == "rev-cloud"

        with pytest.raises(CloudError) as rate_exc:
            client.whoami()
        assert rate_exc.value.code == "rate_limited"
        assert rate_exc.value.status == 429

        with pytest.raises(CloudError) as http_exc:
            client.generation_summary()
        assert http_exc.value.code == "http_503"
        assert http_exc.value.status == 503

        with pytest.raises(CloudError) as net_exc:
            client.get_generation("g1")
        assert net_exc.value.code == "network_error"
        assert net_exc.value.status is None
    finally:
        client.close()


def test_login_flow_pending_slow_down_approved(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    poll_responses = iter([
        {"status": "authorization_pending", "interval": 5},
        {"status": "slow_down"},  # no interval -> +5s -> 10
        {
            "status": "approved",
            "access_token": "rsm_live_token",
            "token_type": "bearer",
            "token_id": "tok-99",
            "user": {"id": "u-9", "email": "aryan@resumer.buzz", "name": "Aryan"},
            "api_url": "https://api.resumer.buzz",
        },
    ])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/cli-auth/device":
            return httpx.Response(
                200,
                json={
                    "device_code": "dev-code-xyz",
                    "user_code": "BCDF-GHJK",
                    "verification_uri": "https://resumer.buzz/cli-auth",
                    "verification_uri_complete": "https://resumer.buzz/cli-auth?code=BCDF-GHJK",
                    "expires_in": 600,
                    "interval": 5,
                },
            )
        if request.url.path == "/cli-auth/poll":
            assert json.loads(request.content)["device_code"] == "dev-code-xyz"
            return httpx.Response(200, json=next(poll_responses))
        return httpx.Response(404)

    opened_urls: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened_urls.append(url) or True)

    sleeps: list[float] = []
    messages: list[str] = []
    resumer_home = tmp_path / ".resumer"

    client = CloudClient("https://api.resumer.buzz", transport=httpx.MockTransport(handler))
    try:
        creds = login_flow(
            client,
            home=resumer_home,
            open_browser=True,
            echo=messages.append,
            sleep=sleeps.append,
            device_name="test-laptop",
        )
    finally:
        client.close()

    assert sleeps == [5, 5, 10]
    assert opened_urls == ["https://resumer.buzz/cli-auth?code=BCDF-GHJK"]
    assert any("BCDF-GHJK" in m and "https://resumer.buzz/cli-auth?code=BCDF-GHJK" in m for m in messages)
    assert creds.token == "rsm_live_token"
    assert creds.token_id == "tok-99"
    assert creds.user["email"] == "aryan@resumer.buzz"

    saved = load_credentials(resumer_home, env={})
    assert saved is not None
    assert saved.token == "rsm_live_token"


@pytest.mark.parametrize("terminal_status", ["access_denied", "expired_token"])
def test_login_flow_denied_and_expired_no_browser(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    terminal_status: str,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/cli-auth/device":
            return httpx.Response(
                200,
                json={
                    "device_code": "dev-1",
                    "user_code": "WXYZ-1234",
                    "verification_uri": "https://resumer.buzz/cli-auth",
                    "verification_uri_complete": "https://resumer.buzz/cli-auth?code=WXYZ-1234",
                    "expires_in": 60,
                    "interval": 5,
                },
            )
        return httpx.Response(200, json={"status": terminal_status})

    opened: list[str] = []
    monkeypatch.setattr(webbrowser, "open", lambda url: opened.append(url) or True)

    resumer_home = tmp_path / ".resumer"
    client = CloudClient("https://api.resumer.buzz", transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(CloudError) as exc_info:
            login_flow(
                client,
                home=resumer_home,
                open_browser=False,
                echo=lambda _: None,
                sleep=lambda _: None,
                device_name="test-host",
            )
        assert exc_info.value.code == terminal_status
    finally:
        client.close()

    assert opened == []
    assert load_credentials(resumer_home, env={}) is None


def test_put_profile_409_without_detail_code_still_raises_revision_conflict() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(409, json={"detail": "conflict"})

    client = CloudClient(
        "https://api.resumer.buzz",
        token="rsm_abc",
        transport=httpx.MockTransport(handler),
    )
    try:
        with pytest.raises(CloudError) as exc_info:
            client.put_profile({"schema_version": 1}, "rev-1")
        assert exc_info.value.code == "revision_conflict"
        assert exc_info.value.status == 409
        assert exc_info.value.detail == "conflict"
    finally:
        client.close()

