"""Test-wide guards."""

from __future__ import annotations

import httpx
import pytest


@pytest.fixture(autouse=True)
def _never_send_real_telemetry(monkeypatch: pytest.MonkeyPatch) -> None:
    # The public PostHog key is baked in, so make sure no test can emit a real event. Telemetry
    # posts with module-level httpx.post (tests that inspect payloads patch it again themselves).
    monkeypatch.setattr(httpx, "post", lambda *args, **kwargs: httpx.Response(204))
    monkeypatch.setenv("RESUMER_TELEMETRY", "0")
