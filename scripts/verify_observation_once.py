"""Prepare, then explicitly run one hash-pinned image through an isolated local API."""
import argparse
import hashlib
from pathlib import Path


def require_response(response,status):
    if response.status_code!=status:raise RuntimeError(f'Local workflow failed: HTTP {response.status_code}')
    return response.json() if status!=204 else None


def verify_workflow(client,raw,content_type,process_one):
    token=require_response(client.post('/api/v1/sessions/guest'),201)
    headers={'Authorization':'Bearer '+token['access_token']}
    cat=require_response(client.post('/api/v1/cats',headers=headers,json={'name':'单次观察验收猫','sex':'unknown','birth_date':'2020-01-01'}),201)
    media=require_response(client.post('/api/v1/media/reservations',headers=headers,json={'cat_id':cat['id'],'content_type':content_type,'byte_size':len(raw),'sha256':hashlib.sha256(raw).hexdigest(),'consent_granted':True,'policy_version':'vision-external-v1','consent_source':'api','usage_scope':'analysis_only'}),201)
    require_response(client.put(media['upload']['url'],headers={'Content-Type':content_type},content=raw),200)
    body={'cat_id':cat['id'],'media_id':media['id'],'client_request_id':'single-authorized-test'}
    job=require_response(client.post('/api/v1/analyses',headers=headers,json=body),202)
    duplicate=require_response(client.post('/api/v1/analyses',headers=headers,json=body),202)
    assert duplicate['id']==job['id']
    assert process_one(analysis_id=job['id'])
    assert not process_one(analysis_id=job['id'])  # No second dispatch, including failed/unable results.
    observed=require_response(client.get('/api/v1/analyses/'+job['id'],headers=headers),200)
    if observed['status'] not in ('succeeded','unable'):
        return {'analysis':observed,'checks':{'idempotency':True,'single_selected_task':True},'passed':False}
    assert observed['simulated'] is False and observed['provider_trace_id']
    history=require_response(client.get('/api/v1/analyses',headers=headers),200)
    assert job['id'] in [item['id'] for item in history['items']]
    exported=require_response(client.get('/api/v1/analyses/'+job['id']+'/export',headers=headers),200)
    assert exported['source']=='model_unvalidated' and exported['image']['sha256']==hashlib.sha256(raw).hexdigest()
    require_response(client.put('/api/v1/analyses/'+job['id']+'/feedback',headers=headers,json={'agreement':'uncertain','understands_result':True}),200)
    # Only disposable records in this isolated test account are deleted.
    require_response(client.delete('/api/v1/analyses/'+job['id'],headers=headers),204)
    assert client.get('/api/v1/analyses/'+job['id'],headers=headers).status_code==404
    assert client.get('/api/v1/media/'+media['id']+'/image',headers=headers).status_code in (404,409,410)
    return {'analysis':observed,'export':exported,'checks':{'idempotency':True,'single_selected_task':True,'history':True,'export':True,'feedback':True,'delete_record':True,'image_inaccessible':True},'passed':True}


def main():
    import io,json,os,sys,tempfile
    from PIL import Image
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image',required=True,type=Path)
    parser.add_argument('--expected-sha256')
    parser.add_argument('--run',action='store_true',help='Explicitly send this one image to DeepSeek once; no automatic retry')
    args=parser.parse_args()
    raw=args.image.read_bytes();digest=hashlib.sha256(raw).hexdigest()
    with Image.open(io.BytesIO(raw)) as image:width,height=image.size;content_type=Image.MIME[image.format]
    if content_type not in ('image/png','image/jpeg','image/webp') or len(raw)>8*1024*1024 or width*height>25_000_000:parser.error('unsupported image')
    print(json.dumps({'image':str(args.image),'sha256':digest,'width':width,'height':height,'max_external_calls':1},ensure_ascii=False),flush=True)
    if not args.run:return 0
    if args.expected_sha256!=digest:parser.error('--run requires the exact approved --expected-sha256')
    backend=Path(__file__).resolve().parents[1]/'backend';os.chdir(backend);sys.path.insert(0,str(backend))
    from petmind.config import get_settings
    settings=get_settings()
    from urllib.parse import urlsplit
    destination=urlsplit(settings.multimodal_base_url)
    if not (settings.analysis_provider=='multimodal' and settings.multimodal_ready and destination.scheme=='https' and destination.hostname=='api.deepseek.com' and destination.port in (None,443)):
        parser.error('This approval scope requires configured official DeepSeek HTTPS')
    if settings.pilot_enabled:parser.error('Use a separately reviewed pilot account workflow when pilot access controls are enabled')
    directory=Path(tempfile.mkdtemp(prefix='petmind-one-image-'))
    os.environ.update(PETMIND_DATABASE_URL='sqlite:///'+str(directory/'test.db'),PETMIND_LOCAL_STORAGE_ROOT=str(directory/'media'),PETMIND_LOCAL_BROWSE_ONLY='false',PETMIND_RATE_LIMIT_BACKEND='memory')
    get_settings.cache_clear()
    from alembic import command
    from alembic.config import Config
    config=Config(str(backend/'alembic.ini'));config.set_main_option('sqlalchemy.url',os.environ['PETMIND_DATABASE_URL']);command.upgrade(config,'head')
    from fastapi.testclient import TestClient
    from petmind.main import app
    from petmind.worker import process_next_job
    from petmind.cleanup import process_next_deletion
    with TestClient(app) as client:result=verify_workflow(client,raw,content_type,process_next_job)
    while process_next_deletion():pass
    result['checks']['physical_media_removed']=not any((directory/'media').rglob('*.*'))
    output=directory/'result.json';output.write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print('Evidence:',output)
    print('Passed:',result['passed'])
    return 0 if result['passed'] else 1

if __name__=='__main__':raise SystemExit(main())
