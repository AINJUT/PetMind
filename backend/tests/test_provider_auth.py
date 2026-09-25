import hashlib
import hmac
import time

import pytest
from fastapi import HTTPException

from petmind.provider_auth import verify_provider_callback


def signature(secret, timestamp, delivery, body):
    message = "{}.{}.".format(timestamp, delivery).encode() + body
    return "v1=" + hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()


def test_current_and_previous_keys_are_accepted(monkeypatch):
    now = str(int(time.time()))
    body = b"{}"
    monkeypatch.setenv("PETMIND_PROVIDER_CALLBACK_KEYS", '{"reserved":{"current":"secret-current-32-characters-long","previous":"secret-previous-32-characters-long"}}')
    for key_id, secret in (("current", "secret-current-32-characters-long"), ("previous", "secret-previous-32-characters-long")):
        verify_provider_callback("reserved", key_id, now, "delivery", body, signature(secret, now, "delivery", body))


def test_unknown_key_expired_and_bad_signature_are_rejected(monkeypatch):
    monkeypatch.setenv("PETMIND_PROVIDER_CALLBACK_KEYS", '{"reserved":{"current":"secret-current-32-characters-long"}}')
    body = b"{}"
    now = str(int(time.time()))
    with pytest.raises(HTTPException) as unknown:
        verify_provider_callback("reserved", "missing", now, "d", body, "v1=bad")
    assert unknown.value.status_code == 401
    with pytest.raises(HTTPException) as expired:
        verify_provider_callback("reserved", "current", str(int(now) - 1000), "d", body, "v1=bad")
    assert expired.value.status_code == 401
    with pytest.raises(HTTPException) as bad:
        verify_provider_callback("reserved", "current", now, "d", body, "v1=bad")
    assert bad.value.status_code == 401
