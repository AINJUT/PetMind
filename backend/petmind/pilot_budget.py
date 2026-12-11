"""Conservative cost holds. Unknown provider cost never becomes a refund."""
from decimal import Decimal,ROUND_CEILING
from fastapi import HTTPException
from sqlalchemy import update,select
from datetime import timedelta
from .security import as_aware
from .models import utcnow
from .models import PilotCampaign,PilotBudgetReservation,PilotAttempt,Analysis,AnalysisStatus
from .pilot_access import CAMPAIGN

BudgetReservation=PilotBudgetReservation

def reserve_budget(db,analysis_id,ceiling_cny,pricing_version):
    if not pricing_version or ceiling_cny is None:raise HTTPException(503,'pilot_cost_unknown')
    value=Decimal(str(ceiling_cny))
    if not value.is_finite() or value<=0:raise HTTPException(503,'pilot_cost_unknown')
    value=value.quantize(Decimal('0.000001'),rounding=ROUND_CEILING)
    old=db.get(PilotBudgetReservation,analysis_id)
    if old:return old
    ok=db.execute(update(PilotCampaign).where(PilotCampaign.id==CAMPAIGN,PilotCampaign.budget_occupied+value<=PilotCampaign.budget_limit).values(budget_occupied=PilotCampaign.budget_occupied+value))
    if not ok.rowcount:raise HTTPException(503,'pilot_budget_insufficient')
    reservation=PilotBudgetReservation(analysis_id=analysis_id,ceiling_cny=value,pricing_version=pricing_version,state='held')
    db.add(reservation);db.flush();return reservation

def record_attempt(db,analysis_id,attempt_id,usage,status):
    old=db.get(PilotAttempt,attempt_id)
    if old is None:
        db.add(PilotAttempt(id=attempt_id,analysis_id=analysis_id,usage=usage,status=status));db.flush()
    elif old.status=='started':old.usage=usage;old.status=status

def reconcile_budget(db,reservation_id,actual_cny,evidence):
    amount=Decimal(str(actual_cny))
    if not amount.is_finite() or amount<0 or not evidence.strip():raise ValueError('verified cost evidence required')
    # Lock the shared campaign before reading reservation state.
    db.execute(update(PilotCampaign).where(PilotCampaign.id==CAMPAIGN).values(budget_occupied=PilotCampaign.budget_occupied))
    old=db.get(PilotBudgetReservation,reservation_id,populate_existing=True)
    if old is None:raise HTTPException(404,'budget_reservation_not_found')
    if old.state=='reconciled':
        if old.actual_cny!=amount:raise HTTPException(409,'cost_already_reconciled')
        return
    job=db.get(Analysis,reservation_id)
    if job is None:
        attempts=list(db.scalars(select(PilotAttempt).where(PilotAttempt.analysis_id==reservation_id)))
        if any(as_aware(a.created_at)+timedelta(seconds=120)>utcnow() for a in attempts):
            raise HTTPException(409,'cost_not_ready_for_reconciliation')
    if job is not None and job.status in (AnalysisStatus.queued,AnalysisStatus.processing,AnalysisStatus.dispatching,AnalysisStatus.awaiting_provider):
        raise HTTPException(409,'cost_not_ready_for_reconciliation')
    delta=amount-old.ceiling_cny
    db.execute(update(PilotCampaign).where(PilotCampaign.id==CAMPAIGN).values(budget_occupied=PilotCampaign.budget_occupied+delta))
    if amount>old.ceiling_cny:
        db.execute(update(PilotCampaign).where(PilotCampaign.id==CAMPAIGN).values(paused=True,pause_reason='verified_cost_exceeded_reserved_ceiling'))
    old.actual_cny=amount;old.evidence=evidence;old.state='reconciled'
