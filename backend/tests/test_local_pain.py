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
    monkeypatch.setattr(local_pain, "detector", lambda: SimpleNamespace(detect=lambda image: []))
    monkeypatch.setattr(MultimodalProvider, "analyze", lambda *args: pytest.fail("external call"))
    assert not client.get("/api/v1/capabilities").json()["face_analysis"]["observation"]["external_processing"]
    job = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "local-no-face"}).json()
    assert worker.process_next_job()
    result = client.get("/api/v1/analyses/"+job["id"], headers=headers).json()
    assert result["status"] == "unable"
    assert result["observation"]["localization"]["detection_source"] == "local_ssd"
    assert result["observation_summary"] is None
