import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image


def client(tmp_path):
    from server.app import create_app
    return TestClient(create_app(checkpoint=tmp_path / 'absent.pt'))


def observation(**updates):
    data = dict(cat_id='cat-1', rater_id='rater-1', scores=dict(ear=0, eye=1, muzzle=2, whisker=0, head=1), reasons={})
    data.update(updates)
    return data


def test_manual_score_and_missing_not_counted_as_zero(tmp_path):
    c = client(tmp_path)
    result = c.post('/api/pain/assess', json=observation()).json()
    assert (result['source'], result['total'], result['max_score'], result['ratio']) == ('manual', 4, 10, .4)
    scores = dict(ear=0, eye=1, muzzle=2, whisker=None, head=1)
    result = c.post('/api/pain/assess', json=observation(scores=scores, reasons={'whisker': '遮挡'})).json()
    assert result['scores']['whisker'] is None
    assert (result['scorable_count'], result['max_score'], result['ratio']) == (4, 8, .5)


def test_two_missing_prevents_summary(tmp_path):
    response = client(tmp_path).post('/api/pain/assess', json=observation(
        scores=dict(ear=0, eye=1, muzzle=None, whisker=None, head=1), reasons={'muzzle':'模糊','whisker':'遮挡'}))
    assert response.status_code == 200
    result = response.json()
    assert result['status'] == 'unable' and result['ratio'] is None and result['total'] is None


@pytest.mark.parametrize('invalid', [3, -1, True, '1', 1.5])
def test_rejects_invalid_scores(tmp_path, invalid):
    scores = dict(ear=invalid, eye=1, muzzle=2, whisker=0, head=1)
    assert client(tmp_path).post('/api/pain/assess', json=observation(scores=scores)).status_code == 422


def test_missing_reason_and_identity_rejected(tmp_path):
    c = client(tmp_path)
    assert c.post('/api/pain/assess', json=observation(cat_id='  ')).status_code == 422
    assert c.post('/api/pain/assess', json=observation(scores=dict(ear=None, eye=1, muzzle=2, whisker=0, head=1))).status_code == 422


def test_health_reports_missing_model_and_no_pain_scores(tmp_path):
    result = client(tmp_path).get('/api/health').json()
    assert result['landmark_model']['ready'] is False
    assert result['pain_model'] == {'ready': False, 'status':'awaiting_labels'}


def test_landmarks_validates_image_and_bbox_before_missing_model(tmp_path):
    c = client(tmp_path)
    b = io.BytesIO(); Image.new('RGB', (100, 100)).save(b, format='PNG')
    files = {'image': ('cat.png', b.getvalue(), 'image/png')}
    assert c.post('/api/landmarks', files=files, data={'bbox':'[20,20,10,10]'}).status_code == 422
    assert c.post('/api/landmarks', files=files, data={'bbox':'[0,0,200,100]'}).status_code == 422
    assert c.post('/api/landmarks', files=files, data={'bbox':'[true,0,90,90]'}).status_code == 422
    assert c.post('/api/landmarks', files=files, data={'bbox':'[0,0,90,90]'}).status_code == 503
    assert c.post('/api/landmarks', files={'image':('bad.jpg',b'bad','image/jpeg')}, data={'bbox':'[0,0,90,90]'}).status_code == 422


def test_external_origin_rejected_and_project_files_not_exposed(tmp_path):
    c = client(tmp_path)
    assert c.post('/api/pain/assess',json=observation(),headers={'Origin':'https://evil.example'}).status_code == 403
    assert c.get('/.git').status_code == 404
    assert c.get('/requirements.txt').status_code == 404


