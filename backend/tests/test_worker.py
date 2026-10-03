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
        provider_result_timeout_seconds=300, worker_max_attempts=3, worker_poll_seconds=0.1,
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


def test_provider_wait_expires_without_redispatch(client_with_uploaded_media, monkeypatch):
    from datetime import timedelta
    from petmind.ai.provider import DemoAnalysisProvider
    from petmind.models import Analysis, utcnow
    from petmind.worker import process_next_job, recover_stale_jobs

    client, headers, cat, media = client_with_uploaded_media
    created = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "callback-timeout",
    }).json()
    start = utcnow()
    clock = [start]
    settings = SimpleNamespace(
        analysis_provider="http", processing_timeout_seconds=120,
        provider_result_timeout_seconds=300, worker_max_attempts=3,
    )
    monkeypatch.setattr("petmind.worker.get_settings", lambda: settings)
    monkeypatch.setattr("petmind.worker.utcnow", lambda: clock[0])

    class AcceptingProvider:
        def dispatch(self, **kwargs):
            clock[0] = start + timedelta(seconds=20)
            return AnalysisDispatch(provider="reserved", provider_job_id="accepted-job", accepted=True)

    monkeypatch.setattr("petmind.worker.get_analysis_provider", lambda: AcceptingProvider())
    assert process_next_job() is True
    start = clock[0]  # The callback deadline starts at acceptance, not submission.
    clock[0] = start + timedelta(seconds=299)
    with SessionLocal() as db:
        recover_stale_jobs(db)
        assert db.get(Analysis, created["id"]).status == AnalysisStatus.awaiting_provider
    clock[0] = start + timedelta(seconds=300)
    with SessionLocal() as db:
        recover_stale_jobs(db)
        job = db.get(Analysis, created["id"])
        assert job.status == AnalysisStatus.failed
        assert job.failure_code == "provider_timeout"
        assert job.completed_at is not None
        assert job.attempt_count == 1
    assert process_next_job() is False
    callback = client.post("/internal/v1/analyses/{}/result".format(created["id"]),
                           headers={"X-Internal-Token": "test-internal-token"},
                           json=DemoAnalysisProvider().result("low"))
    assert callback.status_code == 409
    result = client.get("/api/v1/analyses/" + created["id"], headers=headers).json()
    assert result["status"] == "failed"
    assert result["fgs"] is None


def test_provider_result_completed_before_deadline_is_preserved(client_with_uploaded_media, monkeypatch):
    from datetime import timedelta
    from petmind.ai.provider import DemoAnalysisProvider
    from petmind.models import Analysis, utcnow
    from petmind.worker import recover_stale_jobs

    client, headers, cat, media = client_with_uploaded_media
    created = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "callback-in-time",
    }).json()
    start = utcnow()
    with SessionLocal() as db:
        job = db.get(Analysis, created["id"])
        job.status = AnalysisStatus.awaiting_provider
        job.processing_started_at = start
        db.commit()
    callback = client.post("/internal/v1/analyses/{}/result".format(created["id"]),
                           headers={"X-Internal-Token": "test-internal-token"},
                           json=DemoAnalysisProvider().result("low"))
    assert callback.status_code == 200
    monkeypatch.setattr("petmind.worker.utcnow", lambda: start + timedelta(seconds=301))
    with SessionLocal() as db:
        recover_stale_jobs(db)
        job = db.get(Analysis, created["id"])
        assert job.status == AnalysisStatus.succeeded
        assert job.failure_code is None
        assert job.fgs is not None


def test_legacy_provider_wait_without_start_time_expires(client_with_uploaded_media, monkeypatch):
    from datetime import timedelta
    from petmind.models import Analysis, utcnow
    from petmind.worker import recover_stale_jobs

    client, headers, cat, media = client_with_uploaded_media
    created = client.post("/api/v1/analyses", headers=headers, json={
        "cat_id": cat["id"], "media_id": media["id"], "client_request_id": "legacy-callback-timeout",
    }).json()
    now = utcnow()
    with SessionLocal() as db:
        job = db.get(Analysis, created["id"])
        job.status = AnalysisStatus.awaiting_provider
        job.processing_started_at = None
        job.created_at = now - timedelta(seconds=301)
        db.commit()
    monkeypatch.setattr("petmind.worker.utcnow", lambda: now)
    with SessionLocal() as db:
        recover_stale_jobs(db)
        job = db.get(Analysis, created["id"])
        assert job.status == AnalysisStatus.failed
        assert job.failure_code == "provider_timeout"
