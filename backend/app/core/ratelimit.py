"""Per-user request rate limits (sliding window, in process).

Two tiers: every authenticated request counts against `RATE_LIMIT_PER_MINUTE`; expensive requests
(model calls, searches, starting runs, rollback, exports) also count against
`EXPENSIVE_RATE_LIMIT_PER_MINUTE`. Over the limit the API answers 429 with Retry-After.

The window lives in the API process. That is exact for one API instance (the Render plan in the
deployment guide); with several instances each enforces its own window, so the effective limit
multiplies by the instance count (documented in SECURITY_DOCUMENTATION.md).
"""

import math
import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self, per_minute: int, window_s: float = 60.0) -> None:
        self.per_minute = per_minute
        self.window_s = window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, now: float | None = None) -> float | None:
        """Record a hit; return None if allowed, else seconds until the next hit is allowed."""
        if self.per_minute <= 0:
            return None
        t = time.monotonic() if now is None else now
        with self._lock:
            hits = self._hits[key]
            while hits and t - hits[0] >= self.window_s:
                hits.popleft()
            if len(hits) >= self.per_minute:
                return max(0.0, self.window_s - (t - hits[0]))
            hits.append(t)
            if len(self._hits) > 10_000:  # forget idle users so memory stays bounded
                for k in [k for k, v in self._hits.items() if not v or t - v[-1] >= self.window_s][:5_000]:
                    del self._hits[k]
            return None


def retry_after(seconds: float) -> str:
    return str(max(1, math.ceil(seconds)))
