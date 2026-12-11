import json
import httpx
import pytest
from pydantic import ValidationError
from test_multimodal import report, settings


def test_partial_summary_uses_visible_denominator_and_rejects_under_four():
    from petmind.observation import ObservationReport
    partial = ObservationReport.model_validate(report())
    assert partial.reference_total == 0
    assert partial.reference_summary["max_score"] == 8
    assert partial.reference_summary["ratio"] == 0
    payload=report()
    payload["units"]["whiskers"]={"score":None,"evidence":"遮挡","unscorable_reason":"遮挡"}
    limited=ObservationReport.model_validate(payload)
    assert limited.reference_total is None
    assert limited.reference_summary["ratio"] is None
    assert limited.reference_summary["status"] == "unable"


def test_remote_context_is_required_and_head_needs_shoulders():
    from petmind.observation import VisionObservationResponse
    valid=report();valid.update(awake_state="awake",head_context_visible=False)
    VisionObservationResponse.model_validate(valid)
    payload=report(1)
    payload.update(awake_state="awake",head_context_visible=False)
    with pytest.raises(ValidationError): VisionObservationResponse.model_validate(payload)
    payload=report()
    payload.update(awake_state="asleep",head_context_visible=False)
    with pytest.raises(ValidationError): VisionObservationResponse.model_validate(payload)


def test_deepseek_chat_transport_preserves_contract():
    from petmind.ai.multimodal import MultimodalProvider
    from image_data import TEST_JPEG
    config=settings().model_copy(update={"multimodal_api_format":"chat_completions", "multimodal_base_url":"https://api.deepseek.com", "multimodal_model":"deepseek-flash"})
    payload=report();payload.update(awake_state="awake",head_context_visible=False)
    def handle(req):
        assert str(req.url)=="https://api.deepseek.com/chat/completions"
        body=json.loads(req.content)
        assert body["response_format"]=={"type":"json_object"}
        assert body["messages"][1]["content"][1]["type"]=="image_url"
        assert "JSON" in body["messages"][0]["content"]
        return httpx.Response(200,json={"id":"chat-1","model":"deepseek-flash","choices":[{"finish_reason":"stop","message":{"content":json.dumps(payload)}}]})
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result=MultimodalProvider(config,client).analyze(TEST_JPEG,"image/jpeg")
    assert result.response_id=="chat-1"
    assert result.report.reference_summary["max_score"]==8


@pytest.mark.parametrize("finish",["length","content_filter",None])
def test_chat_truncated_output_never_produces_scores(finish):
    from petmind.ai.multimodal import MultimodalProvider
    from petmind.ai.provider import ProviderDispatchError
    from image_data import TEST_JPEG
    config=settings().model_copy(update={"multimodal_api_format":"chat_completions"})
    body={"id":"bad","choices":[{"finish_reason":finish,"message":{"content":"{}"}}]}
    with httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(200,json=body))) as client:
        with pytest.raises(ProviderDispatchError,match="provider_incomplete"):
            MultimodalProvider(config,client).analyze(TEST_JPEG,"image/jpeg")


def test_model_export_is_owned_and_keeps_image_provenance(client_with_uploaded_media):
    from petmind.database import SessionLocal
    from petmind.models import Analysis, AnalysisStatus
    client,headers,cat,media=client_with_uploaded_media
    created=client.post('/api/v1/analyses',headers=headers,json={'cat_id':cat['id'],'media_id':media['id'],'client_request_id':'export-model'}).json()
    assert client.get('/api/v1/analyses/'+created['id']+'/export',headers=headers).status_code==409
    with SessionLocal() as db:
        job=db.get(Analysis,created['id']);job.status=AnalysisStatus.succeeded;job.simulated=False
        job.observation=report();job.model_version='test-model';job.provider_trace_id='trace-export'
        db.commit()
    result=client.get('/api/v1/analyses/'+created['id']+'/export',headers=headers)
    assert result.status_code==200
    body=result.json()
    assert body['source']=='model_unvalidated' and body['clinical_validation'] is False
    assert body['image']['sha256']==media['sha256']
    assert body['analysis']['provider_trace_id']=='trace-export'
    assert body.get('annotations') is None
    other=client.post('/api/v1/sessions/guest').json()
    assert client.get('/api/v1/analyses/'+created['id']+'/export',headers={'Authorization':'Bearer '+other['access_token']}).status_code==404


def test_checked_in_schema_matches_new_remote_contract_and_legacy_still_loads():
    from pathlib import Path
    from petmind.observation import VisionObservationResponse, ObservationReport
    schema=json.loads((Path(__file__).parents[1]/'petmind/ai/observation.schema.json').read_text())
    assert schema==VisionObservationResponse.model_json_schema()
    assert {'awake_state','head_context_visible','face_detection'} <= set(schema['required'])
    assert 'localization' not in schema['properties']
    legacy=report();legacy.pop('awake_state');legacy.pop('head_context_visible')
    assert ObservationReport.model_validate(legacy).reference_summary['max_score']==8
    with pytest.raises(ValidationError):VisionObservationResponse.model_validate(legacy)
