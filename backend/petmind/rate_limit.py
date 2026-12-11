import hashlib
import threading
import time
from collections import defaultdict, deque

from fastapi import Depends, Header, HTTPException, Request, status

from .config import get_settings
from .security import current_user, normalize_email


class FixedWindowLimiter:
    MAX_KEYS = 4096

    def __init__(self):
        self._events = defaultdict(deque)
        self._lock = threading.Lock()

    def _evict_expired(self, now: float, window_seconds: int):
        stale = [key for key, queue in self._events.items() if not queue or queue[-1] <= now - window_seconds]
        for key in stale:
            del self._events[key]

    def check(self, scope: str, identity: str, limit: int, window_seconds: int = 60):
        now = time.monotonic()
        key = "{}:{}".format(scope, identity)
        with self._lock:
            if len(self._events) >= self.MAX_KEYS and key not in self._events:
                self._evict_expired(now, window_seconds)
            events = self._events[key]
            while events and events[0] <= now - window_seconds:
                events.popleft()
            if len(events) >= limit:
                raise_rate_limit(max(1, int(window_seconds - (now - events[0]))))
            events.append(now)


class RedisRateLimiter:
    SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
local ttl = redis.call('TTL', KEYS[1])
return {count, ttl}
"""

    def __init__(self, client):
        self.client = client

    def check(self, scope: str, identity: str, limit: int, window_seconds: int = 60):
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        key = "petmind:rate:{}:{}".format(scope, digest)
        try:
            count, ttl = self.client.eval(self.SCRIPT, 1, key, window_seconds)
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="rate limit service unavailable") from exc
        if int(count) > limit:
            raise_rate_limit(max(1, int(ttl)))


def raise_rate_limit(retry_after):
    raise HTTPException(status_code=429, detail="rate limit exceeded", headers={"Retry-After": str(retry_after)})


def _build_limiter():
    settings = get_settings()
    if settings.rate_limit_backend == "memory":
        return FixedWindowLimiter()
    try:
        import redis
        return RedisRateLimiter(redis.Redis.from_url(settings.redis_url, decode_responses=True))
    except Exception as exc:
        class UnavailableLimiter:
            def check(self, *args, **kwargs):
                raise HTTPException(status_code=503, detail="rate limit service unavailable") from exc
        return UnavailableLimiter()


limiter = _build_limiter()


def _client_ip(request: Request):
    hops = get_settings().trusted_proxy_hops
    if hops > 0:
        forwarded = request.headers.get("x-forwarded-for", "")
        parts = [part.strip() for part in forwarded.split(",") if part.strip()]
        if parts:
            return parts[max(0, len(parts) - hops)]
    return request.client.host if request.client else "unknown"


async def auth_rate_limit(request: Request):
    identity = _client_ip(request)
    try:
        body = await request.json()
        if body.get("email"):
            identity += ":" + normalize_email(body["email"])
    except Exception:
        pass
    limiter.check("auth", identity, get_settings().auth_rate_limit_per_minute)


def analysis_rate_limit(request: Request, user=Depends(current_user)):
    limiter.check("analysis", user.id, get_settings().analysis_rate_limit_per_minute)


def provider_callback_rate_limit(x_provider_id: str = Header(default="unknown", alias="X-Provider-Id")):
    limiter.check("provider_callback", x_provider_id, get_settings().provider_callback_rate_limit_per_minute)
