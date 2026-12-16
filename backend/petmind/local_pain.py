"""On-device PetMind binary classifier. Never dispatch to a network provider."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import sys
from time import monotonic
from uuid import uuid4

from PIL import Image, ImageOps
from .ai.multimodal import MultimodalResult
from .observation import ObservationReport, ObservationUnits

ROOT = Path(__file__).resolve().parents[2]
DETECTOR = ROOT / "artifacts/catflw/ssd-detector/selected-gated.pt"
CHECKPOINTS = [ROOT / "artifacts/pain-coco-v2" / name for name in
               ("convnext_small_single.pt", "efficientnet_v2_s_single.pt")]
MODEL = "petmind-pain-coco-v2"
THRESHOLD = 0.70


def ready():
    return all(p.is_file() for p in [DETECTOR, *CHECKPOINTS])


@lru_cache(maxsize=1)
def detector():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    import torch
    from ml.ssd_detector import SSDCatFaceDetector
    torch.set_num_threads(min(4, torch.get_num_threads()))
    return SSDCatFaceDetector(DETECTOR)


def analyze(raw):
    start = monotonic()
    with Image.open(BytesIO(raw)) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    boxes = detector().detect(image)
    normalized = [[x/image.width*1000, y/image.height*1000,
                   r/image.width*1000, b/image.height*1000] for x,y,r,b in boxes[:5]]
    prediction = None
    summary = "未检测到猫脸，请重新拍摄。" if not boxes else "检测到多张猫脸，请只拍一只猫。"
    if len(boxes) == 1:
        import torch
        from research.pain_coco_ensemble import predict_single_face
        result = predict_single_face(BytesIO(raw), boxes[0], CHECKPOINTS, weights=[.9,.1],
                                     threshold=THRESHOLD, device=torch.device("cpu"))
        prediction = {"label": result["predicted_label"], "score": result["pain_probability"],
                      "threshold": THRESHOLD}
        summary = "检测到疑似疼痛信号。" if prediction["label"] == "pain" else "未达到疼痛提示阈值，仍不能排除疼痛。"
        summary += f' 模型分数 {prediction["score"]:.5f}，阈值 {THRESHOLD:.2f}。'
    reason = "本地二分类模型不提供 FGS 分项评分"
    report = ObservationReport(
        image_usable=prediction is not None, face_detection={"boxes": normalized},
        local_prediction=prediction, summary=summary,
        units={k: dict(score=None, evidence=reason, unscorable_reason=reason)
               for k in ObservationUnits.model_fields},
        next_steps=["如有异常，请咨询兽医。"], limitations=["分数未经临床验证，不代表实际患病概率。"])
    return MultimodalResult(report=report, response_id="local-"+uuid4().hex, model=MODEL,
                            inference_ms=int((monotonic()-start)*1000))
