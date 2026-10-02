import os

import pytest
from image_data import TEST_JPEG

os.environ.setdefault("PETMIND_DATABASE_URL", "sqlite:///./petmind-test.db")
os.environ.setdefault("PETMIND_INTERNAL_API_TOKEN", "test-internal-token")
os.environ.setdefault("PETMIND_LOCAL_STORAGE_ROOT", "./petmind-test-media")
os.environ.setdefault("PETMIND_AUTH_RATE_LIMIT_PER_MINUTE", "1000")
os.environ.setdefault("PETMIND_ANALYSIS_RATE_LIMIT_PER_MINUTE", "1000")
os.environ.setdefault("PETMIND_ENVIRONMENT", "test")
os.environ.setdefault("PETMIND_RATE_LIMIT_BACKEND", "memory")


@pytest.fixture(autouse=True)
def reset_in_memory_rate_limiter():
    from petmind.rate_limit import limiter
    if hasattr(limiter, "_events"):
        limiter._events.clear()
    yield
    if hasattr(limiter, "_events"):
        limiter._events.clear()


@pytest.fixture
def client_with_uploaded_media():
    import hashlib
    from fastapi.testclient import TestClient
    from petmind.database import Base, engine
    from petmind.main import app
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as client:
        session = client.post("/api/v1/sessions/guest").json()
        headers = {"Authorization": "Bearer " + session["access_token"]}
        cat = client.post("/api/v1/cats", headers=headers, json={
            "name": "队列猫", "sex": "unknown", "birth_date": "2024-01-01",
        }).json()
        raw = TEST_JPEG
        media = client.post("/api/v1/media/reservations", headers=headers, json={
            "cat_id": cat["id"], "content_type": "image/jpeg", "byte_size": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "consent_granted": True, "policy_version": "P0-2026-09", "consent_source": "web",
        }).json()
        client.put(media["upload"]["url"], headers={"Content-Type": "image/jpeg"}, content=raw)
        yield client, headers, cat, media
