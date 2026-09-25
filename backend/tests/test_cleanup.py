from petmind.cleanup import enqueue_storage_deletions, process_next_deletion
from petmind.database import SessionLocal
from petmind.models import MediaAsset, StorageDeletionJob


class RecordingStorage:
    def __init__(self, fail=False):
        self.fail = fail
        self.deleted = []

    def delete_key(self, key):
        if self.fail:
            raise RuntimeError("storage unavailable")
        self.deleted.append(key)


def test_account_delete_preserves_cleanup_job(client_with_uploaded_media):
    client, headers, _, media = client_with_uploaded_media
    response = client.delete("/api/v1/me", headers={**headers, "X-Confirm-Delete": "DELETE"})
    assert response.status_code == 204
    with SessionLocal() as db:
        job = db.query(StorageDeletionJob).filter_by(object_key=media["object_key"]).one()
        assert job.status == "pending"


def test_cleanup_retries_outage_then_completes(client_with_uploaded_media):
    _, _, _, media = client_with_uploaded_media
    with SessionLocal() as db:
        enqueue_storage_deletions(db, [db.get(MediaAsset, media["id"])])
        db.commit()
        assert process_next_deletion(db=db, storage=RecordingStorage(fail=True))
        job = db.query(StorageDeletionJob).one()
        assert job.status == "pending"
        assert job.attempt_count == 1
        job.next_attempt_at = __import__("petmind.models", fromlist=["utcnow"]).utcnow()
        db.commit()
        storage = RecordingStorage()
        assert process_next_deletion(db=db, storage=storage)
        assert storage.deleted == [media["object_key"]]
        assert db.query(StorageDeletionJob).one().status == "completed"


def test_direct_media_delete_enqueues_without_storage_call(client_with_uploaded_media, monkeypatch):
    client, headers, _, media = client_with_uploaded_media
    response = client.delete("/api/v1/media/{}".format(media["id"]), headers=headers)
    assert response.status_code == 204
    with SessionLocal() as db:
        assert db.query(StorageDeletionJob).filter_by(object_key=media["object_key"]).count() == 1
