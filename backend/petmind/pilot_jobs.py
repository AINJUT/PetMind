"""Submission deadlines and owner-scoped reuse, independent of browser lifetime."""
from datetime import timedelta
from sqlalchemy import select,update
from .models import Analysis,AnalysisStatus,MediaAsset,MediaStatus,utcnow
from .pilot_quota import settle_quota

ACTIVE=(AnalysisStatus.queued,AnalysisStatus.processing,AnalysisStatus.dispatching,AnalysisStatus.awaiting_provider)

def find_reusable_result(db,user,cat,image_sha,model_version,marker_version,now):
    from .ai.multimodal import PROMPT_VERSION
    return db.scalar(select(Analysis).join(MediaAsset,Analysis.media_id==MediaAsset.id).where(
        Analysis.user_id==user.id,Analysis.cat_id==cat,MediaAsset.user_id==user.id,
        MediaAsset.sha256==image_sha,MediaAsset.status==MediaStatus.uploaded,
        Analysis.simulated.is_(False),Analysis.cache_source_id.is_(None),
        Analysis.status.in_((AnalysisStatus.succeeded,AnalysisStatus.unable)),Analysis.observation.is_not(None),
        Analysis.completed_at>=now-timedelta(minutes=10),Analysis.completed_at<=now,
        Analysis.request_model==model_version,Analysis.marker_rule_version==marker_version,
        Analysis.contract_version==PROMPT_VERSION).order_by(Analysis.completed_at.desc()).limit(1))

def expire_overdue(db,now,analysis_id=None):
    query=select(Analysis.id).where(Analysis.status.in_(ACTIVE),Analysis.deadline_at<=now)
    if analysis_id is not None:query=query.where(Analysis.id==analysis_id)
    count=0
    for identifier in list(db.scalars(query)):
        changed=db.execute(update(Analysis).where(Analysis.id==identifier,Analysis.status.in_(ACTIVE),Analysis.deadline_at<=now).values(
            status=AnalysisStatus.failed,failure_code='evaluation_deadline_exceeded',completed_at=now,lease_owner=None,lease_expires_at=None))
        if changed.rowcount:settle_quota(db,identifier,'technical_failure');count+=1
    return count


def cancel_for_deletion(db, jobs):
    from .pilot_quota import settle_quota
    for job in jobs:
        db.execute(update(Analysis).where(Analysis.id==job.id,Analysis.status.in_(ACTIVE)).values(status=AnalysisStatus.failed,failure_code='deleted_by_owner',completed_at=utcnow(),lease_owner=None,lease_expires_at=None).execution_options(synchronize_session=False))
        settle_quota(db,job.id,'technical_failure')
