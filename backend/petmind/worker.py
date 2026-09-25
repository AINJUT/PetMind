import logging
import time
from datetime import timedelta

from sqlalchemy import select

from .ai import DemoAnalysisProvider
from .config import get_settings
from .database import SessionLocal
from .models import Analysis, AnalysisStatus, utcnow
from .schemas import ProviderResultIn
from .services import apply_provider_result


logger = logging.getLogger("petmind.worker")


def recover_stale_jobs(db):
    settings = get_settings()
    deadline = utcnow() - timedelta(seconds=settings.processing_timeout_seconds)
    stale = list(
        db.scalars(
            select(Analysis).where(
                Analysis.status == AnalysisStatus.processing,
                Analysis.processing_started_at < deadline,
            )
        )
    )
    for job in stale:
        if job.attempt_count < settings.worker_max_attempts:
            job.status = AnalysisStatus.queued
            job.next_attempt_at = utcnow()
            job.processing_started_at = None
        else:
            job.status = AnalysisStatus.failed
            job.failure_code = "processing_timeout"
            job.completed_at = utcnow()
    if stale:
        db.commit()


def process_next_job() -> bool:
    settings = get_settings()
    with SessionLocal() as db:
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
        if settings.analysis_provider != "demo":
            job.status = AnalysisStatus.awaiting_provider
            job.provider = "reserved"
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
                job.failure_code = "provider_execution_failed"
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
