"""Privacy-first, strictly allowlisted PostHog telemetry for Resumer."""

from __future__ import annotations

import os
import platform
import re
import sys
import threading
from typing import TYPE_CHECKING, Any, Mapping, TextIO

import httpx

from resumer import __version__

if TYPE_CHECKING:
    from resumer.store import LocalStore

DEFAULT_POSTHOG_HOST = "https://us.i.posthog.com"
# Public, write-only PostHog project token (project 594342): the same key resumer.buzz ships in
# its browser bundle and the backend sends with. Override with RESUMER_POSTHOG_KEY ("" disables).
DEFAULT_POSTHOG_KEY = "phc_w7fFGNdR2jZHWpvkgCokY3QTptxTqCWGMLKJetAXehdB"
_TEMPLATE_ID_RE = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")

COMMON_PROPERTIES_ALLOWLIST: frozenset[str] = frozenset(
    {
        "version",
        "os",
        "python",
        "agent",
        "template_id",
        "$process_person_profile",
    }
)

EVENT_PROPERTY_ALLOWLIST: dict[str, frozenset[str]] = {
    "cli_command": frozenset({"command", "success", "error_code", "duration_ms"}),
    "mcp_tool": frozenset({"tool", "success", "error_code", "duration_ms", "client"}),
    "setup_completed": frozenset({"agents", "mode"}),
}

NOTICE_TEXT = (
    "Anonymous usage telemetry is enabled (no résumé content or paths). "
    "Run `resumer telemetry off` or set RESUMER_TELEMETRY=0 to disable."
)


def notice_text() -> str:
    """Return the one-line telemetry notice printed on first use and during setup."""
    return NOTICE_TEXT


def get_posthog_key(env: Mapping[str, str] | None = None) -> str:
    active_env = os.environ if env is None else env
    override = active_env.get("RESUMER_POSTHOG_KEY")
    if override is not None:
        return override.strip()
    return DEFAULT_POSTHOG_KEY


def get_posthog_host(env: Mapping[str, str] | None = None) -> str:
    active_env = os.environ if env is None else env
    override = (active_env.get("RESUMER_POSTHOG_HOST") or "").strip()
    return (override or DEFAULT_POSTHOG_HOST).rstrip("/")


def telemetry_status(
    store: LocalStore | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> tuple[bool, str]:
    """Return (enabled, reason) honoring env flags, store setting, and key presence."""
    active_env = os.environ if env is None else env
    if (active_env.get("RESUMER_TELEMETRY") or "").strip() == "0":
        return False, "disabled via RESUMER_TELEMETRY=0"
    if (active_env.get("DO_NOT_TRACK") or "").strip() == "1":
        return False, "disabled via DO_NOT_TRACK=1"
    if store is not None:
        pref = store.get_kv("telemetry_enabled", True)
        if pref is False:
            return False, "disabled via `resumer telemetry off`"
    if not get_posthog_key(active_env):
        return False, "disabled (no project key configured)"
    return True, "enabled"


def maybe_print_notice(
    store: LocalStore,
    *,
    env: Mapping[str, str] | None = None,
    stream: TextIO | None = None,
) -> bool:
    """Print the first-use telemetry notice once to stderr when telemetry is enabled."""
    enabled, _ = telemetry_status(store, env=env)
    if not enabled:
        return False
    if store.get_kv("telemetry_notice_shown", False):
        return False
    store.set_kv("telemetry_notice_shown", True)
    target = sys.stderr if stream is None else stream
    try:
        print(NOTICE_TEXT, file=target)
    except OSError:
        pass
    return True


def _sanitize_scalar(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:120]
    if isinstance(value, (list, tuple)):
        return [str(item)[:64] for item in value[:20]]
    return str(value)[:120]


def build_event_payload(
    event: str,
    *,
    distinct_id: str,
    api_key: str,
    properties: Mapping[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any] | None:
    """Construct a strictly allowlisted PostHog `/i/v0/e/` capture payload."""
    allowed_event_keys = EVENT_PROPERTY_ALLOWLIST.get(event)
    if allowed_event_keys is None:
        return None
    allowed_all = COMMON_PROPERTIES_ALLOWLIST | allowed_event_keys

    active_env = os.environ if env is None else env
    props: dict[str, Any] = {
        "version": __version__,
        "os": sys.platform,
        "python": platform.python_version(),
        "$process_person_profile": False,
    }
    env_agent = (active_env.get("RESUMER_AGENT") or "").strip()
    if env_agent:
        props["agent"] = env_agent[:64]

    for key, value in (properties or {}).items():
        if key not in allowed_all or value is None:
            continue
        if key == "$process_person_profile":
            props[key] = False
            continue
        if key == "template_id" and not (
            isinstance(value, str) and _TEMPLATE_ID_RE.fullmatch(value)
        ):
            # `--template` is free user input; only template-id-shaped values may leave the machine.
            continue
        props[key] = _sanitize_scalar(value)

    return {
        "api_key": api_key,
        "event": event,
        "distinct_id": distinct_id,
        "properties": props,
    }


def _send_payload(url: str, payload: dict[str, Any], *, timeout: float = 2.0) -> None:
    try:
        httpx.post(url, json=payload, timeout=timeout)
    except Exception:
        pass


def capture_event(
    event: str,
    *,
    store: LocalStore | None = None,
    distinct_id: str | None = None,
    properties: Mapping[str, Any] | None = None,
    env: Mapping[str, str] | None = None,
    wait: bool = False,
) -> bool:
    """Emit an allowlisted telemetry event asynchronously on a daemon thread.

    Never raises and never blocks exit for more than 0.5 s.
    """
    active_env = os.environ if env is None else env
    enabled, _ = telemetry_status(store, env=active_env)
    if not enabled:
        return False

    api_key = get_posthog_key(active_env)
    if not api_key:
        return False

    resolved_id = distinct_id
    if not resolved_id and store is not None:
        try:
            resolved_id = store.get_or_create_install_id()
        except Exception:
            resolved_id = "anonymous"
    resolved_id = resolved_id or "anonymous"

    payload = build_event_payload(
        event,
        distinct_id=resolved_id,
        api_key=api_key,
        properties=properties,
        env=active_env,
    )
    if payload is None:
        return False

    url = f"{get_posthog_host(active_env)}/i/v0/e/"
    thread = threading.Thread(
        target=_send_payload,
        args=(url, payload),
        kwargs={"timeout": 2.0},
        daemon=True,
    )
    thread.start()
    if wait:
        thread.join(timeout=0.5)
    return True
