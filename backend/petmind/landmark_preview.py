"""Authenticated landmark preview on an explicitly supplied face box."""
import hashlib
import hmac
import importlib.util
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from threading import Lock

from fastapi import HTTPException
from PIL import Image, ImageOps
from .ai.local_vision import DEFAULT_LANDMARK_WEIGHTS
from .config import get_settings
from .storage import get_storage, valid_image_bytes

_model_lock = Lock()


def resolve_landmark_checkpoint_path() -> str:
    configured = (get_settings().landmark_checkpoint_path or "").strip()
    if configured:
        return configured
    if DEFAULT_LANDMARK_WEIGHTS.is_file():
        return str(DEFAULT_LANDMARK_WEIGHTS)
    return ""


def preview_capability():
    path = resolve_landmark_checkpoint_path()
    available = bool(path and Path(path).is_file()
                     and importlib.util.find_spec('torch') and importlib.util.find_spec('torchvision'))
    return {'available': available, 'input': 'automatic_from_observation', 'legacy_manual_input': True, 'landmark_count': 48,
            'health_scoring': False, 'checkpoint': Path(path).name if available else None}


@lru_cache(maxsize=2)
def load_preview_model(path):
    from .ai.catflw_inference import CatFLWLandmarks
    return CatFLWLandmarks(path)


def get_preview_model():
    return load_preview_model(resolve_landmark_checkpoint_path())


def predict_preview(media, box):
    if not preview_capability()['available']:
        raise HTTPException(503, '关键点模型尚未配置，请使用视觉运行环境并配置本地权重')
    try:
        content = get_storage().read_bytes(media)
    except Exception as exc:
        raise HTTPException(409, '照片无法读取，请重新上传') from exc
    if (len(content) != media.byte_size or not hmac.compare_digest(hashlib.sha256(content).hexdigest(), media.sha256)
            or not valid_image_bytes(content, media.content_type)):
        raise HTTPException(409, '照片校验失败，请重新上传')
    with Image.open(BytesIO(content)) as source:
        # Browser image previews apply EXIF orientation; use the same coordinate frame.
        image = ImageOps.exif_transpose(source).convert('RGB')
    x1, y1, x2, y2 = box
    if not (0 <= x1 < x2 <= image.width and 0 <= y1 < y2 <= image.height):
        raise HTTPException(422, '猫脸框必须位于照片内并具有有效宽高')
    with _model_lock:
        try:
            model = get_preview_model()
        except (ImportError, OSError, ValueError, RuntimeError, KeyError) as exc:
            raise HTTPException(503, '关键点模型无法加载，请检查本地模型配置') from exc
        try:
            points = model.predict_points(image, box)
        except ValueError as exc:
            raise HTTPException(422, '猫脸框未能生成有效关键点，请调整框选区域') from exc
        except RuntimeError as exc:
            raise HTTPException(503, '关键点模型暂时不可用') from exc
    return {'status': 'landmarks_ready', 'image_width': image.width, 'image_height': image.height,
            'box': box, 'points': points, 'coordinate_space': 'face_box_normalized',
            'capability_note': '关键点定位预览，不包含疼痛评分或健康结论'}
