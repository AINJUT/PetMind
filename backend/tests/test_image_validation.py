import hashlib

from fastapi.testclient import TestClient

from image_data import TEST_JPEG, make_image
from petmind.main import app
from petmind.storage import LocalStorageProvider, valid_image_bytes


def test_image_validation_rejects_wrong_format_and_truncated_content():
    assert valid_image_bytes(TEST_JPEG, "image/jpeg") is True
    assert valid_image_bytes(TEST_JPEG, "image/png") is False
    assert valid_image_bytes(TEST_JPEG[:100], "image/jpeg") is False
    assert valid_image_bytes(b"not an image", "image/jpeg") is False
    assert valid_image_bytes(make_image("PNG"), "image/png") is True
    assert valid_image_bytes(make_image("WEBP"), "image/webp") is True


def test_local_upload_rejects_non_image_even_with_matching_hash():
    from petmind.database import Base, engine
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with TestClient(app) as client:
        session = client.post("/api/v1/sessions/guest").json()
        headers = {"Authorization": "Bearer " + session["access_token"]}
        cat = client.post("/api/v1/cats", headers=headers, json={
            "name": "豆包", "sex": "unknown", "birth_date": "2024-01-01",
        }).json()
        payload = b"not an image"
        reserved = client.post("/api/v1/media/reservations", headers=headers, json={
            "cat_id": cat["id"], "content_type": "image/jpeg", "byte_size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "consent_granted": True, "policy_version": "P0-2026-09", "consent_source": "web",
        }).json()
        uploaded = client.put(reserved["upload"]["url"], headers={"Content-Type": "image/jpeg"}, content=payload)
        assert uploaded.status_code == 422
        assert client.get("/api/v1/media/" + reserved["id"], headers=headers).json()["status"] != "uploaded"
        target = LocalStorageProvider().root / reserved["object_key"]
        assert not target.exists()
        assert not target.with_suffix(target.suffix + ".upload").exists()