def test_real_checkpoint_inference_when_available():
    p = Path('artifacts/catflw/run/best.pt')
    m = Path('artifacts/catflw/manifest.json')
    if not (p.exists() and m.exists()):
        pytest.skip('Real checkpoint integration runs after training')
    from server.app import create_app
    manifest = json.loads(m.read_text())
    samples = manifest.get('samples', manifest.get('records', []))
    sample = next(s for s in samples if s['split'] == 'test')
    image_path = Path(sample.get('image_path', sample.get('image', '')))
    if not image_path.is_absolute():
        image_path = Path(manifest['data_root']) / image_path
    response = TestClient(create_app(checkpoint=p)).post('/api/landmarks',files={'image':(image_path.name,image_path.read_bytes(),'image/png')},data={'bbox':json.dumps(sample['bbox'])})
    assert response.status_code == 200, response.text
    payload = response.json()
    assert len(payload['landmarks']) == 48
    assert payload['pain']['scores'] is None
    assert payload['pain']['status'] == 'awaiting_labels'


def test_auto_detection_missing_and_multiple_require_manual_box(tmp_path, monkeypatch):
    from ml.detection import CatFaceDetector
    b=io.BytesIO(); Image.new('RGB',(100,100),'white').save(b,format='PNG')
    files={'image':('blank.png',b.getvalue(),'image/png')}
    c=client(tmp_path)
    assert '未检测到' in c.post('/api/landmarks',files=files).json()['detail']
    monkeypatch.setattr(CatFaceDetector,'detect',lambda self,image:[[0,0,40,40],[40,40,90,90]])
    response=c.post('/api/landmarks',files=files)
    assert response.status_code==200
    data=response.json()
    assert data['status']=='selection_required'
    assert data['candidates']==[[0,0,40,40],[40,40,90,90]]
    assert 'landmarks' not in data


def test_auto_detection_uses_original_pixel_box(monkeypatch):
    if not Path('artifacts/catflw/multiscale/best.pt').is_file():
        pytest.skip('Real landmark checkpoint integration requires local training artifacts')
    from ml.detection import CatFaceDetector
    from server.app import create_app
    monkeypatch.setattr(CatFaceDetector,'detect',lambda self,image:[[10,10,90,90]])
    b=io.BytesIO();Image.new('RGB',(100,100),'white').save(b,format='PNG')
    result=TestClient(create_app()).post('/api/landmarks',files={'image':('x.png',b.getvalue(),'image/png')})
    assert result.status_code==200
    assert result.json()['bbox']==[10,10,90,90]
    assert result.json()['bbox_source']=='automatic'
    assert len(result.json()['landmarks'])==48


def test_root_serves_the_unified_app_and_research_tools_live_under_research(tmp_path):
    c=client(tmp_path)
    for route in ('/', '/index.html'):
        page=c.get(route)
        assert page.status_code==200
        assert 'src="app.js"' in page.text
        assert 'src="ui-kit.js"' in page.text
        assert 'observation.js' not in page.text
    for asset in ('/app.js', '/ui-kit.js', '/api-client.js', '/face-box.js', '/style.css', '/design-tokens.css'):
        assert c.get(asset).status_code == 200, asset
    observation=c.get('/research/observation')
    assert observation.status_code==200 and 'observation.js' in observation.text
    assert c.get('/research/observation.js').status_code == 200
    assert 'src="research-demo.js"' in c.get('/research/demo').text
    assert c.get('/research/research-demo.js').status_code == 200
    assert c.get('/research/style.css').status_code == 200
    assert c.get('/research/preview').status_code == 200
    for old, target in (('/observe', '/research/observation'), ('/demo', '/research/demo')):
        moved=c.get(old, follow_redirects=False)
        assert moved.status_code == 307 and moved.headers['location'] == target
    assert 'href="/demo"' in c.get('/observe').text


def test_missing_detector_returns_actionable_error(monkeypatch):
    from ml.detection import CatFaceDetector
    def missing(self,image):
        raise FileNotFoundError('test missing weights')
    monkeypatch.setattr(CatFaceDetector,'detect',missing)
    b=io.BytesIO();Image.new('RGB',(100,100)).save(b,format='PNG')
    response=TestClient(__import__('server.app',fromlist=['create_app']).create_app()).post('/api/landmarks',files={'image':('cat.png',b.getvalue(),'image/png')})
    assert response.status_code==503
    assert '模型不可用' in response.json()['detail']
    assert 'landmarks' not in response.json()
