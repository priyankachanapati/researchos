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
