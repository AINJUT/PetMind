from datetime import timedelta,date
import pytest
from sqlalchemy import create_engine,select
from sqlalchemy.orm import Session
from petmind.database import Base
from petmind.models import User,UserKind,Cat,MediaAsset,MediaStatus,UsageScope,utcnow,StorageDeletionJob

@pytest.fixture
def db(tmp_path):
    import petmind.retention
    engine=create_engine('sqlite:///'+str(tmp_path/'retention.db'));Base.metadata.create_all(engine)
    with Session(engine,expire_on_commit=False) as db:yield db


def media(db):
    u=User(kind=UserKind.registered,training_consent=True);db.add(u);db.flush()
    c=Cat(user_id=u.id,name='cat',sex='unknown',birth_date=date(2024,1,1));db.add(c);db.flush()
    m=MediaAsset(user_id=u.id,cat_id=c.id,object_key='original',content_type='image/png',byte_size=1,status=MediaStatus.uploaded,usage_scope=UsageScope.training_opt_in,uploaded_at=utcnow()-timedelta(days=31))
    db.add(m);db.flush();return u,m


def test_copies_do_not_extend_expiry_and_expire_with_source(db):
    from petmind.retention import schedule_retention,register_training_copy,expire_due_media
    from petmind.models import TrainingSample
    u,m=media(db);schedule_retention(db,m,m.uploaded_at);copy=register_training_copy(db,m,'training-copy')
    assert copy.expires_at==m.expires_at
    expire_due_media(db,utcnow());db.commit()
    assert m.status==MediaStatus.deleted
    keys=set(db.scalars(select(StorageDeletionJob.object_key)))
    assert {'original','training-copy'}<=keys
    assert all(x.state!='pending_review' for x in db.scalars(select(TrainingSample)))


def test_withdrawal_removes_training_copy_but_preserves_analysis_original(db):
    from petmind.retention import schedule_retention,register_training_copy,withdraw_training
    u,m=media(db);schedule_retention(db,m,m.uploaded_at);register_training_copy(db,m,'training-copy')
    withdraw_training(db,u,utcnow());db.commit()
    assert m.usage_scope==UsageScope.analysis_only and u.training_consent is False
    keys=set(db.scalars(select(StorageDeletionJob.object_key)))
    assert 'training-copy' in keys and 'original' not in keys


def test_reupload_same_photo_does_not_restart_30_day_clock(db):
    from petmind.retention import schedule_retention
    u,m=media(db);m.sha256='b'*64;schedule_retention(db,m,m.uploaded_at);db.commit()
    second=MediaAsset(user_id=u.id,cat_id=m.cat_id,object_key='new-original',content_type='image/png',byte_size=1,sha256=m.sha256,status=MediaStatus.uploaded,usage_scope=UsageScope.analysis_only,uploaded_at=utcnow())
    db.add(second);db.flush();schedule_retention(db,second,second.uploaded_at)
    from petmind.security import as_aware
    assert as_aware(second.expires_at)==as_aware(m.expires_at)


def test_expired_local_upload_link_cannot_resurrect_a_photo(client_with_uploaded_media):
    from petmind.database import SessionLocal
    from image_data import TEST_JPEG
    import hashlib
    client,headers,cat,_=client_with_uploaded_media
    reserved=client.post('/api/v1/media/reservations',headers=headers,json={'cat_id':cat['id'],'content_type':'image/jpeg','byte_size':len(TEST_JPEG),'sha256':hashlib.sha256(TEST_JPEG).hexdigest(),'consent_granted':True,'policy_version':'P0-2026-09','consent_source':'web'})
    assert reserved.status_code==201
    value=reserved.json()
    with SessionLocal() as session:
        stored=session.get(MediaAsset,value['id']);stored.created_at=utcnow()-timedelta(seconds=901);session.commit()
    response=client.put(value['upload']['url'],headers={'Content-Type':'image/jpeg'},content=TEST_JPEG)
    assert response.status_code==410
