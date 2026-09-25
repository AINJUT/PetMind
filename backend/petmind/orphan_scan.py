from sqlalchemy import select

from .database import SessionLocal
from .models import MediaAsset, StorageDeletionJob
from .storage import get_storage


def scan_orphan_objects(db=None, storage=None):
    owned_session = db is None
    db = db or SessionLocal()
    storage = storage or get_storage()
    try:
        referenced = set(db.scalars(select(MediaAsset.object_key)))
        queued = set(db.scalars(select(StorageDeletionJob.object_key).where(StorageDeletionJob.status == "pending")))
        return sorted(set(storage.list_keys()) - referenced - queued)
    finally:
        if owned_session:
            db.close()


if __name__ == "__main__":
    for key in scan_orphan_objects():
        print(key)
