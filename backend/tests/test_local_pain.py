import pytest
from petmind.config import Settings


@pytest.mark.parametrize("provider", ["http", "multimodal", "local"])
def test_app_disables_external_models(provider):
    settings = Settings(_env_file=None, environment="development", analysis_provider=provider,
                        multimodal_model="unused", multimodal_api_key="unused")
    assert settings.analysis_provider == "local"
    assert not settings.multimodal_ready


def test_local_without_face_never_dispatches(client_with_uploaded_media, monkeypatch):
    from petmind import local_pain, worker
    from petmind.config import get_settings
    from petmind.ai.multimodal import MultimodalProvider
    from types import SimpleNamespace
    client, headers, cat, media = client_with_uploaded_media
    monkeypatch.setattr(get_settings(), "analysis_provider", "local")
    monkeypatch.setattr(local_pain, "ready", lambda: True)
    monkeypatch.setattr(local_pain, "classifier", lambda: SimpleNamespace(
        predict=lambda *a, **kw: {"status": "no_face", "boxes": []}))
    monkeypatch.setattr(MultimodalProvider, "analyze", lambda *args: pytest.fail("external call"))
    assert not client.get("/api/v1/capabilities").json()["face_analysis"]["observation"]["external_processing"]
    job = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "local-no-face"}).json()
    assert worker.process_next_job()
    result = client.get("/api/v1/analyses/"+job["id"], headers=headers).json()
    assert result["status"] == "unable"
    assert result["observation"]["localization"]["detection_source"] == "local_ssd"
    assert result["observation_summary"] is None


@pytest.mark.parametrize("margin,label", [(-.3, "no_pain"), (0., "pain"), (.4, "pain")])
def test_high_recall_worker(client_with_uploaded_media, monkeypatch, margin, label):
    from petmind import local_pain, worker
    from petmind.config import get_settings
    from types import SimpleNamespace

    client, headers, cat, media = client_with_uploaded_media
    monkeypatch.setattr(get_settings(), "analysis_provider", "local")
    monkeypatch.setattr(local_pain, "v41_ready", lambda: True)

    def predict(image, mode, include_points):
        assert mode == "recall80" and include_points
        w, h = image.size
        return dict(status="ok", box=[0, 0, w, h], landmarks=[[w/2, h/2]]*48,
                    alert=margin >= 0, score=margin, threshold=0.)

    monkeypatch.setattr(local_pain, "classifier", lambda: SimpleNamespace(predict=predict))
    observation = client.get("/api/v1/capabilities").json()["face_analysis"]["observation"]
    assert observation["kind"] == "petmind-v4.1-recall80" and observation["configured"]
    job = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "local-v41"}).json()
    assert worker.process_next_job()
    result = client.get("/api/v1/analyses/"+job["id"], headers=headers).json()
    assert result["status"] == "succeeded" and result["model_version"] == local_pain.MODEL
    assert result["observation_summary"] is None
    assert result["observation"]["localization"]["points"] == [[.5, .5]]*48
    pred = result["observation"]["local_prediction"]
    assert pred["label"] == label
    assert (pred["score"] >= pred["threshold"]) == (label == "pain")


def test_local_fallback_and_strict_mode(monkeypatch):
    from petmind import local_pain as p
    from image_data import TEST_JPEG
    settings = p.get_settings()
    monkeypatch.setattr(settings, "local_pain_model", "auto")
    monkeypatch.setattr(p, "v41_ready", lambda: False)
    monkeypatch.setattr(p, "v2_ready", lambda: False)
    assert not p.ready()
    monkeypatch.setattr(p, "v2_ready", lambda: True)
    monkeypatch.setattr(p, "predict_v2", lambda *args: ([], None, None))
    assert p.ready() and p.analyze(TEST_JPEG).model == p.V2
    monkeypatch.setattr(p, "v41_ready", lambda: True)

    def broken(image):
        raise ValueError("bundle mismatch")

    monkeypatch.setattr(p, "predict_v41", broken)
    assert p.analyze(TEST_JPEG).model == p.V2
    monkeypatch.setattr(settings, "local_pain_model", "v41")
    with pytest.raises(ValueError, match="bundle mismatch"):
        p.analyze(TEST_JPEG)
    monkeypatch.setattr(settings, "local_pain_model", "v2")
    assert p.analyze(TEST_JPEG).model == p.V2


def test_multiple_faces_never_trigger_fallback(monkeypatch):
    from petmind import local_pain as p
    from image_data import TEST_JPEG
    from types import SimpleNamespace
    monkeypatch.setattr(p, "v41_ready", lambda: True)
    monkeypatch.setattr(p, "v2_ready", lambda: True)
    monkeypatch.setattr(p, "predict_v2", lambda *a: pytest.fail("unwanted fallback"))
    monkeypatch.setattr(p, "classifier", lambda: SimpleNamespace(
        predict=lambda *a, **kw: dict(status="multiple_faces", boxes=[[0,0,1,1]]*2)))
    res = p.analyze(TEST_JPEG)
    assert res.model == p.MODEL and res.report.local_prediction is None
