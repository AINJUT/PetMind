import logging
import time
import uuid
from datetime import timedelta

from sqlalchemy import func, select, update

from .ai import DemoAnalysisProvider, ProviderDispatchError, get_analysis_provider
from .config import get_settings
from .database import SessionLocal, supports_skip_locked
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
    from .pilot_jobs import expire_overdue
    expired_deadlines=expire_overdue(db,now)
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
        if job.provider in ("local", "multimodal"):
            from .pilot_quota import settle_quota
            changed=db.execute(update(Analysis).where(Analysis.id==job.id,Analysis.status==job.status,Analysis.lease_owner==job.lease_owner,Analysis.lease_expires_at<now).values(status=AnalysisStatus.failed,failure_code="processing_timeout",completed_at=now,lease_owner=None,lease_expires_at=None).execution_options(synchronize_session=False))
            if changed.rowcount:settle_quota(db,job.id,"technical_failure")
        elif job.attempt_count < settings.worker_max_attempts:
            job.status = AnalysisStatus.queued
            job.next_attempt_at = utcnow()
            job.processing_started_at = None
            job.lease_owner = None
            job.lease_expires_at = None
        else:
            job.status = AnalysisStatus.failed
            job.failure_code = "processing_timeout"
            job.completed_at = utcnow()
    if stale or expired.rowcount or expired_deadlines:
        db.commit()


def process_next_job(analysis_id=None) -> bool:
    settings = get_settings()
    with SessionLocal() as db:
        record_heartbeat(db)
        if analysis_id is None:
            recover_stale_jobs(db)
        else:
            from .pilot_jobs import expire_overdue
            if expire_overdue(db,utcnow(),analysis_id):db.commit()
        job = db.scalar(
            select(Analysis)
            .where(Analysis.status == AnalysisStatus.queued, Analysis.next_attempt_at <= utcnow(), *([Analysis.id==analysis_id] if analysis_id is not None else []))
            .order_by(Analysis.created_at.asc())
            .with_for_update(skip_locked=supports_skip_locked(db))
            .limit(1)
        )
        if not job:
            return False
        job.lease_owner = str(uuid.uuid4())
        job.lease_expires_at = utcnow() + timedelta(seconds=settings.processing_timeout_seconds)
        if settings.analysis_provider in ("local", "multimodal"):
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
        try:
            if not process_next_job():
                time.sleep(settings.worker_poll_seconds)
        except KeyboardInterrupt:
            raise
        except Exception:
            logger.exception("analysis worker loop failed; retrying after poll interval")
            time.sleep(settings.worker_poll_seconds)


if __name__ == "__main__":
    import argparse
    parser=argparse.ArgumentParser(description="Run observation jobs, or exactly one selected task")
    parser.add_argument('--analysis-id',help='Only process this queued task once, never another task')
    args=parser.parse_args()
    if args.analysis_id is not None:
        raise SystemExit(0 if process_next_job(analysis_id=args.analysis_id) else 2)
    run_forever()
