import pytest
from fastapi import HTTPException

from petmind.rate_limit import RedisRateLimiter


class SharedRedis:
    values = {}

    def eval(self, script, key_count, key, window):
        self.values[key] = self.values.get(key, 0) + 1
        return [self.values[key], window]


class BrokenRedis:
    def eval(self, *args):
        raise ConnectionError("down")


def test_two_limiter_instances_share_counts_and_retry_after():
    SharedRedis.values.clear()
    first = RedisRateLimiter(SharedRedis())
    second = RedisRateLimiter(SharedRedis())
    first.check("login", "user@example.com", 1)
    with pytest.raises(HTTPException) as error:
        second.check("login", "user@example.com", 1)
    assert error.value.status_code == 429
    assert error.value.headers["Retry-After"] == "60"
    assert "user@example.com" not in next(iter(SharedRedis.values))


def test_redis_failure_rejects_mutation():
    with pytest.raises(HTTPException) as error:
        RedisRateLimiter(BrokenRedis()).check("analysis", "user-1", 10)
    assert error.value.status_code == 503


def test_provider_callback_is_fail_closed_when_limiter_is_unavailable(monkeypatch):
    from fastapi.testclient import TestClient
    from petmind.main import app

    def unavailable(*args, **kwargs):
        raise HTTPException(status_code=503, detail="rate limit service unavailable")

    monkeypatch.setattr("petmind.rate_limit.limiter.check", unavailable)
    with TestClient(app) as client:
        response = client.post(
            "/internal/v1/analyses/unknown/result",
            headers={"X-Provider-Id": "reserved"},
            content=b"{}",
        )
    assert response.status_code == 503


def test_client_ip_respects_trusted_proxy_hops(monkeypatch):
    from types import SimpleNamespace
    from petmind.rate_limit import _client_ip

    req = SimpleNamespace(
        client=SimpleNamespace(host="10.0.0.1"),
        headers={"x-forwarded-for": "198.51.100.99, 203.0.113.5, 192.0.2.8"},
    )
    monkeypatch.setattr("petmind.rate_limit.get_settings", lambda: SimpleNamespace(trusted_proxy_hops=0))
    assert _client_ip(req) == "10.0.0.1"
    monkeypatch.setattr("petmind.rate_limit.get_settings", lambda: SimpleNamespace(trusted_proxy_hops=1))
    assert _client_ip(req) == "192.0.2.8"
    monkeypatch.setattr("petmind.rate_limit.get_settings", lambda: SimpleNamespace(trusted_proxy_hops=2))
    assert _client_ip(req) == "203.0.113.5"
