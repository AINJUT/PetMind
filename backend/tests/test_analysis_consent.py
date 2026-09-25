import hashlib

from petmind.database import SessionLocal
from petmind.models import AnalysisConsent


def _reservation(cat_id, content=b"consent-image"):
    return {
        "cat_id": cat_id,
        "content_type": "image/jpeg",
        "byte_size": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
        "consent_granted": True,
        "policy_version": "P0-2026-09",
        "consent_source": "web",
    }


def test_reservation_requires_explicit_single_analysis_consent(client_with_uploaded_media):
    client, headers, cat, _ = client_with_uploaded_media
    body = _reservation(cat["id"])
    body.pop("consent_granted")
    response = client.post("/api/v1/media/reservations", headers=headers, json=body)
    assert response.status_code == 422


def test_consent_is_audited_and_bound_to_analysis(client_with_uploaded_media):
    client, headers, cat, media = client_with_uploaded_media
    response = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "consent-binding",
    })
    assert response.status_code == 202
    with SessionLocal() as db:
        consent = db.query(AnalysisConsent).filter_by(media_id=media["id"]).one()
        assert consent.policy_version == "P0-2026-09"
        assert consent.source == "web"
        assert consent.analysis_id == response.json()["id"]


def test_revoked_consent_blocks_analysis(client_with_uploaded_media):
    client, headers, cat, media = client_with_uploaded_media
    with SessionLocal() as db:
        consent = db.query(AnalysisConsent).filter_by(media_id=media["id"]).one()
        from petmind.models import utcnow
        consent.revoked_at = utcnow()
        db.commit()
    response = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "revoked-consent",
    })
    assert response.status_code == 409


def test_consent_cannot_be_reused_for_a_second_analysis(client_with_uploaded_media):
    client, headers, cat, media = client_with_uploaded_media
    first = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "consent-first",
    })
    assert first.status_code == 202
    second = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "consent-second",
    })
    assert second.status_code == 409
    with SessionLocal() as db:
        consent = db.query(AnalysisConsent).filter_by(media_id=media["id"]).one()
        assert consent.analysis_id == first.json()["id"]
        assert consent.consumed_at is not None
        assert consent.cat_id == cat["id"]
