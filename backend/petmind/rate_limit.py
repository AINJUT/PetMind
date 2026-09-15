import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

from .config import get_settings


class FixedWindowLimiter:
    def __init__(self):
        self._events = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_seconds: int = 60):
        now = time.monotonic()
        with self._lock:
            events = self._events[key]
            while events and events[0] <= now - window_seconds:
                events.popleft()
            if len(events) >= limit:
                retry_after = max(1, int(window_seconds - (now - events[0])))
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="rate limit exceeded",
                    headers={"Retry-After": str(retry_after)},
                )
            events.append(now)


limiter = FixedWindowLimiter()


def client_key(request: Request) -> str:
    host = request.client.host if request.client else "unknown"
    return "{}:{}".format(host, request.url.path)


def auth_rate_limit(request: Request):
    limiter.check(client_key(request), get_settings().auth_rate_limit_per_minute)


def analysis_rate_limit(request: Request):
    limiter.check(client_key(request), get_settings().analysis_rate_limit_per_minute)

