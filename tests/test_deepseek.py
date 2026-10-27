import io
import pytest
from PIL import Image
from fastapi.testclient import TestClient
from server.app import create_app

def photo():
    b=io.BytesIO();Image.new('RGB',(50,50)).save(b,format='JPEG')
    return {'image':('cat.jpg',b.getvalue(),'image/jpeg')}

def test_missing_key_does_not_return_scores(monkeypatch, tmp_path):
    monkeypatch.setattr("server.deepseek.CONFIG_PATH", tmp_path / "missing.env")
    monkeypatch.delenv('DEEPSEEK_API_KEY',raising=False)
    r=TestClient(create_app()).post('/api/vision/deepseek',files=photo())
    assert r.status_code==503
    assert 'DEEPSEEK_API_KEY' in r.json()['detail']

def test_upstream_text_preserved_and_image_sent(monkeypatch):
    import httpx
    monkeypatch.setenv('DEEPSEEK_API_KEY','test-only')
    async def post(self,url,**kwargs):
        assert url=='https://api.deepseek.com/chat/completions'
        assert kwargs['json']['max_tokens'] >= 8192
        parts=kwargs['json']['messages'][0]['content']
        assert parts[1]['image_url']['url'].startswith('data:image/jpeg;base64,')
        return httpx.Response(200,json={'id':'test-id','model':'deepseek-flash','choices':[{'finish_reason':'stop','message':{'content':'测试返回：无法可靠评分。'}}]})
    monkeypatch.setattr(httpx.AsyncClient,'post',post)
    r=TestClient(create_app()).post('/api/vision/deepseek',files=photo())
    assert r.status_code==200
    assert r.json()['analysis']=='测试返回：无法可靠评分。'
    assert r.json()['source']=='deepseek_api'
    assert 'scores' not in r.json()
