import pytest


def setup_predictor(monkeypatch):
    calls = []
    class Model:
        def predict_points(self, image, box):
            calls.append((image.size, box))
            return ((0.5, 0.5),) * 48
    monkeypatch.setattr('petmind.landmark_preview.get_preview_model', lambda: Model())
    monkeypatch.setattr('petmind.landmark_preview.preview_capability', lambda: {'available': True})
    return calls


def test_owned_uploaded_media_returns_landmarks_without_health_scores(client_with_uploaded_media, monkeypatch):
    calls = setup_predictor(monkeypatch)
    client, headers, cat, media = client_with_uploaded_media
    response = client.post('/api/v1/media/' + media['id'] + '/landmarks', headers=headers, json={'box': [8, 8, 56, 56]})
    assert response.status_code == 200
    result = response.json()
    assert result['status'] == 'landmarks_ready'
    assert len(result['points']) == 48
    assert result['image_width'] == 64
    assert result['box'] == [8, 8, 56, 56]
    assert calls == [((64, 64), (8.0, 8.0, 56.0, 56.0))]
    assert 'pain_score' not in result and 'confidence' not in result
    assert client.get('/api/v1/analyses?cat_id=' + cat['id'], headers=headers).json()['items'] == []


@pytest.mark.parametrize('box', [[0, 0, 65, 64], [8, 8, 8, 56], [56, 8, 8, 56], [-1, 0, 64, 64]])
def test_invalid_face_box_is_rejected(client_with_uploaded_media, monkeypatch, box):
    calls = setup_predictor(monkeypatch)
    client, headers, _, media = client_with_uploaded_media
    response = client.post('/api/v1/media/' + media['id'] + '/landmarks', headers=headers, json={'box': box})
    assert response.status_code == 422
    assert calls == []


def test_landmark_media_is_private(client_with_uploaded_media, monkeypatch):
    setup_predictor(monkeypatch)
    client, _, _, media = client_with_uploaded_media
    other = client.post('/api/v1/sessions/guest').json()
    response = client.post('/api/v1/media/' + media['id'] + '/landmarks', headers={'Authorization': 'Bearer ' + other['access_token']}, json={'box': [0, 0, 64, 64]})
    assert response.status_code == 404


def test_unconfigured_model_reports_unavailable(client_with_uploaded_media, monkeypatch):
    monkeypatch.setattr('petmind.landmark_preview.preview_capability', lambda: {'available': False})
    client, headers, _, media = client_with_uploaded_media
    assert client.post('/api/v1/media/' + media['id'] + '/landmarks', headers=headers, json={'box': [0, 0, 64, 64]}).status_code == 503


def test_changed_uploaded_bytes_are_rejected_before_inference(client_with_uploaded_media, monkeypatch):
    from petmind.database import SessionLocal
    from petmind.models import MediaAsset
    from petmind.storage import get_storage
    calls = setup_predictor(monkeypatch)
    client, headers, _, media = client_with_uploaded_media
    with SessionLocal() as db:
        get_storage().path_for(db.get(MediaAsset, media['id'])).write_bytes(b'corrupted')
    response = client.post('/api/v1/media/' + media['id'] + '/landmarks', headers=headers, json={'box': [0, 0, 64, 64]})
    assert response.status_code == 409
    assert calls == []


def test_exif_rotated_photo_uses_displayed_image_coordinates(client_with_uploaded_media, monkeypatch):
    import hashlib
    from io import BytesIO
    from PIL import Image
    calls = setup_predictor(monkeypatch)
    client, headers, cat, _ = client_with_uploaded_media
    output = BytesIO()
    exif = Image.Exif()
    exif[274] = 6
    Image.new('RGB', (80, 40), 'gray').save(output, format='JPEG', exif=exif)
    raw = output.getvalue()
    media = client.post('/api/v1/media/reservations', headers=headers, json={
        'cat_id': cat['id'], 'content_type': 'image/jpeg', 'byte_size': len(raw),
        'sha256': hashlib.sha256(raw).hexdigest(), 'consent_granted': True,
        'policy_version': 'P0-2026-09', 'consent_source': 'web',
    }).json()
    assert client.put(media['upload']['url'], headers={'Content-Type': 'image/jpeg'}, content=raw).status_code == 200
    response = client.post('/api/v1/media/' + media['id'] + '/landmarks', headers=headers, json={'box': [0, 0, 40, 80]})
    assert response.status_code == 200
    assert calls == [((40, 80), (0.0, 0.0, 40.0, 80.0))]
    assert response.json()['image_width'] == 40


def test_revoked_consent_prevents_preview(client_with_uploaded_media, monkeypatch):
    from sqlalchemy import select
    from petmind.database import SessionLocal
    from petmind.models import AnalysisConsent, utcnow
    calls = setup_predictor(monkeypatch)
    client, headers, _, media = client_with_uploaded_media
    with SessionLocal() as db:
        consent = db.scalar(select(AnalysisConsent).where(AnalysisConsent.media_id == media['id']))
        consent.revoked_at = utcnow()
        db.commit()
    response = client.post('/api/v1/media/' + media['id'] + '/landmarks', headers=headers, json={'box': [0, 0, 64, 64]})
    assert response.status_code == 409
    assert calls == []
