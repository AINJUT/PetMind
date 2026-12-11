from datetime import timedelta
from decimal import Decimal
import hashlib
import pytest
from test_multimodal import report


def test_private_trial_upload_cache_failure_and_audit(client_with_uploaded_media,monkeypatch):
    from petmind.config import Settings
    from petmind.models import PilotCampaign,User,PilotInvite,PilotBudgetReservation
    from petmind.database import SessionLocal
    from petmind.pilot_access import issue_invite
    from petmind.ai.multimodal import MultimodalResult,MultimodalProvider
    from petmind.ai.provider import ProviderDispatchError
    from petmind.observation import ObservationReport
    from petmind.worker import process_next_job
    from petmind.models import utcnow
    from image_data import TEST_JPEG
    from sqlalchemy import select
    client,headers,cat,old_media=client_with_uploaded_media
    config=Settings(_env_file=None,analysis_provider='multimodal',pilot_enabled=True,multimodal_api_key='test',multimodal_model='test-vision',pilot_request_ceiling_cny=Decimal('1'),pilot_pricing_version='test-price',pilot_pricing_valid_until=utcnow()+timedelta(days=1),rate_limit_backend='memory',internal_api_token='test-internal-token')
    for module in ('petmind.api','petmind.services','petmind.worker'):monkeypatch.setattr(module+'.get_settings',lambda:config)
    with SessionLocal() as db:
        db.add(PilotCampaign(id='private-pilot',starts_at=utcnow()-timedelta(hours=1),ends_at=utcnow()+timedelta(days=13),paused=False,owner_name='test-owner'));db.commit()
        code=issue_invite(db,'pilot@example.com');db.commit()
    upgraded=client.post('/api/v1/auth/upgrade',headers=headers,json={'email':'pilot@example.com','password':'test-password-123','invite_code':code})
    assert upgraded.status_code==201,upgraded.text
    headers={'Authorization':'Bearer '+upgraded.json()['access_token']}
    # Pilot access must never imply training consent; it is a separate,
    # explicit owner choice under PRD V1 privacy requirements.
    assert client.patch('/api/v1/me/consents',headers=headers,json={'training_consent':True}).status_code==200
    calls=[]
    def analyze(*args):
        calls.append(True)
        return MultimodalResult(ObservationReport.model_validate(report()),'test-trace','test-vision',10,{'prompt_tokens':10,'completion_tokens':20})
    monkeypatch.setattr(MultimodalProvider,'analyze',analyze)
    def submit(key,force=False):
        media=client.post('/api/v1/media/reservations',headers=headers,json={'cat_id':cat['id'],'content_type':'image/jpeg','byte_size':len(TEST_JPEG),'sha256':hashlib.sha256(TEST_JPEG).hexdigest(),'consent_granted':True,'policy_version':'vision-external-v1','consent_source':'web','usage_scope':'training_opt_in','training_policy_version':'pilot-training-v1'})
        assert media.status_code==201,media.text
        media=media.json();assert client.put(media['upload']['url'],headers={'Content-Type':'image/jpeg'},content=TEST_JPEG).status_code==200
        created=client.post('/api/v1/analyses',headers=headers,json={'cat_id':cat['id'],'media_id':media['id'],'client_request_id':key,'force_reanalysis':force})
        assert created.status_code==202,created.text
        return created.json()
    first=submit('pilot-first-task');assert process_next_job()
    observed=client.get('/api/v1/analyses/'+first['id'],headers=headers).json()
    assert observed['observation_summary']['marker_code']=='no_visible_signs'
    assert client.get('/api/v1/pilot',headers=headers).json()['remaining']==19
    second=submit('pilot-cached-task');assert second['cache_source_id']==first['id']
    assert len(calls)==1 and client.get('/api/v1/pilot',headers=headers).json()['remaining']==19
    def fail(*args):raise ProviderDispatchError('provider_timeout',True)
    monkeypatch.setattr(MultimodalProvider,'analyze',fail)
    third=submit('pilot-explicit-retry',True);assert process_next_job()
    failed=client.get('/api/v1/analyses/'+third['id'],headers=headers).json()
    assert failed['status']=='failed' and failed['attempt_count']==1
    assert client.get('/api/v1/pilot',headers=headers).json()['remaining']==19
    assert client.get('/internal/v1/pilot/report',headers=headers).status_code in (401,403)
    admin={'X-Internal-Token':'test-internal-token'}
    audit=client.get('/internal/v1/pilot/report',headers=admin).json()
    assert audit['terminal_tasks']==2 and audit['technical_failures']==1
    assert audit['unknown_cost_holds']==2
    assert client.put('/api/v1/analyses/'+first['id']+'/feedback',headers=headers,json={'agreement':'agree','understands_result':True}).status_code==200
    assert client.get('/internal/v1/pilot/report',headers=admin).json()['understanding_users']==1


def test_browse_only_does_not_accept_new_analysis(client_with_uploaded_media,monkeypatch):
    from petmind.config import Settings
    config=Settings(_env_file=None,local_browse_only=True,rate_limit_backend='memory')
    monkeypatch.setattr('petmind.services.get_settings',lambda:config)
    monkeypatch.setattr('petmind.api.get_settings',lambda:config)
    client,headers,cat,media=client_with_uploaded_media
    assert client.get('/api/v1/capabilities').json()['browse_only'] is True
    response=client.post('/api/v1/analyses',headers=headers,json={'cat_id':cat['id'],'media_id':media['id'],'client_request_id':'browse-only-test'})
    assert response.status_code==503 and response.json()['detail']=='local_browse_only'
