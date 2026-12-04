"""HTTP client and device-login helpers for the Resumer cloud API."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys
import time
from typing import Any, Callable, Mapping
import webbrowser

import httpx

from resumer import __version__

DEFAULT_API_URL = "https://api.resumer.buzz"
CREDENTIALS_FILENAME = "credentials.json"


class CloudError(Exception):
    """Error raised when a Resumer cloud API request fails."""

    def __init__(
        self,
        code: str,
        status: int | None = None,
        detail: Any = None,
    ) -> None:
        self.code = code
        self.status = status
        self.detail = detail
        message = self._format_message(code, status, detail)
        super().__init__(message)

    @staticmethod
    def _format_message(code: str, status: int | None, detail: Any) -> str:
        if isinstance(detail, dict) and detail.get("message"):
            text = str(detail["message"])
        elif isinstance(detail, str) and detail:
            text = detail
        else:
            text = code
        if status is not None:
            return f"[{code}] HTTP {status}: {text}"
        return f"[{code}] {text}"


@dataclass
class Credentials:
    """Stored CLI authentication credentials."""

    api_url: str
    token: str
    token_id: str | None = None
    user: dict[str, Any] = field(default_factory=dict)
    created_at: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "api_url": self.api_url,
            "token": self.token,
            "token_id": self.token_id,
            "user": dict(self.user),
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Credentials:
        return cls(
            api_url=str(data.get("api_url") or DEFAULT_API_URL).rstrip("/"),
            token=str(data["token"]),
            token_id=data.get("token_id"),
            user=dict(data.get("user") or {}),
            created_at=data.get("created_at"),
        )


def resolve_resumer_home(
    home: Path | str | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    """Return the Resumer data directory (`$RESUMER_HOME` or `~/.resumer`)."""
    if home is not None:
        return Path(home)
    active_env = os.environ if env is None else env
    override = (active_env.get("RESUMER_HOME") or "").strip()
    if override:
        return Path(override)
    return Path.home() / ".resumer"


def credentials_path(
    home: Path | str | None = None,
    env: Mapping[str, str] | None = None,
) -> Path:
    """Return the path to `credentials.json` inside the Resumer home dir."""
    return resolve_resumer_home(home, env) / CREDENTIALS_FILENAME


def resolve_api_url(
    home: Path | str | None = None,
    env: Mapping[str, str] | None = None,
) -> str:
    """Resolve the API base URL (`RESUMER_API_URL` > credentials.json > default)."""
    active_env = os.environ if env is None else env
    env_url = (active_env.get("RESUMER_API_URL") or "").strip()
    if env_url:
        return env_url.rstrip("/")
    creds = _read_credentials_file(credentials_path(home, active_env))
    if creds and creds.api_url:
        return creds.api_url.rstrip("/")
    return DEFAULT_API_URL


def resolve_token(
    home: Path | str | None = None,
    env: Mapping[str, str] | None = None,
) -> str | None:
    """Resolve the bearer token (`RESUMER_TOKEN` > credentials.json > None)."""
    active_env = os.environ if env is None else env
    env_token = (active_env.get("RESUMER_TOKEN") or "").strip()
    if env_token:
        return env_token
    creds = _read_credentials_file(credentials_path(home, active_env))
    return creds.token if creds else None


def _read_credentials_file(path: Path) -> Credentials | None:
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict) or not raw.get("token"):
        return None
    return Credentials.from_dict(raw)


def load_credentials(
    home: Path | str | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> Credentials | None:
    """Load credentials from `home/credentials.json`, applying env overrides."""
    active_env = os.environ if env is None else env
    creds = _read_credentials_file(credentials_path(home, active_env))

    env_token = (active_env.get("RESUMER_TOKEN") or "").strip()
    env_url = (active_env.get("RESUMER_API_URL") or "").strip().rstrip("/")

    if creds is None:
        if env_token:
            return Credentials(
                api_url=env_url or DEFAULT_API_URL,
                token=env_token,
            )
        return None

    return Credentials(
        api_url=env_url or creds.api_url or DEFAULT_API_URL,
        token=env_token or creds.token,
        token_id=creds.token_id,
        user=dict(creds.user),
        created_at=creds.created_at,
    )


def save_credentials(
    home: Path | str | None,
    creds: Credentials | Mapping[str, Any],
    *,
    env: Mapping[str, str] | None = None,
) -> None:
    """Persist credentials to `home/credentials.json` with mode 0600."""
    target = credentials_path(home, env)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(target.parent, 0o700)
    except OSError:
        pass

    payload = creds.to_dict() if isinstance(creds, Credentials) else dict(creds)
    content = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")

    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, content)
    finally:
        os.close(fd)
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass


def clear_credentials(
    home: Path | str | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> None:
    """Remove `home/credentials.json` if it exists."""
    target = credentials_path(home, env)
    try:
        target.unlink()
    except FileNotFoundError:
        pass


class CloudClient:
    """Synchronous HTTP client for the Resumer cloud API (device auth, sync, hosted generation)."""

    def __init__(
        self,
        api_url: str = DEFAULT_API_URL,
        token: str | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.api_url = (api_url or DEFAULT_API_URL).rstrip("/")
        self.token = token
        self._timeout = timeout
        headers = {
            "User-Agent": f"resumer-cli/{__version__}",
            "Accept": "application/json",
        }
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self._client = httpx.Client(
            base_url=self.api_url,
            headers=headers,
            transport=transport,
            timeout=timeout,
        )

    @classmethod
    def from_env(
        cls,
        home: Path | str | None = None,
        *,
        env: Mapping[str, str] | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 30.0,
    ) -> CloudClient:
        """Build a CloudClient using env overrides and stored credentials."""
        active_env = os.environ if env is None else env
        return cls(
            api_url=resolve_api_url(home, active_env),
            token=resolve_token(home, active_env),
            transport=transport,
            timeout=timeout,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> CloudClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _set_token(self, token: str | None) -> None:
        self.token = token
        if token:
            self._client.headers["Authorization"] = f"Bearer {token}"
        else:
            self._client.headers.pop("Authorization", None)

    def _raise_for_response(self, response: httpx.Response) -> None:
        if response.status_code < 400:
            return
        body: Any = None
        try:
            body = response.json()
        except ValueError:
            body = response.text

        code = f"http_{response.status_code}"
        detail: Any = body
        if isinstance(body, dict) and "detail" in body:
            detail = body["detail"]
            if isinstance(detail, dict) and isinstance(detail.get("code"), str):
                code = detail["code"]
        raise CloudError(code=code, status=response.status_code, detail=detail)

    def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        params: Mapping[str, Any] | None = None,
        follow_redirects: bool = False,
    ) -> httpx.Response:
        try:
            response = self._client.request(
                method,
                path,
                json=json_body,
                params=params,
                follow_redirects=follow_redirects,
            )
        except httpx.HTTPError as exc:
            raise CloudError("network_error", status=None, detail=str(exc)) from exc
        self._raise_for_response(response)
        return response

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        params: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        response = self._request(method, path, json_body=json_body, params=params)
        if not response.content:
            return {}
        return response.json()

    # -- Device auth (DESIGN 3.4) --

    def start_device_login(
        self,
        *,
        device_name: str | None = None,
        platform: str | None = None,
        cli_version: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "client_name": "resumer-cli",
            "platform": platform or sys.platform,
            "cli_version": cli_version or __version__,
        }
        if device_name is not None:
            payload["device_name"] = device_name
        return self._request_json("POST", "/cli-auth/device", json_body=payload)

    def poll_device_login(self, device_code: str) -> dict[str, Any]:
        return self._request_json(
            "POST",
            "/cli-auth/poll",
            json_body={"device_code": device_code},
        )

    def whoami(self) -> dict[str, Any]:
        return self._request_json("GET", "/cli-auth/whoami")

    def logout(self) -> None:
        self._request("POST", "/cli-auth/logout")

    # -- Sync (DESIGN 3.5) --

    def get_profile(self) -> dict[str, Any]:
        return self._request_json("GET", "/sync/profile")

    def put_profile(
        self,
        document: dict[str, Any],
        base_revision: str | None,
        force: bool = False,
    ) -> dict[str, Any]:
        try:
            return self._request_json(
                "POST",
                "/sync/profile",
                json_body={
                    "base_revision": base_revision,
                    "force": force,
                    "document": document,
                },
            )
        except CloudError as exc:
            if exc.status == 409 and exc.code != "revision_conflict":
                raise CloudError("revision_conflict", status=409, detail=exc.detail) from exc
            raise

    def list_generations(
        self,
        since: str | None = None,
        cursor: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        params: dict[str, Any] = {"limit": limit}
        if since is not None:
            params["since"] = since
        if cursor is not None:
            params["cursor"] = cursor
        return self._request_json("GET", "/sync/generations", params=params)

    def push_generation(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request_json("POST", "/sync/generations", json_body=payload)

    def download(self, path: str) -> bytes:
        response = self._request("GET", path, follow_redirects=True)
        return response.content

    # -- Hosted generation (DESIGN 3.6) --

    def start_generation(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._request_json("POST", "/generate", json_body=payload)

    def get_generation(self, gen_id: str) -> dict[str, Any]:
        return self._request_json("GET", f"/generate/{gen_id}")

    def generation_summary(self) -> dict[str, Any]:
        return self._request_json("GET", "/generate/summary")


def login_flow(
    client: CloudClient,
    *,
    home: Path | str | None,
    open_browser: bool = True,
    echo: Callable[[str], Any] = print,
    sleep: Callable[[float], Any] = time.sleep,
    device_name: str | None = None,
) -> Credentials:
    """Run the interactive device-authorization login flow and save credentials."""
    resolved_device = device_name or socket.gethostname()
    start = client.start_device_login(
        device_name=resolved_device,
        platform=sys.platform,
        cli_version=__version__,
    )
    device_code = str(start["device_code"])
    user_code = str(start["user_code"])
    verification_uri = start.get("verification_uri") or ""
    verification_uri_complete = start.get("verification_uri_complete") or verification_uri
    interval = max(1, int(start.get("interval", 5)))
    expires_in = max(interval, int(start.get("expires_in", 600)))

    echo(f"Enter code {user_code} at: {verification_uri_complete}")
    if open_browser and verification_uri_complete:
        try:
            webbrowser.open(verification_uri_complete)
        except Exception:
            pass

    elapsed = 0
    while elapsed <= expires_in:
        sleep(interval)
        elapsed += interval
        result = client.poll_device_login(device_code)
        status = result.get("status")

        if status == "authorization_pending":
            if "interval" in result and result["interval"]:
                interval = max(1, int(result["interval"]))
            continue

        if status == "slow_down":
            server_interval = int(result.get("interval") or 0)
            interval = server_interval if server_interval > interval else interval + 5
            continue

        if status == "access_denied":
            raise CloudError("access_denied", status=None, detail="Device authorization was denied.")

        if status == "expired_token":
            raise CloudError("expired_token", status=None, detail="Device code expired.")

        if status == "approved":
            creds = Credentials(
                api_url=str(result.get("api_url") or client.api_url).rstrip("/"),
                token=str(result["access_token"]),
                token_id=result.get("token_id"),
                user=dict(result.get("user") or {}),
                created_at=datetime.now(timezone.utc).isoformat(),
            )
            save_credentials(home, creds)
            client._set_token(creds.token)
            return creds

        raise CloudError("unexpected_response", status=None, detail=result)

    raise CloudError("expired_token", status=None, detail="Device code expired before approval.")
