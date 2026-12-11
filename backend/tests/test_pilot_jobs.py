from datetime import timedelta
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from petmind.database import Base
from petmind.models import Analysis,AnalysisStatus,MediaAsset,MediaStatus,User,UserKind,Cat,utcnow
from petmind.security import as_aware
from datetime import date


def test_cached_result_is_scoped_by_owner_cat_model_and_rule(tmp_path):
    from petmind.pilot_jobs import find_reusable_result
    db=Session(create_engine('sqlite:///'+str(tmp_path/'cache.db')));Base.metadata.create_all(db.bind)
    u=User(kind=UserKind.registered);db.add(u);db.flush();cat=Cat(user_id=u.id,name='cat',sex='unknown',birth_date=date(2024,1,1));db.add(cat);db.flush()
    m=MediaAsset(user_id=u.id,cat_id=cat.id,object_key='x',content_type='image/png',byte_size=1,sha256='a'*64,status=MediaStatus.uploaded);db.add(m);db.flush()
    job=Analysis(user_id=u.id,cat_id=cat.id,media_id=m.id,client_request_id='cache-task',status=AnalysisStatus.succeeded,simulated=False,request_model='model',marker_rule_version='facial-signs-v1',contract_version='owner-observation-v4',completed_at=utcnow(),observation={'summary':'cached'})
    db.add(job);db.commit()
    assert find_reusable_result(db,u,cat.id,m.sha256,'model','facial-signs-v1',utcnow()).id==job.id
    assert find_reusable_result(db,u,cat.id,m.sha256,'other','facial-signs-v1',utcnow()) is None
    assert find_reusable_result(db,u,'another-cat',m.sha256,'model','facial-signs-v1',utcnow()) is None
    assert find_reusable_result(db,u,cat.id,m.sha256,'model','facial-signs-v1',utcnow()+timedelta(minutes=11)) is None
    db.close()


def test_expired_queue_never_produces_late_result(tmp_path):
    from petmind.pilot_jobs import expire_overdue
    db=Session(create_engine('sqlite:///'+str(tmp_path/'deadline.db')));Base.metadata.create_all(db.bind)
    job=Analysis(user_id='u',cat_id='c',media_id='m',client_request_id='deadline-test',status=AnalysisStatus.queued,deadline_at=utcnow()-timedelta(seconds=1))
    db.add(job);db.commit();expire_overdue(db,utcnow());db.commit();db.refresh(job)
    assert job.status==AnalysisStatus.failed and job.failure_code=='evaluation_deadline_exceeded'
    db.close()


def test_active_budget_cannot_be_reconciled_and_deleting_refunds_once(tmp_path):
    from petmind.pilot_budget import reserve_budget,reconcile_budget
    from petmind.pilot_quota import reserve_quota
    from petmind.pilot_jobs import cancel_for_deletion
    from petmind.models import PilotCampaign,PilotQuotaReservation
    from test_pilot_controls import enroll
    from decimal import Decimal
    from fastapi import HTTPException
    db=Session(create_engine('sqlite:///'+str(tmp_path/'active-budget.db')));Base.metadata.create_all(db.bind)
    user=enroll(db)
    job=Analysis(user_id=user.id,cat_id='c',media_id='m',client_request_id='active-budget',status=AnalysisStatus.queued)
    db.add(job);db.flush();reserve_quota(db,user,job.id,utcnow());reserve_budget(db,job.id,Decimal('80'),'price-v1');db.commit()
    with pytest.raises(HTTPException) as failure:reconcile_budget(db,job.id,0,'premature evidence')
    assert failure.value.status_code==409
    db.rollback();assert db.get(PilotCampaign,'private-pilot').budget_occupied==80
    cancel_for_deletion(db,[job]);cancel_for_deletion(db,[job]);db.commit()
    assert db.get(PilotCampaign,'private-pilot').quota_used==0
    assert db.get(PilotQuotaReservation,job.id).outcome=='technical_failure'
    assert db.get(PilotCampaign,'private-pilot').budget_occupied==80
    db.close()
