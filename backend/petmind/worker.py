from decimal import Decimal
import hashlib
import hmac
import logging
import time
import uuid
from datetime import timedelta

from sqlalchemy import func, select, update

from .ai import DemoAnalysisProvider, ProviderDispatchError, get_analysis_provider, get_local_vision_provider
from .config import get_settings, resolve_analysis_provider
from .database import SessionLocal, supports_skip_locked
from .models import Analysis, AnalysisStatus, FGSResult, MediaAsset, RiskLevel, WorkerHeartbeat, utcnow
from .observation import ObservationReport
from .schemas import ProviderResultIn
from .services import apply_provider_result
from .storage import get_storage, valid_image_bytes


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
        if job.provider=="multimodal":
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


def process_local_vision_job(db, job, settings) -> bool:
    """Run local SSD + 48-landmark + pain classifier inference under the worker lease."""
    analysis_id, media_id, lease_owner = job.id, job.media_id, job.lease_owner
    attempt_count = job.attempt_count + 1
    claimed = db.execute(
        update(Analysis)
        .where(Analysis.id == analysis_id, Analysis.status == AnalysisStatus.queued)
        .values(
            status=AnalysisStatus.processing,
            provider="local-vision",
            attempt_count=attempt_count,
            lease_owner=lease_owner,
            lease_expires_at=job.lease_expires_at,
            processing_started_at=utcnow(),
        )
        .execution_options(synchronize_session=False)
    )
    db.expire(job)
    db.commit()
    if not claimed.rowcount:
        return True
    db.expire_all()
    fgs_payload = None
    try:
        media = db.get(MediaAsset, media_id)
        if media is None:
            raise ProviderDispatchError("storage_unavailable", False)
        if media.status.value != "uploaded":
            raise ProviderDispatchError("invalid_image", False)
        try:
            raw = get_storage().read_bytes(media)
        except Exception as exc:
            logger.exception("failed reading media bytes for local analysis %s", analysis_id)
            raise ProviderDispatchError("storage_unavailable", True) from exc
        if (
            len(raw) != media.byte_size
            or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), media.sha256)
            or not valid_image_bytes(raw, media.content_type)
        ):
            raise ProviderDispatchError("invalid_image", False)
        content_type = media.content_type
        db.rollback()

        manifest = getattr(settings, "local_pain_manifest_path", "") or None
        device = getattr(settings, "vision_device", "auto") or "auto"
        provider = get_local_vision_provider(manifest_path=manifest, device=device)
        result = provider.analyze(raw, content_type)
        validated_obs = ObservationReport.model_validate(result["observation"]).model_dump()
        status_val = AnalysisStatus(result["status"])
        risk_val = RiskLevel(result["risk_level"]) if result.get("risk_level") else RiskLevel.unable
        fgs_payload = result.get("fgs") if status_val == AnalysisStatus.succeeded else None
        values = dict(
            status=status_val,
            provider="local-vision",
            simulated=False,
            quality_score=result.get("quality_score"),
            quality_checks=result.get("quality_checks"),
            pain_score=Decimal(str(result["pain_score"])) if result.get("pain_score") is not None else None,
            risk_level=risk_val,
            confidence=Decimal(str(result["confidence"])) if result.get("confidence") is not None else None,
            explanation=result.get("explanation"),
            observation=validated_obs,
            failure_code=result.get("failure_code"),
            model_version=result.get("model_version"),
            dataset_version=result.get("dataset_version"),
            contract_version="local-vision-v1",
            provider_trace_id=result.get("provider_trace_id"),
            inference_ms=result.get("inference_ms"),
            completed_at=utcnow(),
        )
    except Exception as exc:
        db.rollback()
        if isinstance(exc, ProviderDispatchError):
            code = exc.code
            logger.warning("local vision analysis failed: analysis_id=%s code=%s", analysis_id, code)
        else:
            logger.exception("unexpected error in local vision analysis %s", analysis_id)
            code = "internal_error"
        values = dict(status=AnalysisStatus.failed, failure_code=code, completed_at=utcnow())

    values.update(lease_owner=None, lease_expires_at=None)
    changed = db.execute(
        update(Analysis)
        .where(
            Analysis.id == analysis_id,
            Analysis.status == AnalysisStatus.processing,
            Analysis.lease_owner == lease_owner,
            Analysis.lease_expires_at > utcnow(),
        )
        .values(**values)
        .execution_options(synchronize_session=False)
    )
    if changed.rowcount and fgs_payload is not None:
        existing_fgs = db.get(FGSResult, analysis_id)
        if existing_fgs is not None:
            for k in ("ear_score", "orbital_score", "muzzle_score", "whisker_score", "head_score"):
                setattr(existing_fgs, k, int(fgs_payload[k]))
        else:
            db.add(
                FGSResult(
                    analysis_id=analysis_id,
                    ear_score=int(fgs_payload["ear_score"]),
                    orbital_score=int(fgs_payload["orbital_score"]),
                    muzzle_score=int(fgs_payload["muzzle_score"]),
                    whisker_score=int(fgs_payload["whisker_score"]),
                    head_score=int(fgs_payload["head_score"]),
                )
            )
    db.commit()
    return True


def process_next_job(analysis_id=None) -> bool:
    settings = get_settings()
    effective_provider = resolve_analysis_provider(settings)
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
        if effective_provider == "multimodal":
            from .multimodal_worker import process_multimodal_job
            return process_multimodal_job(db, job, settings)
        if effective_provider == "local":
            return process_local_vision_job(db, job, settings)
        if effective_provider != "demo":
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
