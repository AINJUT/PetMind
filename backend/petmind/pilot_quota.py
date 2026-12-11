"""Transaction-scoped cumulative reservations, distinct from rate limits."""
from fastapi import HTTPException
from sqlalchemy import update
from .models import PilotCampaign,PilotInvite,PilotQuotaReservation
from .pilot_access import assert_pilot_access,CAMPAIGN

QuotaReservation=PilotQuotaReservation

def reserve_quota(db,user,analysis_id,now):
    old=db.get(PilotQuotaReservation,analysis_id)
    if old:
        invite=db.get(PilotInvite,old.invite_id)
        if invite.user_id!=user.id:raise HTTPException(404,'reservation_not_found')
        return old
    # The campaign UPDATE is the serialization point on SQLite and PostgreSQL.
    ok=db.execute(update(PilotCampaign).where(PilotCampaign.id==CAMPAIGN,PilotCampaign.quota_used<PilotCampaign.quota_limit).values(quota_used=PilotCampaign.quota_used+1))
    if not ok.rowcount:raise HTTPException(409,'pilot_total_quota_exhausted')
    invite=assert_pilot_access(db,user,now)
    ok=db.execute(update(PilotInvite).where(PilotInvite.id==invite.id,PilotInvite.quota_used<PilotInvite.quota_limit).values(quota_used=PilotInvite.quota_used+1))
    if not ok.rowcount:raise HTTPException(409,'pilot_user_quota_exhausted')
    value=PilotQuotaReservation(analysis_id=analysis_id,invite_id=invite.id,state='held');db.add(value);db.flush();return value

def settle_quota(db,analysis_id,outcome):
    if outcome not in ('valid_result','valid_unscorable','technical_failure'):raise ValueError('invalid quota outcome')
    db.execute(update(PilotCampaign).where(PilotCampaign.id==CAMPAIGN).values(quota_used=PilotCampaign.quota_used))
    old=db.get(PilotQuotaReservation,analysis_id)
    if old is None:return
    state='released' if outcome=='technical_failure' else 'consumed'
    ok=db.execute(update(PilotQuotaReservation).where(PilotQuotaReservation.analysis_id==analysis_id,PilotQuotaReservation.state=='held').values(state=state,outcome=outcome))
    if ok.rowcount and state=='released':
        db.execute(update(PilotCampaign).where(PilotCampaign.id==CAMPAIGN).values(quota_used=PilotCampaign.quota_used-1))
        db.execute(update(PilotInvite).where(PilotInvite.id==old.invite_id).values(quota_used=PilotInvite.quota_used-1))
