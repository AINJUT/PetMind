"""Data expiry queues actual object deletion; it never declares queued objects erased."""
from dataclasses import dataclass
from datetime import timedelta
from sqlalchemy import select,update,func
from .models import MediaAsset,MediaStatus,UsageScope,TrainingSample,StorageDeletionJob,Analysis,utcnow
from .security import as_aware
from .config import get_settings

@dataclass
class RetentionRun:
    scheduled:int=0
    records_deleted:int=0

def enqueue_keys(db,keys):
    known={x.object_key for x in db.new if isinstance(x,StorageDeletionJob)}
    for key in set(keys):
        if key and key not in known and db.scalar(select(StorageDeletionJob.id).where(StorageDeletionJob.object_key==key)) is None:
            media=db.scalar(select(MediaAsset).where(MediaAsset.object_key==key))
            after=max(utcnow(),as_aware(media.created_at)+timedelta(seconds=901)) if media and get_settings().storage_backend=="s3" else utcnow()
            db.add(StorageDeletionJob(object_key=key,next_attempt_at=after));known.add(key)

def register_training_copy(db,media,object_key):
    if media.expires_at is None:raise ValueError('source expiry required')
    if media.usage_scope!=UsageScope.training_opt_in:raise ValueError('training consent required')
    old=db.scalar(select(TrainingSample).where(TrainingSample.object_key==object_key))
    if old:return old
    sample=TrainingSample(source_media_id=media.id,user_id=media.user_id,object_key=object_key,expires_at=media.expires_at,state='pending_review',annotation_source='model_unvalidated')
    db.add(sample);db.flush();return sample

def schedule_retention(db,media,first_uploaded_at):
    prior=db.scalar(select(func.min(MediaAsset.expires_at)).where(MediaAsset.user_id==media.user_id,MediaAsset.sha256==media.sha256,MediaAsset.expires_at.is_not(None))) if media.sha256 else None
    deadline=as_aware(first_uploaded_at)+timedelta(days=30)
    if prior:deadline=min(deadline,as_aware(prior))
    media.expires_at=min(as_aware(media.expires_at),deadline) if media.expires_at else deadline
    if media.usage_scope==UsageScope.training_opt_in:register_training_copy(db,media,media.object_key)

def revoke_media_training(db,media_ids):
    samples=list(db.scalars(select(TrainingSample).where(TrainingSample.source_media_id.in_(media_ids)))) if media_ids else []
    keys=[]
    for sample in samples:sample.state='revoked';sample.annotation=None;keys.append(sample.object_key)
    enqueue_keys(db,keys)

def withdraw_training(db,user,now):
    user.training_consent=False;user.training_consent_at=now
    media=list(db.scalars(select(MediaAsset).where(MediaAsset.user_id==user.id)))
    originals={m.object_key for m in media}
    for item in media:item.usage_scope=UsageScope.analysis_only
    samples=list(db.scalars(select(TrainingSample).where(TrainingSample.user_id==user.id)))
    keys=[]
    for sample in samples:
        sample.state='revoked';sample.annotation=None
        if sample.object_key not in originals:keys.append(sample.object_key)
    enqueue_keys(db,keys)

def expire_due_media(db,now):
    result=RetentionRun()
    for media in list(db.scalars(select(MediaAsset).where(MediaAsset.expires_at<=now,MediaAsset.status!=MediaStatus.deleted))):
        revoke_media_training(db,[media.id]);enqueue_keys(db,[media.object_key])
        media.status=MediaStatus.deleted;media.deleted_at=now;media.upload_token_hash=None
        db.execute(update(Analysis).where(Analysis.media_id==media.id).values(image_expired=True))
        result.scheduled+=1
    # Copies remain independently discoverable if their original media row was removed.
    for sample in list(db.scalars(select(TrainingSample).where(TrainingSample.expires_at<=now,TrainingSample.state!='expired'))):
        sample.state='expired';sample.annotation=None;enqueue_keys(db,[sample.object_key])
    for analysis in list(db.scalars(select(Analysis).where(Analysis.records_expire_at<=now))):
        db.delete(analysis);result.records_deleted+=1
    return result
