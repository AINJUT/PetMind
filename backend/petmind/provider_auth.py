import hashlib
import hmac
import json
import os
import time

from fastapi import HTTPException, status

from .config import get_settings


def callback_keys():
    raw = os.getenv("PETMIND_PROVIDER_CALLBACK_KEYS", get_settings().provider_callback_keys)
    try:
        return json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="provider keys are unavailable")


def verify_provider_callback(provider_id, key_id, timestamp, delivery_id, raw_body, signature):
    try:
        issued_at = int(timestamp)
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail="invalid provider timestamp")
    if abs(int(time.time()) - issued_at) > get_settings().provider_callback_max_age_seconds:
        raise HTTPException(status_code=401, detail="provider callback expired")
    secret = callback_keys().get(provider_id, {}).get(key_id)
    if not secret:
        raise HTTPException(status_code=401, detail="unknown provider key")
    message = "{}.{}.".format(timestamp, delivery_id).encode("utf-8") + raw_body
    expected = "v1=" + hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature or "", expected):
        raise HTTPException(status_code=401, detail="invalid provider signature")
