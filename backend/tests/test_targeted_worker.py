from datetime import timedelta
from sqlalchemy import select
from petmind.models import Analysis,AnalysisStatus,utcnow


def test_targeted_worker_never_falls_back_to_another_queued_photo(client_with_uploaded_media,monkeypatch):
    from petmind.database import SessionLocal
    from petmind.worker import process_next_job
    from test_multimodal import settings
    client,headers,cat,media=client_with_uploaded_media
    from petmind.models import Cat
    with SessionLocal() as db:
        owner=db.get(Cat,cat['id']).user_id
        older=Analysis(user_id=owner,cat_id=cat['id'],media_id=media['id'],client_request_id='other-queued',status=AnalysisStatus.queued,created_at=utcnow()-timedelta(minutes=1))
        target=Analysis(user_id=owner,cat_id=cat['id'],media_id=media['id'],client_request_id='chosen-target',status=AnalysisStatus.queued)
        db.add_all([older,target]);db.commit();target_id=target.id;older_id=older.id
    monkeypatch.setattr('petmind.worker.get_settings',settings)
    calls=[]
    monkeypatch.setattr('petmind.multimodal_worker.process_multimodal_job',lambda db,job,config:calls.append(job.id) or True)
    assert process_next_job(analysis_id=target_id) is True
    assert calls==[target_id]
    assert process_next_job(analysis_id='does-not-exist') is False
    assert calls==[target_id]
    with SessionLocal() as db:assert db.get(Analysis,older_id).status==AnalysisStatus.queued


def test_single_image_acceptance_covers_history_export_and_delete_without_other_dispatch(client_with_uploaded_media,monkeypatch):
    from scripts.verify_observation_once import verify_workflow
    from test_multimodal import settings,report
    from petmind.worker import process_next_job
    from petmind.ai.multimodal import MultimodalProvider,MultimodalResult
    from petmind.observation import ObservationReport
    from image_data import TEST_JPEG
    config=settings()
    for module in ('petmind.api','petmind.services','petmind.worker'):monkeypatch.setattr(module+'.get_settings',lambda:config)
    calls=[]
    def analyze(*_args):
        calls.append(True)
        return MultimodalResult(ObservationReport.model_validate(report()),'mock-one-test','test-vision',1)
    monkeypatch.setattr(MultimodalProvider,'analyze',analyze)
    client,*_=client_with_uploaded_media
    result=verify_workflow(client,TEST_JPEG,'image/jpeg',process_next_job)
    assert result['passed'] is True
    assert all(result['checks'].values())
    assert len(calls)==1
