import logging
import time
import uuid
from datetime import timedelta

from sqlalchemy import func, select, update

from .ai import DemoAnalysisProvider, ProviderDispatchError, get_analysis_provider
from .config import get_settings
from .database import SessionLocal
from .models import Analysis, AnalysisStatus, WorkerHeartbeat, utcnow
from .schemas import ProviderResultIn
from .services import apply_provider_result


logger = logging.getLogger("petmind.worker")
WORKER_ID = str(uuid.uuid4())


def record_heartbeat(db, worker_id=WORKER_ID, role="analysis"):
    heartbeat = db.get(WorkerHeartbeat, worker_id)
    if heartbeat:
        heartbeat.last_seen_at = utcnow()
    else:
        db.add(WorkerHeartbeat(worker_id=worker_id, role=role, details={"version": "p0"}))
    db.commit()


def recover_stale_jobs(db):
    settings = get_settings()
    now = utcnow()
    provider_deadline = now - timedelta(seconds=settings.provider_result_timeout_seconds)
    # A conditional update preserves a result committed before this timeout scan.
    # Accepted tasks are not redispatched: a late result cannot identify a new attempt.
    expired = db.execute(
        update(Analysis).where(
            Analysis.status == AnalysisStatus.awaiting_provider,
            func.coalesce(Analysis.processing_started_at, Analysis.created_at) <= provider_deadline,
        ).values(
            status=AnalysisStatus.failed,
            failure_code="provider_timeout",
            completed_at=now,
            lease_owner=None,
            lease_expires_at=None,
        ).execution_options(synchronize_session=False)
    )
    stale = list(
        db.scalars(
            select(Analysis).where(
                Analysis.status.in_((AnalysisStatus.processing, AnalysisStatus.dispatching)),
                Analysis.lease_expires_at < utcnow(),
            )
        )
    )
    for job in stale:
        if job.attempt_count < settings.worker_max_attempts:
            job.status = AnalysisStatus.queued
            job.next_attempt_at = utcnow()
            job.processing_started_at = None
            job.lease_owner = None
            job.lease_expires_at = None
        else:
            job.status = AnalysisStatus.failed
            job.failure_code = "processing_timeout"
            job.completed_at = utcnow()
    if stale or expired.rowcount:
        db.commit()


def process_next_job() -> bool:
    settings = get_settings()
    with SessionLocal() as db:
        record_heartbeat(db)
        recover_stale_jobs(db)
        job = db.scalar(
            select(Analysis)
            .where(Analysis.status == AnalysisStatus.queued, Analysis.next_attempt_at <= utcnow())
            .order_by(Analysis.created_at.asc())
            .with_for_update(skip_locked=True)
            .limit(1)
        )
        if not job:
            return False
        job.lease_owner = str(uuid.uuid4())
        job.lease_expires_at = utcnow() + timedelta(seconds=settings.processing_timeout_seconds)
        if settings.analysis_provider == "multimodal":
            from .multimodal_worker import process_multimodal_job
            return process_multimodal_job(db, job, settings)
        if settings.analysis_provider != "demo":
            media_key = db.get(__import__("petmind.models", fromlist=["MediaAsset"]).MediaAsset, job.media_id).object_key
            job.status = AnalysisStatus.dispatching
            job.processing_started_at = utcnow()
            job.attempt_count += 1
            analysis_id = job.id
            lease_owner = job.lease_owner
            attempt_count = job.attempt_count
            db.commit()
            try:
                dispatch = get_analysis_provider().dispatch(analysis_id=analysis_id, object_key=media_key)
                values = {
                    "provider": dispatch.provider,
                    "provider_job_id": dispatch.provider_job_id,
                    "status": AnalysisStatus.awaiting_provider if dispatch.accepted else AnalysisStatus.failed,
                    "lease_owner": None,
                    "lease_expires_at": None,
                    "processing_started_at": utcnow(),
                }
                if not dispatch.accepted:
                    values.update(failure_code="provider_unavailable", completed_at=utcnow())
                db.execute(update(Analysis).where(
                    Analysis.id == analysis_id,
                    Analysis.status == AnalysisStatus.dispatching,
                    Analysis.lease_owner == lease_owner,
                ).values(**values))
                db.commit()
            except ProviderDispatchError as exc:
                db.rollback()
                if exc.retryable and attempt_count < settings.worker_max_attempts:
                    values = dict(
                        status=AnalysisStatus.queued,
                        next_attempt_at=utcnow() + timedelta(seconds=2 ** attempt_count),
                        processing_started_at=None,
                        lease_owner=None,
                        lease_expires_at=None,
                    )
                else:
                    values = dict(
                        status=AnalysisStatus.failed,
                        failure_code="retry_exhausted" if exc.retryable else exc.code,
                        completed_at=utcnow(),
                        lease_owner=None,
                        lease_expires_at=None,
                    )
                db.execute(update(Analysis).where(
                    Analysis.id == analysis_id,
                    Analysis.status == AnalysisStatus.dispatching,
                    Analysis.lease_owner == lease_owner,
                ).values(**values))
                db.commit()
            except Exception:
                db.rollback()
                if attempt_count < settings.worker_max_attempts:
                    values = dict(
                        status=AnalysisStatus.queued,
                        next_attempt_at=utcnow() + timedelta(seconds=2 ** attempt_count),
                        processing_started_at=None,
                        lease_owner=None,
                        lease_expires_at=None,
                    )
                else:
                    values = dict(
                        status=AnalysisStatus.failed,
                        failure_code="retry_exhausted",
                        completed_at=utcnow(),
                        lease_owner=None,
                        lease_expires_at=None,
                    )
                db.execute(update(Analysis).where(
                    Analysis.id == analysis_id,
                    Analysis.status == AnalysisStatus.dispatching,
                    Analysis.lease_owner == lease_owner,
                ).values(**values))
                db.commit()
            return True
        job.status = AnalysisStatus.processing
        job.provider = DemoAnalysisProvider.provider_name
        job.processing_started_at = utcnow()
        job.attempt_count += 1
        scenario = (job.provider_job_id or "demo:low").split(":", 1)[-1]
        db.commit()
        try:
            payload = DemoAnalysisProvider().result(scenario)
            job = db.get(Analysis, job.id)
            job.simulated = True
            apply_provider_result(db, job, ProviderResultIn.model_validate(payload))
        except Exception:
            analysis_id = job.id
            db.rollback()
            logger.exception("analysis job failed", extra={"analysis_id": analysis_id})
            job = db.get(Analysis, analysis_id)
            if job.attempt_count < settings.worker_max_attempts:
                job.status = AnalysisStatus.queued
                job.next_attempt_at = utcnow() + timedelta(seconds=2 ** job.attempt_count)
                job.processing_started_at = None
            else:
                job.status = AnalysisStatus.failed
                job.failure_code = "provider_contract_invalid"
                job.completed_at = utcnow()
            db.commit()
        return True


def run_forever():
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    while True:
        if not process_next_job():
            time.sleep(settings.worker_poll_seconds)


if __name__ == "__main__":
    run_forever()
