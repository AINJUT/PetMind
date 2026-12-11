from io import BytesIO
import pytest
from PIL import Image
from pydantic import ValidationError


def content(faces):
    return {'awake_state':'awake','head_context_visible':True,'image_usable':len(faces)==1,'summary':'观察参考','face_detection':{'boxes':faces},
        'units':{key:{'score':0 if len(faces)==1 else None,'evidence':'可见表现',
                     'unscorable_reason':None if len(faces)==1 else '请拍摄单只猫'}
                 for key in ('ears','eyes','muzzle','whiskers','head')},
        'next_steps':['留意日常变化'],'limitations':['单张照片']}


def test_remote_requires_automatic_detection_and_valid_geometry():
    from petmind.observation import VisionObservationResponse
    good=content([[100,200,900,800]])
    assert VisionObservationResponse.model_validate(good).face_detection.boxes[0] == [100,200,900,800]
    for box in ([900,0,100,900],[-1,0,900,900],[0,0,1001,900],[0,0,0,900]):
        with pytest.raises(ValidationError): VisionObservationResponse.model_validate(content([box]))
    del good['face_detection']
    with pytest.raises(ValidationError): VisionObservationResponse.model_validate(good)
    bad=content([]);bad['image_usable']=True
    with pytest.raises(ValidationError): VisionObservationResponse.model_validate(bad)


def test_automatic_pixel_box_and_points(monkeypatch):
    from petmind.automatic_localization import localize_observation
    from petmind.observation import ObservationReport
    calls=[]
    class Model:
        def predict_points(self,image,box):
            calls.append((image.size,box));return ((.5,.5),)*48
    monkeypatch.setattr('petmind.automatic_localization.get_preview_model',lambda:Model())
    monkeypatch.setattr('petmind.automatic_localization.preview_capability',lambda:{'available':True})
    buf=BytesIO();Image.new('RGB',(200,100)).save(buf,format='PNG')
    report=ObservationReport.model_validate(content([[100,200,900,800]]))
    result=localize_observation(buf.getvalue(),report)
    assert result.status=='landmarks_ready' and result.box==(20,20,180,80)
    assert len(result.points)==48 and calls==[((200,100),(20,20,180,80))]


def test_multiple_or_absent_faces_do_not_run_landmarks(monkeypatch):
    from petmind.automatic_localization import localize_observation
    from petmind.observation import ObservationReport
    monkeypatch.setattr('petmind.automatic_localization.get_preview_model',lambda:pytest.fail('must not infer'))
    buf=BytesIO();Image.new('RGB',(200,100)).save(buf,format='PNG')
    for boxes,status in [([], 'no_face'),([[0,0,400,900],[600,0,1000,900]],'multiple_faces')]:
        report=ObservationReport.model_validate(content(boxes))
        result=localize_observation(buf.getvalue(),report)
        assert result.status==status and result.points==[] and report.reference_total is None


def test_missing_landmark_model_preserves_automatic_face_detection(monkeypatch):
    from petmind.automatic_localization import localize_observation
    from petmind.observation import ObservationReport
    monkeypatch.setattr('petmind.automatic_localization.preview_capability',lambda:{'available':False})
    buf=BytesIO();Image.new('RGB',(200,100)).save(buf,format='PNG')
    report=ObservationReport.model_validate(content([[100,200,900,800]]))
    result=localize_observation(buf.getvalue(),report)
    assert result.status=='face_located' and result.box==(20,20,180,80)
    assert result.points==[] and report.reference_total==0


def test_photo_content_is_private(client_with_uploaded_media):
    client,headers,cat,media=client_with_uploaded_media
    result=client.get('/api/v1/media/'+media['id']+'/image',headers=headers)
    assert result.status_code==200 and result.headers['cache-control']=='no-store'
    other=client.post('/api/v1/sessions/guest').json()
    assert client.get('/api/v1/media/'+media['id']+'/image',headers={'Authorization':'Bearer '+other['access_token']}).status_code==404


def test_rotated_photo_uses_oriented_dimensions(monkeypatch):
    from petmind.automatic_localization import localize_observation
    from petmind.observation import ObservationReport
    calls=[]
    class Model:
        def predict_points(self,image,box):calls.append((image.size,box));return ((.5,.5),)*48
    monkeypatch.setattr('petmind.automatic_localization.get_preview_model',lambda:Model())
    monkeypatch.setattr('petmind.automatic_localization.preview_capability',lambda:{'available':True})
    buf=BytesIO();exif=Image.Exif();exif[274]=6
    Image.new('RGB',(200,100)).save(buf,format='JPEG',exif=exif)
    result=localize_observation(buf.getvalue(),ObservationReport.model_validate(content([[100,200,900,800]])))
    assert (result.image_width,result.image_height)==(100,200)
    assert calls==[((100,200),(10,40,90,160))]


def test_old_reports_read_without_fabricated_localization():
    from petmind.observation import ObservationReport
    old=content([[100,200,900,800]]);del old['face_detection']
    report=ObservationReport.model_validate(old)
    assert report.face_detection is None and report.localization is None


def test_remote_model_cannot_inject_local_landmarks():
    from petmind.observation import VisionObservationResponse
    payload=content([[100,200,900,800]]);payload['localization']={'status':'landmarks_ready'}
    with pytest.raises(ValidationError):VisionObservationResponse.model_validate(payload)
