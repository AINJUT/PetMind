import logging
import time
from datetime import timedelta

from sqlalchemy import select

from .config import get_settings
from .database import SessionLocal
from .models import MediaAsset, StorageDeletionJob, utcnow
from .storage import get_storage

logger = logging.getLogger("petmind.cleanup")


def enqueue_storage_deletions(db, media_items):
    for item in media_items:
        object_key = item.object_key if isinstance(item, MediaAsset) else str(item)
        existing = db.scalar(select(StorageDeletionJob).where(StorageDeletionJob.object_key == object_key))
        if not existing:
            db.add(StorageDeletionJob(object_key=object_key))


def process_next_deletion(db=None, storage=None) -> bool:
    owned_session = db is None
    db = db or SessionLocal()
    storage = storage or get_storage()
    try:
        job = db.scalar(
            select(StorageDeletionJob)
            .where(StorageDeletionJob.status == "pending", StorageDeletionJob.next_attempt_at <= utcnow())
            .order_by(StorageDeletionJob.created_at.asc())
            .with_for_update(skip_locked=True)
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
    while True:
        if not process_next_deletion():
            time.sleep(get_settings().worker_poll_seconds)


if __name__ == "__main__":
    run_forever()
