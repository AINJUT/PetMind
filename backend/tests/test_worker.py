from petmind.ai.provider import AnalysisDispatch
from petmind.models import AnalysisStatus
from petmind.database import SessionLocal
from petmind.models import WorkerHeartbeat
from types import SimpleNamespace


class ExplodingProvider:
    def dispatch(self, **kwargs):
        raise AssertionError("API request must not call provider")


def test_api_enqueues_without_calling_provider(client_with_uploaded_media, monkeypatch):
    client, headers, cat, media = client_with_uploaded_media
    monkeypatch.setattr("petmind.api.get_analysis_provider", lambda: ExplodingProvider())
    response = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "enqueue-only",
    })
    assert response.status_code == 202
    assert response.json()["status"] == AnalysisStatus.queued


def test_worker_heartbeat_is_persisted(client_with_uploaded_media):
    from petmind.worker import record_heartbeat
    with SessionLocal() as db:
        record_heartbeat(db, worker_id="worker-test")
        heartbeat = db.get(WorkerHeartbeat, "worker-test")
        assert heartbeat.role == "analysis"
        assert heartbeat.last_seen_at is not None


def test_stale_dispatcher_cannot_overwrite_new_lease(client_with_uploaded_media, monkeypatch):
    client, headers, cat, media = client_with_uploaded_media
    created = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "lease-owner-check",
    }).json()

    class LeaseStealingProvider:
        def dispatch(self, **kwargs):
            with SessionLocal() as db:
                from petmind.models import Analysis
                job = db.get(Analysis, created["id"])
                job.lease_owner = "replacement-worker"
                db.commit()
            return AnalysisDispatch(provider="reserved", provider_job_id="stale-result", accepted=True)

    settings = SimpleNamespace(
        analysis_provider="http", processing_timeout_seconds=120,
        worker_max_attempts=3, worker_poll_seconds=0.1,
    )
    monkeypatch.setattr("petmind.worker.get_settings", lambda: settings)
    monkeypatch.setattr("petmind.worker.get_analysis_provider", lambda: LeaseStealingProvider())
    from petmind.worker import process_next_job
    assert process_next_job() is True
    with SessionLocal() as db:
        from petmind.models import Analysis
        job = db.get(Analysis, created["id"])
        assert job.lease_owner == "replacement-worker"
        assert job.provider_job_id is None
