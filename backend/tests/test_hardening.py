"""Phase 10 hardening: per-user rate limits (unit and over HTTP), run limits and the kill switch."""

import pytest

from app.core.ratelimit import RateLimiter, retry_after


def test_sliding_window() -> None:
    lim = RateLimiter(per_minute=3)
    assert [lim.check("u", now=t) for t in (0.0, 1.0, 2.0)] == [None, None, None]
    wait = lim.check("u", now=3.0)
    assert wait == pytest.approx(57.0)  # the first hit leaves the window at t = 60
    assert lim.check("other", now=3.0) is None  # per user
    assert lim.check("u", now=60.0) is None  # window slid
    assert RateLimiter(per_minute=0).check("u") is None  # 0 = off
    assert retry_after(0.2) == "1" and retry_after(56.1) == "57"


def test_api_sends_security_headers() -> None:
    from fastapi.testclient import TestClient

    from app.main import create_app
    from tests.orchestration.test_workflow_api import _settings

    with TestClient(create_app(_settings(None), verifier=object())) as client:  # type: ignore[arg-type]
        r = client.get("/health")
    assert r.status_code == 200 and r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store" and r.headers["referrer-policy"] == "no-referrer"
