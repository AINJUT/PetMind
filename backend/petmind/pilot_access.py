"""Invite-only access; raw invitation secrets are never persisted."""
import hashlib
import secrets
from fastapi import HTTPException
from sqlalchemy import select,update
from .models import PilotCampaign,PilotInvite,UserKind
from .security import as_aware

CAMPAIGN='private-pilot'

def campaign(db):
    value=db.get(PilotCampaign,CAMPAIGN)
    if value is None:raise HTTPException(503,'pilot_not_configured')
    return value

def assert_pilot_access(db,user,now):
    c=campaign(db)
    if c.paused or not c.owner_name or not c.starts_at or not c.ends_at:
        raise HTTPException(503,'pilot_paused')
    if not as_aware(c.starts_at)<=as_aware(now)<as_aware(c.ends_at):raise HTTPException(403,'pilot_window_closed')
    if user.kind!=UserKind.registered:raise HTTPException(403,'pilot_registered_account_required')
    invite=db.scalar(select(PilotInvite).where(PilotInvite.user_id==user.id,PilotInvite.claimed_at.is_not(None)))
    if invite is None:raise HTTPException(403,'pilot_invitation_required')
    return invite

def issue_invite(db,email):
    c=campaign(db)
    if db.scalar(select(PilotInvite.id).where(PilotInvite.email==email.strip().lower())):
        raise HTTPException(409,'pilot_email_already_invited')
    ok=db.execute(update(PilotCampaign).where(PilotCampaign.id==c.id,PilotCampaign.invite_count<10).values(invite_count=PilotCampaign.invite_count+1))
    if not ok.rowcount:raise HTTPException(409,'pilot_seats_exhausted')
    code=secrets.token_urlsafe(24)
    db.add(PilotInvite(email=email.strip().lower(),token_hash=hashlib.sha256(code.encode()).hexdigest()))
    db.flush()
    return code

def claim_invite(db,user,code,now):
    if user.kind!=UserKind.registered or not user.email:raise HTTPException(403,'pilot_registered_account_required')
    result=db.execute(update(PilotInvite).where(PilotInvite.token_hash==hashlib.sha256(code.encode()).hexdigest(),
        PilotInvite.email==user.email.strip().lower(),PilotInvite.claimed_at.is_(None)).values(user_id=user.id,claimed_at=now))
    if not result.rowcount:raise HTTPException(403,'invalid_or_used_invitation')
