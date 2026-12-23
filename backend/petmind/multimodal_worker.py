"""Runs an inline vision request under the existing worker lease."""
import hashlib
import hmac
import logging
from datetime import timedelta
from sqlalchemy import select, update
from .ai.multimodal import MultimodalProvider, PROMPT_VERSION
from .ai.provider import ProviderDispatchError
from .models import Analysis, AnalysisStatus, AnalysisConsent, MediaAsset, utcnow
from .storage import get_storage
from .automatic_localization import localize_observation

logger = logging.getLogger("petmind.multimodal_worker")


def process_multimodal_job(db, job, settings):
    analysis_id, media_id, lease_owner = job.id, job.media_id, job.lease_owner
    attempt_count = job.attempt_count + 1
    local = settings.analysis_provider == "local"
    deadline=job.deadline_at
    from .security import as_aware
    from .pilot_quota import settle_quota
    from .pilot_budget import record_attempt,reconcile_budget
    from .models import PilotBudgetReservation
    dispatched=False
    observed_usage=None
    response_received=False
    attempt_id=analysis_id+':'+str(attempt_count)
    if deadline and as_aware(deadline)<=utcnow():
        from .pilot_jobs import expire_overdue
        expire_overdue(db,utcnow(),analysis_id);db.commit();return True
    claimed = db.execute(update(Analysis).where(
        Analysis.id == analysis_id, Analysis.status == AnalysisStatus.queued,
    ).values(status=AnalysisStatus.processing, provider=settings.analysis_provider, attempt_count=attempt_count,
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
            AnalysisConsent.policy_version == ("P0-2026-09" if local else "vision-external-v1"),
            AnalysisConsent.revoked_at.is_(None),
        ))
        if consent is None:
            raise ProviderDispatchError("analysis_consent_required" if local else "external_consent_required", False)
        media = db.get(MediaAsset, media_id)
        if media is None:
            raise ProviderDispatchError("storage_unavailable", False)
        if media.status.value!='uploaded':raise ProviderDispatchError('invalid_image',False)
        try:
            raw = get_storage().read_bytes(media)
        except Exception as exc:
            logger.exception("failed reading media bytes for analysis %s", analysis_id)
            raise ProviderDispatchError("storage_unavailable", True) from exc
        if len(raw) != media.byte_size or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), media.sha256):
            raise ProviderDispatchError("invalid_image", False)
        content_type = media.content_type
        db.rollback()
        if settings.pilot_enabled:
            # Linearize dispatch intent with deletion/recovery before recording a paid attempt.
            dispatch_claim=db.execute(update(Analysis).where(Analysis.id==analysis_id,Analysis.status==AnalysisStatus.processing,Analysis.lease_owner==lease_owner,Analysis.lease_expires_at>utcnow(),Analysis.deadline_at>utcnow()).values(status=AnalysisStatus.processing).execution_options(synchronize_session=False))
            if not dispatch_claim.rowcount:raise ProviderDispatchError('dispatch_cancelled',False)
            hold=db.get(PilotBudgetReservation,analysis_id)
            if hold is None or hold.state!='held':raise ProviderDispatchError('pilot_reservation_missing',False)
            current=db.get(Analysis,analysis_id)
            if current is None or current.request_model!=settings.multimodal_model or hold.pricing_version!=settings.pilot_pricing_version or not settings.pilot_pricing_valid_until or as_aware(settings.pilot_pricing_valid_until)<=utcnow():
                raise ProviderDispatchError('pilot_configuration_changed',False)
            record_attempt(db,analysis_id,attempt_id,None,'started');db.commit()
        remaining=(as_aware(deadline)-utcnow()).total_seconds() if deadline else settings.multimodal_timeout_seconds
        if remaining<=0:raise ProviderDispatchError('evaluation_deadline_exceeded',False)
        call_settings=settings.model_copy(update={'multimodal_timeout_seconds':min(settings.multimodal_timeout_seconds,remaining)})
        if local:
            from .local_pain import analyze
            result = analyze(raw)
        else:
            dispatched=True
            result = MultimodalProvider(call_settings).analyze(raw, content_type)
        response_received=True;observed_usage=result.usage
        if settings.pilot_enabled:record_attempt(db,analysis_id,attempt_id,observed_usage,'completed')
        if deadline and as_aware(deadline)<=utcnow():raise ProviderDispatchError('evaluation_deadline_exceeded',False)
        report = result.report
        if not local or report.localization is None:
            report.localization = localize_observation(raw, report)
        if local:
            report.localization.detection_source = "local_ssd"
            has_scores = report.image_usable and report.local_prediction is not None
        else:
            has_scores = report.image_usable and any(unit.score is not None for unit in report.unit_values)
        values = dict(
            status=AnalysisStatus.succeeded if has_scores else AnalysisStatus.unable,
            observation=report.model_dump(), explanation=report.summary,
            provider_job_id=result.response_id, provider_trace_id=result.response_id,
            model_version=result.model, dataset_version=None, contract_version=result.model if local else PROMPT_VERSION,
            inference_ms=result.inference_ms, simulated=False,
            pain_score=None, risk_level=None, confidence=None, quality_score=None, quality_checks=None,
            failure_code=None if has_scores else "observation_unscorable", completed_at=utcnow(),
        )
    except Exception as exc:
        db.rollback()
        if isinstance(exc, ProviderDispatchError):
            error = exc
            logger.warning("multimodal analysis failed: analysis_id=%s code=%s", analysis_id, error.code)
        else:
            logger.exception("unexpected error processing multimodal analysis %s", analysis_id)
            error = ProviderDispatchError("internal_error", True)
        values = dict(status=AnalysisStatus.failed, failure_code=error.code, completed_at=utcnow())
    if settings.pilot_enabled and 'status' in values and values['status']==AnalysisStatus.failed:
        record_attempt(db,analysis_id,attempt_id,observed_usage,'completed' if response_received else 'unknown' if dispatched else 'not_dispatched')
    if deadline and as_aware(deadline)<=utcnow():
        values=dict(status=AnalysisStatus.failed,failure_code='evaluation_deadline_exceeded',completed_at=utcnow())
    values.update(lease_owner=None, lease_expires_at=None)
    changed=db.execute(update(Analysis).where(
        Analysis.id == analysis_id, Analysis.status == AnalysisStatus.processing,
        Analysis.lease_owner == lease_owner, Analysis.lease_expires_at > utcnow(),
    ).values(**values).execution_options(synchronize_session=False))
    if changed.rowcount and values['status'] in (AnalysisStatus.succeeded,AnalysisStatus.unable):
        from .models import TrainingSample
        db.execute(update(TrainingSample).where(TrainingSample.source_media_id==media_id,TrainingSample.state=='pending_review',TrainingSample.expires_at>utcnow()).values(annotation=report.model_dump(),annotation_source='model_unvalidated'))
    if changed.rowcount:
        outcome='technical_failure' if values['status']==AnalysisStatus.failed else 'valid_result' if values['status']==AnalysisStatus.succeeded and report.reference_total is not None else 'valid_unscorable'
        settle_quota(db,analysis_id,outcome)
        if settings.pilot_enabled and not dispatched and db.get(PilotBudgetReservation,analysis_id):
            db.expire_all()
            reconcile_budget(db,analysis_id,0,'local validation failed before external dispatch')
    db.commit()
    return True
