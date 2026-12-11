"""Loopback-only image inference and manual observation API."""
import io
import json
import math
import os
from pathlib import Path
import threading
from urllib.parse import urlsplit
import warnings

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .pain import Assessment, assess

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 25_000_000


def create_app(checkpoint=None):
    app = FastAPI(title='PetMind 本地观察', docs_url='/api/docs', redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=['127.0.0.1', 'localhost', '[::1]', 'testserver'])
    model_path = Path(checkpoint or os.environ.get('PETMIND_CHECKPOINT', str(ROOT / 'artifacts/catflw/multiscale/best.pt')))
    model_lock = threading.Lock()
    loaded = {'predictor': None, 'stamp': None, 'error': None}

    def predictor():
        if not model_path.is_file():
            raise HTTPException(503, '关键点模型尚未训练，请先运行训练命令，再刷新状态。')
        stamp = (model_path.stat().st_mtime_ns, model_path.stat().st_size)
        if loaded['predictor'] is None or stamp != loaded['stamp']:
            try:
                import torch
                from ml.inference import LandmarkPredictor
                torch.set_num_threads(4)
                loaded['predictor'] = LandmarkPredictor(model_path, device='cpu')
                loaded['stamp'] = stamp
                loaded['error'] = None
            except Exception:
                loaded['predictor'] = None
                loaded['error'] = '权重加载失败，请检查训练产物与模型架构。'
                raise HTTPException(503, loaded['error'])
        return loaded['predictor']

    @app.middleware('http')
    async def protect_local_api(request: Request, call_next):
        if request.url.path.startswith('/api/') and request.method not in ('GET', 'HEAD', 'OPTIONS'):
            origin = request.headers.get('origin')
            if origin:
                parsed = urlsplit(origin)
                if parsed.scheme != 'http' or parsed.netloc != request.headers.get('host'):
                    return JSONResponse({'detail': '只允许当前本机页面调用观察接口。'}, status_code=403)
            length = request.headers.get('content-length')
            try:
                if length and int(length) > MAX_BYTES + 64 * 1024:
                    return JSONResponse({'detail':'请求过大，图片最大 8 MB。'}, status_code=413)
            except ValueError:
                return JSONResponse({'detail':'无效请求长度'}, status_code=400)
        return await call_next(request)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, exc):
        locations = ', '.join('.'.join(map(str, error['loc'][1:])) for error in exc.errors())
        return JSONResponse({'detail': f'输入不符合要求：{locations}。评分须为 0、1、2 或无法评分，并填写缺失原因。'}, status_code=422)

    @app.get('/api/health')
    def health():
        with model_lock:
            try:
                version = predictor().model_version
                model = {'ready': True, 'version': version, 'bbox_source': 'automatic_or_manual'}
            except HTTPException as exc:
                model = {'ready': False, 'version': None, 'message': exc.detail}
        try:
            from ml.detection import CatFaceDetector
            detector = CatFaceDetector()
            detection = {'ready': True, 'backend':detector.backend, 'version':detector.model_version}
        except (OSError, ValueError, RuntimeError, KeyError):
            detection = {'ready':False,'message':'猫脸检测权重不可用，请检查模型配置。'}
        return {'face_detector':detection, 'landmark_model': model, 'pain_model': {'ready': False, 'status': 'awaiting_labels'}}

    @app.post('/api/landmarks')
    async def landmarks(image: UploadFile = File(...), bbox: str | None = Form(None)):
        raw = await image.read(MAX_BYTES + 1)
        await image.close()
        if not raw or len(raw) > MAX_BYTES:
            raise HTTPException(413, '图片须大于 0 字节且不超过 8 MB。')
        try:
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(raw)) as original:
                    if original.format not in ('JPEG', 'PNG', 'WEBP'):
                        raise ValueError('unsupported format')
                    if original.width * original.height > MAX_PIXELS:
                        raise ValueError('too many pixels')
                    rgb = ImageOps.exif_transpose(original).convert('RGB')
                    rgb.load()
            box_source = 'manual'
            detection_info = None
            if bbox is None:
                from ml.detection import CatFaceDetector
                try:
                    detector = CatFaceDetector()
                    boxes = detector.detect(rgb)
                    detection_info = {'backend':detector.backend,'version':detector.model_version}
                except (OSError, ValueError, RuntimeError, KeyError):
                    raise HTTPException(503,'猫脸检测模型不可用，请检查模型配置，或直接拖框后定位。')
                if len(boxes) == 0:
                    raise HTTPException(422, '未检测到可用猫脸，请在原图上手工框选后重试。')
                if len(boxes) > 1:
                    return {'status':'selection_required', 'detector':detection_info, 'candidates':boxes, 'image_width':rgb.width, 'image_height':rgb.height, 'message':'请选择要观察的候选猫脸；候选框也可能误检。'}
                box = boxes[0]
                box_source = 'automatic'
            else:
                box = json.loads(bbox)
            if not isinstance(box, list) or len(box) != 4 or any(type(n) not in (int, float) or not math.isfinite(n) for n in box):
                raise ValueError('invalid box')
            from ml.data import crop_box
            crop_box(box, rgb.size)
        except (ValueError, TypeError, OSError, UnidentifiedImageError, Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise HTTPException(422, '图片或猫脸框无效。请选择 JPEG、PNG、WebP，并在原图内框选猫脸。')
        with model_lock:
            try:
                result = predictor().predict(rgb, box)
            except ValueError as exc:
                raise HTTPException(422, str(exc))
        result['warnings'] = [w for w in result['warnings'] if 'automatic face detection' not in w]
        return {**result, 'detector':detection_info, 'bbox_source':box_source, 'status':'ok', 'image_width':rgb.width, 'image_height':rgb.height,
                'pain': {'status':'awaiting_labels', 'scores':None, 'message':'现有数据没有疼痛标签，请填写人工观察。'}}

    @app.post('/api/vision/deepseek')
    async def deepseek_analysis(image: UploadFile = File(...)):
        from .deepseek import analyze
        raw = await image.read(MAX_BYTES + 1)
        await image.close()
        return await analyze(raw)

    @app.post('/api/pain/estimate')
    async def pain_estimate(image: UploadFile = File(...)):
        from .deepseek import analyze
        raw = await image.read(MAX_BYTES + 1)
        await image.close()
        return await analyze(raw, structured=True)

    @app.post('/api/pain/assess')
    def pain_assess(observation: Assessment):
        return assess(observation)

    # A fixed list avoids exposing checkpoints, labels, virtualenv, or repository files.
    # `/` is the single product app; research tools live under /research/ only.
    assets = {
        '/': 'index.html', '/index.html': 'index.html',
        '/app.js': 'app.js', '/ui-kit.js': 'ui-kit.js', '/api-client.js': 'api-client.js', '/face-box.js': 'face-box.js',
        '/style.css': 'style.css', '/design-tokens.css': 'design-tokens.css',
        '/research/observation': 'observation.html', '/research/observation.js': 'observation.js', '/research/observation.css': 'observation.css',
        '/research/demo': 'research-demo.html', '/research/research-demo.js': 'research-demo.js', '/research/style.css': 'research-legacy.css',
        '/research/preview': 'design-preview.html', '/research/ui-kit.js': 'ui-kit.js', '/research/assets/brand/logo-mark.svg': 'assets/brand/logo-mark.svg',
        '/research/review': 'artifacts/face-box-review.html',
    }
    # Old research URLs keep working, but only as redirects into /research/.
    moved = {'/observe': '/research/observation', '/observation.html': '/research/observation', '/demo': '/research/demo',
             '/review': '/research/review', '/design-preview.html': '/research/preview'}

    def asset_endpoint(filename):
        def serve():
            path = ROOT / filename
            if not path.is_file():
                raise HTTPException(404, '页面尚未生成')
            return FileResponse(path)
        return serve

    def redirect_endpoint(target):
        def move():
            return RedirectResponse(target, status_code=307)
        return move

    for route, filename in assets.items():
        app.add_api_route(route, asset_endpoint(filename), methods=['GET'], include_in_schema=False)
    for route, target in moved.items():
        app.add_api_route(route, redirect_endpoint(target), methods=['GET'], include_in_schema=False)
    return app


app = create_app()
