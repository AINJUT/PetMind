"""Offline pain classification. No external dispatch or retry on a valid abstention."""
from functools import lru_cache
from io import BytesIO
import logging
from math import tanh
from pathlib import Path
import sys
from time import monotonic
from uuid import uuid4

from PIL import Image, ImageOps
from .ai.multimodal import MultimodalResult
from .config import get_settings
from .observation import AutomaticLocalization, ObservationReport, ObservationUnits

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT / "models/pain-v4-1"
DETECTOR = ROOT / "artifacts/catflw/ssd-detector/selected-gated.pt"
CHECKPOINTS = [ROOT / "artifacts/pain-coco-v2" / name for name in
               ("convnext_small_single.pt", "efficientnet_v2_s_single.pt")]
MODEL = "petmind-v4.1-recall80"
V2 = "petmind-pain-coco-v2"
THRESHOLD = 0.70
logger = logging.getLogger(__name__)


def v2_ready():
    return all(p.is_file() for p in [DETECTOR, *CHECKPOINTS])


def v41_ready():
    return all((BUNDLE / name).is_file() for name in (
        "manifest.json", "experts.pt", "geometry.npz", "smooth.npz", "policy.json",
        "base/manifest.json", "base/config.json", "base/vision.pt", "base/detector.pt",
        "base/pain.pt", "base/landmarks.pt", "base/geometry.npz"))


def selected_model():
    preference = get_settings().local_pain_model
    if preference == "v2" or (preference == "auto" and not v41_ready() and v2_ready()):
        return V2
    return MODEL


def ready():
    return v2_ready() if selected_model() == V2 else v41_ready()


def prepare_runtime():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    import torch
    torch.set_num_threads(min(3, torch.get_num_threads()))


@lru_cache(maxsize=1)
def detector():
    prepare_runtime()
    from ml.ssd_detector import SSDCatFaceDetector
    return SSDCatFaceDetector(DETECTOR)


@lru_cache(maxsize=1)
def classifier():
    prepare_runtime()
    from research.v41_predict import V41
    return V41(BUNDLE)


def predict_v2(image, raw):
    boxes = detector().detect(image)
    if len(boxes) != 1:
        return boxes, None, None
    import torch
    from research.pain_coco_ensemble import predict_single_face
    result = predict_single_face(BytesIO(raw), boxes[0], CHECKPOINTS, weights=[.9, .1],
                                 threshold=THRESHOLD, device=torch.device("cpu"))
    return boxes, dict(label=result["predicted_label"], score=result["pain_probability"],
                       threshold=THRESHOLD), None


def predict_v41(image):
    result = classifier().predict(image, mode="recall80", include_points=True)
    if result["status"] in ("no_face", "multiple_faces"):
        return result["boxes"], None, None
    box = result["box"]
    x, y, r, b = box
    points = [((u-x)/(r-x), (v-y)/(b-y)) for u, v in result["landmarks"]]
    location = AutomaticLocalization(
        status="landmarks_ready", image_width=image.width, image_height=image.height,
        boxes=[box], box=box, points=points, detection_source="local_ssd",
        landmark_source="local_catflw_48", note="已自动定位猫脸及 48 个关键点，位置仅为模型估计。")
    # Map signed margin into the existing [0,1] API contract. Not a probability.
    margin = result["score"] - result["threshold"]
    prediction = dict(label="pain" if result["alert"] else "no_pain",
                      score=.5 + .5*tanh(margin), threshold=.5)
    return [box], prediction, location


def analyze(raw):
    start = monotonic()
    with Image.open(BytesIO(raw)) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    model = selected_model()
    if model == MODEL:
        try:
            boxes, prediction, location = predict_v41(image)
        except (OSError, RuntimeError, ValueError, ImportError, KeyError, EOFError):
            if get_settings().local_pain_model != "auto" or not v2_ready():
                raise
            logger.exception("V4.1 unavailable, falling back to local V2")
            model = V2
    if model == V2:
        boxes, prediction, location = predict_v2(image, raw)
    normalized = [[x/image.width*1000, y/image.height*1000,
                   r/image.width*1000, b/image.height*1000] for x,y,r,b in boxes[:5]]
    summary = "未检测到猫脸，请重新拍摄。" if not boxes else "检测到多张猫脸，请只拍一只猫。"
    if prediction:
        summary = "检测到疑似疼痛信号。" if prediction["label"] == "pain" else "照片中未见明显疼痛表现，仍不能排除疼痛。"
    reason = "本地二分类模型不提供 FGS 分项评分"
    report = ObservationReport(
        image_usable=prediction is not None, face_detection={"boxes": normalized}, localization=location,
        local_prediction=prediction, summary=summary,
        units={k: dict(score=None, evidence=reason, unscorable_reason=reason)
               for k in ObservationUnits.model_fields},
        next_steps=["如有异常，请咨询兽医。"], limitations=["分数未经临床验证，不代表实际患病概率。"])
    return MultimodalResult(report=report, response_id="local-"+uuid4().hex, model=model,
                            inference_ms=int((monotonic()-start)*1000))
