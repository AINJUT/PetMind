from datetime import timedelta
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from petmind.database import Base
from petmind.models import PilotCampaign,PilotInvite,PilotQuotaReservation,utcnow


def test_metrics_use_auditable_reservations_not_cache_or_deleted_results(tmp_path):
    from petmind.pilot_metrics import pilot_report
    db=Session(create_engine('sqlite:///'+str(tmp_path/'metrics.db')));Base.metadata.create_all(db.bind)
    db.add(PilotCampaign(id='private-pilot'))
    db.add(PilotInvite(id='i',email='x@example.com',token_hash='hash',quota_used=2,understands_result=True))
    db.flush()
    db.add_all([PilotQuotaReservation(analysis_id='deleted-original',invite_id='i',state='consumed',outcome='valid_result'),PilotQuotaReservation(analysis_id='failed',invite_id='i',state='released',outcome='technical_failure'),PilotQuotaReservation(analysis_id='held',invite_id='i',state='held')]);db.commit()
    report=pilot_report(db)
    assert report['terminal_tasks']==2 and report['technical_failures']==1
    assert report['technical_failure_rate']==0.5 and report['completed_users']==1
    assert report['understanding_users']==1
    db.close()
