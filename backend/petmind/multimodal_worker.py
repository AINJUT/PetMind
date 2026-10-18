"""Runs an inline vision request under the existing worker lease."""
import hashlib
import hmac
from datetime import timedelta
from sqlalchemy import select, update
from .ai.multimodal import MultimodalProvider, PROMPT_VERSION
from .ai.provider import ProviderDispatchError
from .models import Analysis, AnalysisStatus, AnalysisConsent, MediaAsset, utcnow
from .storage import get_storage


def process_multimodal_job(db, job, settings):
    analysis_id, media_id, lease_owner = job.id, job.media_id, job.lease_owner
    attempt_count = job.attempt_count + 1
    claimed = db.execute(update(Analysis).where(
        Analysis.id == analysis_id, Analysis.status == AnalysisStatus.queued,
    ).values(status=AnalysisStatus.processing, provider="multimodal", attempt_count=attempt_count,
             lease_owner=lease_owner, lease_expires_at=job.lease_expires_at,
             processing_started_at=utcnow()).execution_options(synchronize_session=False))
    db.expire(job)  # Discard ORM lease dirtiness; the conditional UPDATE owns the claim.
    db.commit()
    if not claimed.rowcount:
        return True
    db.expire_all()
    try:
        consent = db.scalar(select(AnalysisConsent).where(
            AnalysisConsent.analysis_id == analysis_id,
            AnalysisConsent.policy_version == "vision-external-v1",
            AnalysisConsent.revoked_at.is_(None),
        ))
        if consent is None:
            raise ProviderDispatchError("external_consent_required", False)
        media = db.get(MediaAsset, media_id)
        if media is None:
            raise ProviderDispatchError("storage_unavailable", False)
        raw = get_storage().read_bytes(media)
        if len(raw) != media.byte_size or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), media.sha256):
            raise ProviderDispatchError("invalid_image", False)
        content_type = media.content_type
        db.rollback()
        result = MultimodalProvider(settings).analyze(raw, content_type)
        report = result.report
        has_scores = report.image_usable and any(unit.score is not None for unit in report.unit_values)
        values = dict(
            status=AnalysisStatus.succeeded if has_scores else AnalysisStatus.unable,
            observation=report.model_dump(), explanation=report.summary,
            provider_job_id=result.response_id, provider_trace_id=result.response_id,
            model_version=result.model, dataset_version=None, contract_version=PROMPT_VERSION,
            inference_ms=result.inference_ms, simulated=False,
            pain_score=None, risk_level=None, confidence=None, quality_score=None, quality_checks=None,
            failure_code=None if has_scores else "observation_unscorable", completed_at=utcnow(),
        )
    except Exception as exc:
        db.rollback()
        error = exc if isinstance(exc, ProviderDispatchError) else ProviderDispatchError("storage_unavailable", True)
        if error.retryable and attempt_count < settings.worker_max_attempts:
            values = dict(status=AnalysisStatus.queued, next_attempt_at=utcnow()+timedelta(seconds=2**attempt_count),
                          processing_started_at=None, failure_code=None)
        else:
            values = dict(status=AnalysisStatus.failed, failure_code=error.code, completed_at=utcnow())
    values.update(lease_owner=None, lease_expires_at=None)
    db.execute(update(Analysis).where(
        Analysis.id == analysis_id, Analysis.status == AnalysisStatus.processing,
        Analysis.lease_owner == lease_owner,
    ).values(**values).execution_options(synchronize_session=False))
    db.commit()
    return True
