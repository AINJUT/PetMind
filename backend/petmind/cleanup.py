import logging
import time
import uuid
from datetime import timedelta

from sqlalchemy import select

from .config import get_settings
from .database import SessionLocal, supports_skip_locked
from .models import MediaAsset, StorageDeletionJob, utcnow
from .storage import get_storage

logger = logging.getLogger("petmind.cleanup")
CLEANUP_WORKER_ID = str(uuid.uuid4())
RETENTION_INTERVAL_SECONDS = 60.0


def enqueue_storage_deletions(db, media_items):
    media_items=list(media_items)
    from .retention import revoke_media_training
    revoke_media_training(db,[item.id for item in media_items if isinstance(item,MediaAsset)])
    db.flush()
    for item in media_items:
        object_key = item.object_key if isinstance(item, MediaAsset) else str(item)
        existing = db.scalar(select(StorageDeletionJob).where(StorageDeletionJob.object_key == object_key))
        if not existing:
            from .retention import enqueue_keys
            enqueue_keys(db,[object_key])


def process_next_deletion(db=None, storage=None) -> bool:
    owned_session = db is None
    db = db or SessionLocal()
    storage = storage or get_storage()
    try:
        job = db.scalar(
            select(StorageDeletionJob)
            .where(StorageDeletionJob.status == "pending", StorageDeletionJob.next_attempt_at <= utcnow())
            .order_by(StorageDeletionJob.created_at.asc())
            .with_for_update(skip_locked=supports_skip_locked(db))
            .limit(1)
        )
        if not job:
            return False
        try:
            storage.delete_key(job.object_key)
            job.status = "completed"
            job.completed_at = utcnow()
            job.last_error = None
        except Exception as exc:
            job.attempt_count += 1
            job.last_error = str(exc)[:500]
            if job.attempt_count >= get_settings().cleanup_max_attempts:
                job.status = "dead_letter"
            else:
                job.next_attempt_at = utcnow() + timedelta(seconds=min(300, 2 ** job.attempt_count))
        db.commit()
        return True
    finally:
        if owned_session:
            db.close()


def run_forever():
    logging.basicConfig(level=logging.INFO)
    from .retention import expire_due_media
    from .worker import record_heartbeat

    last_retention_check = 0.0
    while True:
        try:
            now_mono = time.monotonic()
            with SessionLocal() as retention_db:
                record_heartbeat(retention_db, worker_id=CLEANUP_WORKER_ID, role="cleanup")
                if now_mono - last_retention_check >= RETENTION_INTERVAL_SECONDS:
                    expire_due_media(retention_db, utcnow())
                    retention_db.commit()
                    last_retention_check = now_mono
            if not process_next_deletion():
                time.sleep(get_settings().worker_poll_seconds)
        except KeyboardInterrupt:
            raise
        except Exception:
            logger.exception("cleanup worker loop failed; retrying after poll interval")
            time.sleep(get_settings().worker_poll_seconds)


if __name__ == "__main__":
    run_forever()
