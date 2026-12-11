import pytest
from pydantic import ValidationError
from server.pain_estimate import build_estimate

def observation(**overrides):
 data={'cat_presence':'single','awake_state':'awake','head_context_visible':True,'summary':'测试观察',
       'quality_issues':[],'limitations':['单张照片'],
       'action_units':{k:{'score':1,'evidence':'测试可见证据','reason':'','uncertainty':''} for k in ('ear','eye','muzzle','whisker','head')}}
 data.update(overrides);return data

def test_totals_derived_and_missing_never_zero():
 d=observation();d['action_units']['head'].update(score=None,reason='颈肩不可见');d['head_context_visible']=False
 r=build_estimate(d)
 assert r['scorable_count']==4 and r['total']==4 and r['max_score']==8 and r['ratio']==.5
 assert r['scores']['head'] is None
 assert r['clinical_validation'] is False
 assert r['source']=='model_unvalidated'

def test_unobservable_sleep_and_multiple_never_get_total():
 for updates in ({'awake_state':'asleep'},{'awake_state':'uncertain'},{'cat_presence':'multiple'},{'cat_presence':'none'}):
  r=build_estimate(observation(**updates));assert r['status']=='unable' and r['total'] is None and r['ratio'] is None
 d=observation()
 for key in ('head','whisker'):d['action_units'][key].update(score=None,reason='遮挡')
 assert build_estimate(d)['status']=='unable'

def test_invalid_provider_scores_and_missing_reasons_rejected():
 for value in (True,'2',3,-1):
  d=observation();d['action_units']['ear']['score']=value
  with pytest.raises(ValidationError):build_estimate(d)
 d=observation();d['action_units']['ear']['score']=None
 with pytest.raises(ValidationError):build_estimate(d)
 with pytest.raises(ValidationError):build_estimate(observation(head_context_visible=False))
 with pytest.raises(ValidationError):build_estimate({**observation(),'total':10})

def test_structured_api_uses_json_and_rejects_malformed_provider(monkeypatch):
 import json,io,httpx
 from fastapi.testclient import TestClient
 from PIL import Image
 from server.app import create_app
 monkeypatch.setenv('DEEPSEEK_API_KEY','test-only')
 payload=observation()
 async def post(self,url,**kwargs):
  assert kwargs['json']['response_format']=={'type':'json_object'}
  assert 'JSON' in kwargs['json']['messages'][0]['content'][0]['text']
  return httpx.Response(200,json={'id':'test','model':'deepseek-flash','choices':[{'finish_reason':'stop','message':{'content':json.dumps(payload)}}]})
 monkeypatch.setattr(httpx.AsyncClient,'post',post)
 b=io.BytesIO();Image.new('RGB',(50,50)).save(b,format='PNG')
 c=TestClient(create_app());files={'image':('cat.png',b.getvalue(),'image/png')}
 result=c.post('/api/pain/estimate',files=files)
 assert result.status_code==200
 assert result.json()['pain_estimate']['total']==5
 assert result.json()['schema_version']=='petmind.pain.v1'
 payload['action_units']['eye']['score']=True
 assert c.post('/api/pain/estimate',files=files).status_code==502

@pytest.mark.parametrize('field,value',[('reason','看不清'),('reason','遮挡')])
def test_scored_unit_cannot_also_claim_unscorable(field,value):
 d=observation();d['action_units']['eye'][field]=value
 with pytest.raises(ValidationError):build_estimate(d)

@pytest.mark.parametrize('scores,code',[([0,0,0,0,None],'no_visible_signs'),([0,1,0,0,None],'some_signs'),([2,0,0,0,None],'marked_signs'),([2,0,None,None,None],'information_insufficient')])
def test_research_marker_follows_visible_units_without_inventing_severity(scores,code):
 d=observation()
 for key,score in zip(('ear','eye','muzzle','whisker','head'),scores):d['action_units'][key].update(score=score,reason='不可见' if score is None else '')
 assert build_estimate(d)['marker_code']==code
