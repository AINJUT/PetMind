"""Owner-only pilot metrics use the durable non-content accounting ledger."""
from sqlalchemy import select,func
from .models import PilotQuotaReservation,PilotInvite,PilotCampaign,PilotBudgetReservation,StorageDeletionJob,TrainingSample

def pilot_report(db):
    terminal=list(db.scalars(select(PilotQuotaReservation).where(PilotQuotaReservation.outcome.is_not(None))))
    failures=sum(x.outcome=='technical_failure' for x in terminal)
    completed={x.invite_id for x in terminal if x.outcome in ('valid_result','valid_unscorable')}
    understood=db.scalar(select(func.count()).select_from(PilotInvite).where(PilotInvite.understands_result.is_(True))) or 0
    c=db.get(PilotCampaign,'private-pilot')
    return {'terminal_tasks':len(terminal),'technical_failures':failures,
        'technical_failure_rate':failures/len(terminal) if terminal else None,
        'reasonable_refusals':sum(x.outcome=='valid_unscorable' for x in terminal),
        'completed_users':len(completed),'understanding_users':understood,
        'quota_occupied':c.quota_used if c else 0,'budget_occupied_cny':str(c.budget_occupied) if c else None,
        'unknown_cost_holds':db.scalar(select(func.count()).select_from(PilotBudgetReservation).where(PilotBudgetReservation.state=='held')) or 0,
        'deletions_pending':db.scalar(select(func.count()).select_from(StorageDeletionJob).where(StorageDeletionJob.status=='pending')) or 0,
        'deletions_dead_letter':db.scalar(select(func.count()).select_from(StorageDeletionJob).where(StorageDeletionJob.status=='dead_letter')) or 0,
        'samples_pending_review':db.scalar(select(func.count()).select_from(TrainingSample).where(TrainingSample.state=='pending_review')) or 0,
        'clinically_validated':False}
