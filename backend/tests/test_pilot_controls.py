from datetime import timedelta
from decimal import Decimal
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine,select
from sqlalchemy.orm import Session
from petmind.database import Base
from petmind.models import User,UserKind,utcnow

@pytest.fixture
def db(tmp_path):
    import petmind.pilot_access
    engine=create_engine('sqlite:///'+str(tmp_path/'pilot.db'))
    Base.metadata.create_all(engine)
    with Session(engine,expire_on_commit=False) as db:yield db


def enroll(db):
    from petmind.models import PilotCampaign
    from petmind.pilot_access import issue_invite,claim_invite
    now=utcnow();db.add(PilotCampaign(id='private-pilot',starts_at=now-timedelta(days=1),ends_at=now+timedelta(days=13),paused=False,owner_name='负责人'))
    user=User(kind=UserKind.registered,email='pilot@example.com');db.add(user);db.commit()
    code=issue_invite(db,user.email);db.commit();claim_invite(db,user,code,now);db.commit()
    return user


def test_invite_is_email_bound_single_use_and_seat_limited(db):
    from petmind.pilot_access import issue_invite,claim_invite
    user=enroll(db)
    other=User(kind=UserKind.registered,email='other@example.com');db.add(other);db.commit()
    code=issue_invite(db,'recipient@example.com')
    with pytest.raises(HTTPException):claim_invite(db,other,code,utcnow())
    db.rollback()
    for i in range(9):issue_invite(db,f'u{i}@example.com')
    with pytest.raises(HTTPException):issue_invite(db,'extra@example.com')


def test_quota_reserve_settle_is_atomic_and_idempotent(db):
    from petmind.pilot_quota import reserve_quota,settle_quota
    user=enroll(db)
    for i in range(20):reserve_quota(db,user,f'job-{i}',utcnow())
    db.commit()
    with pytest.raises(HTTPException):reserve_quota(db,user,'overflow',utcnow())
    db.rollback()
    settle_quota(db,'job-0','technical_failure');settle_quota(db,'job-0','technical_failure');db.commit()
    reserve_quota(db,user,'replacement',utcnow());db.commit()
    with pytest.raises(HTTPException):reserve_quota(db,user,'second-overflow',utcnow())
    db.rollback()
    settle_quota(db,'replacement','valid_unscorable');db.commit()
    reserve_quota(db,user,'replacement',utcnow())


def test_expired_access_does_not_remove_existing_account(db):
    from petmind.pilot_access import assert_pilot_access
    user=enroll(db)
    with pytest.raises(HTTPException):assert_pilot_access(db,user,utcnow()+timedelta(days=14))
    assert db.get(User,user.id) is not None


def test_budget_unknown_cost_stays_reserved_and_cannot_exceed_limit(db):
    from petmind.pilot_budget import reserve_budget,record_attempt,reconcile_budget
    from petmind.models import PilotCampaign
    enroll(db)
    reserve_budget(db,'one',Decimal('60'),'price-v1');db.commit()
    with pytest.raises(HTTPException):reserve_budget(db,'two',Decimal('41'),'price-v1')
    db.rollback();record_attempt(db,'one','attempt-1',None,'unknown');db.commit()
    assert db.get(PilotCampaign,'private-pilot').budget_occupied==Decimal('60')
    with pytest.raises(HTTPException):reconcile_budget(db,'one',Decimal('5'),'official usage')
    db.rollback()
    from petmind.models import PilotAttempt
    db.get(PilotAttempt,'attempt-1').created_at=utcnow()-timedelta(seconds=121);db.commit()
    reconcile_budget(db,'one',Decimal('5'),'official usage');reconcile_budget(db,'one',Decimal('5'),'official usage');db.commit()
    assert db.get(PilotCampaign,'private-pilot').budget_occupied==Decimal('5')
    with pytest.raises(HTTPException):reserve_budget(db,'bad',None,'')


def test_two_concurrent_requests_cannot_take_last_quota(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from petmind.pilot_quota import reserve_quota
    from petmind.models import PilotCampaign
    engine=create_engine('sqlite:///'+str(tmp_path/'concurrent.db'),connect_args={'check_same_thread':False})
    Base.metadata.create_all(engine)
    with Session(engine,expire_on_commit=False) as db:
        user=enroll(db);user_id=user.id;c=db.get(PilotCampaign,'private-pilot');c.quota_limit=1;db.commit()
    barrier=Barrier(2)
    def reserve(index):
        with Session(engine) as db:
            user=db.get(User,user_id);barrier.wait()
            try:reserve_quota(db,user,'parallel-'+str(index),utcnow());db.commit();return 'accepted'
            except HTTPException:db.rollback();return 'rejected'
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(reserve,[1,2]))
    assert sorted(results)==['accepted','rejected']
