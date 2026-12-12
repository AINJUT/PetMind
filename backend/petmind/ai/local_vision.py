"""Zero-config local vision pipeline for PetMind cat pain health observation.

Pipeline stages:
1. Cat face detection + cat-vs-background verification (SSDLite320/MobileNetV3-Large
   + ImageNet MobileNetV3-Small cat verifier, `selected-gated.pt`).
2. 48-point cat facial landmark localization (`multiscale/best.pt`,
   `mobilenet_v3_small_multiscale7_linear48_v2`, or legacy `catflw-crop-v4`).
3. Pain recognition classifier (auto-upgrade ready):
   - Priority 1: `research/coco-v1/weights/pain-v3/manifest.json` (TorchScript, ONNX,
     timm state_dict, or coco_v2_multitask ensemble with calibration & abstention).
   - Priority 2: Committed TorchScript ResNet18 ensemble under `research/coco-v1/`
     with calibrated logistic fusion and low-margin/disagreement abstention.

Boundary: Health observation auxiliary reference only; never a veterinary diagnosis.
"""

from __future__ import annotations

from dataclasses import dataclass
import gc
import hashlib
import importlib.util
from io import BytesIO
import json
import logging
import math
import os
from pathlib import Path
import threading
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple
import uuid

import numpy as np
from PIL import Image, ImageFilter, ImageOps, ImageStat, UnidentifiedImageError


logger = logging.getLogger("petmind.local_vision")

REPO_ROOT = Path(__file__).resolve().parents[3]
COCO_RESEARCH_DIR = REPO_ROOT / "research" / "coco-v1"
DEFAULT_SSD_WEIGHTS = COCO_RESEARCH_DIR / "weights" / "ssd-detector" / "selected-gated.pt"
DEFAULT_LANDMARK_WEIGHTS = COCO_RESEARCH_DIR / "weights" / "multiscale" / "best.pt"
DEFAULT_PAIN_V3_MANIFEST = COCO_RESEARCH_DIR / "weights" / "pain-v3" / "manifest.json"

COMMITTED_V1_MODELS: Tuple[Tuple[str, float, str], ...] = (
    (
        "face_crop_loop80_group_power1_full_acc85_dedup_resnet18_finetuned_stages2_flip_light_multiscale_groupstats_soft2.pt",
        0.50,
        "acc85",
    ),
    (
        "face_crop_loop80_group_power1_full_dedup_resnet18_finetuned_stages2_flip_light_multiscale_groupstats_soft2.pt",
        0.35,
        "multiscale",
    ),
    (
        "face_crop_loop80_landmarks_group_power1_full_maxaccuracy_dedup_resnet18_finetuned_stages2_flip_light_multiscale_groupstats_soft2.pt",
        0.15,
        "landmarks_maxacc",
    ),
)

SSD_ARCHITECTURE = "ssdlite320_mobilenet_v3_large_catface_v1"
ML_LANDMARK_V1 = "mobilenet_v3_small_spatial3_linear48_v1"
ML_LANDMARK_V2 = "mobilenet_v3_small_multiscale7_linear48_v2"
CATFLW_V1 = "mobilenet_v3_small_48_point_head"
CATFLW_V2 = "mobilenet_v3_small_spatial_48_point_head_v2"

# CatFLW 48-point anatomical region indices (matching observation.js & coco_pain_training.py)
EYE_INDICES = (1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 36, 37, 38, 39, 40, 41)
EAR_INDICES = tuple(range(22, 32))
MUZZLE_INDICES = tuple(i for i in range(48) if i not in EYE_INDICES and i not in EAR_INDICES)

IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)
MAX_IMAGE_PIXELS = 24_000_000

_SINGLETON_LOCK = threading.Lock()
_SINGLETON: Optional["LocalVisionProvider"] = None


@dataclass(frozen=True)
class DetectedFace:
    bbox: Tuple[int, int, int, int]
    detector_score: float
    verifier_score: float


@dataclass(frozen=True)
class VisionQualityAssessment:
    cat_present: bool
    faces_detected: int
    face: Optional[DetectedFace]
    landmarks_px: Optional[List[List[float]]]
    points_norm: Optional[List[Tuple[float, float]]]
    face_angle_ok: bool
    blur_ok: bool
    brightness_ok: bool
    occlusion_ok: bool
    eyes_visible: bool
    ears_visible: bool
    muzzle_visible: bool
    failure_code: Optional[str]
    guidance: List[str]
    diagnostics: Dict[str, float | int]


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def resolve_vision_device(requested: str = "auto") -> str:
    req = (requested or os.environ.get("PETMIND_VISION_DEVICE", "auto") or "auto").strip().lower()
    if req in ("cpu", "cuda", "mps"):
        if req == "cuda" and _has_module("torch"):
            import torch
            return "cuda" if torch.cuda.is_available() else "cpu"
        if req == "mps" and _has_module("torch"):
            import torch
            return "mps" if torch.backends.mps.is_available() else "cpu"
        return req
    if _has_module("torch"):
        import torch
        if torch.cuda.is_available():
            return "cuda"
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            return "mps"
    return "cpu"


def _manifest_path(override: Optional[str | Path] = None) -> Path:
    if override:
        return Path(override)
    env_path = os.environ.get("PETMIND_LOCAL_PAIN_MANIFEST_PATH", "").strip()
    if env_path:
        return Path(env_path)
    return DEFAULT_PAIN_V3_MANIFEST


def _committed_v1_paths() -> List[Tuple[Path, float, str]]:
    found: List[Tuple[Path, float, str]] = []
    for filename, weight, tag in COMMITTED_V1_MODELS:
        path = COCO_RESEARCH_DIR / filename
        if path.is_file():
            found.append((path, weight, tag))
    return found


def local_vision_capability(
    *,
    manifest_path: Optional[str | Path] = None,
    ssd_path: Optional[str | Path] = None,
    landmark_path: Optional[str | Path] = None,
) -> Dict[str, Any]:
    """Fast, side-effect-free readiness probe (does not load heavy weights)."""
    has_torch = _has_module("torch") and _has_module("torchvision")
    has_onnx = _has_module("onnxruntime")

    ssd_file = Path(ssd_path) if ssd_path else DEFAULT_SSD_WEIGHTS
    lm_file = Path(landmark_path) if landmark_path else DEFAULT_LANDMARK_WEIGHTS
    v3_file = _manifest_path(manifest_path)

    detector_available = bool(has_torch and ssd_file.is_file())
    landmark_available = bool(has_torch and lm_file.is_file())

    tier = "reserved"
    model_version: Optional[str] = None
    dataset_version: Optional[str] = None
    pain_available = False
    metrics_summary: Optional[Dict[str, Any]] = None

    if v3_file.is_file():
        try:
            manifest = json.loads(v3_file.read_text(encoding="utf-8"))
            entries = _parse_manifest_entries(manifest, v3_file.parent)
            needs_torch = any(e["format"] != "onnx" for e in entries)
            needs_onnx = any(e["format"] == "onnx" for e in entries)
            if entries and (not needs_torch or has_torch) and (not needs_onnx or has_onnx):
                pain_available = True
                tier = "v3"
                model_version = str(manifest.get("model_version") or "petmind-pain-v3")
                dataset_version = str(manifest.get("dataset_version") or "cat-pain-coco-catflw-v3")
                if isinstance(manifest.get("metrics"), dict):
                    metrics_summary = manifest["metrics"]
        except Exception as exc:
            logger.warning("Failed to inspect pain-v3 manifest %s: %s", v3_file, exc)

    if not pain_available and has_torch:
        v1_models = _committed_v1_paths()
        if v1_models:
            pain_available = True
            tier = "v1-ensemble"
            model_version = "petmind-resnet18-ensemble-v1"
            dataset_version = "cat-pain-coco-catflw-v1"

    available = bool(detector_available and landmark_available and pain_available)

    # Reflect live loaded state if singleton is already initialized.
    loaded_detector = False
    loaded_landmark = False
    loaded_pain = False
    device = resolve_vision_device() if has_torch else ("cpu" if has_onnx else "none")
    with _SINGLETON_LOCK:
        if _SINGLETON is not None:
            loaded_detector = _SINGLETON._detector is not None
            loaded_landmark = _SINGLETON._landmarks is not None
            loaded_pain = _SINGLETON._pain_ensemble is not None
            device = _SINGLETON.device

    summary = (
        f"本地实时视觉模型就绪（{tier} · {device.upper()}）：SSD猫脸检测 + 48点关键点定位 + 疼痛风险识别"
        if available
        else "本地视觉权重或 PyTorch 运行时未就绪"
    )
    return {
        "available": available,
        "device": device,
        "detector_available": detector_available,
        "landmark_available": landmark_available,
        "pain_model_available": pain_available,
        "detector_loaded": loaded_detector or detector_available,
        "landmark_loaded": loaded_landmark or landmark_available,
        "pain_model_loaded": loaded_pain or pain_available,
        "pain_model_tier": tier,
        "model_version": model_version,
        "dataset_version": dataset_version,
        "metrics": metrics_summary,
        "summary": summary,
    }


def _parse_manifest_entries(manifest: Dict[str, Any], base_dir: Path) -> List[Dict[str, Any]]:
    raw_models = manifest.get("models")
    entries: List[Dict[str, Any]] = []
    default_size = int(manifest.get("input_size", 224))
    # The exported pain-v3 contract crops exactly the detector/GT box.  An
    # implicit margin here is especially dangerous: it changes both the image
    # pixels and the crop-normalized geometry while still producing plausible
    # scores.  Older manifests can opt into a margin by declaring it.
    default_padding = float(manifest.get("padding", 0.0))
    default_mean = tuple(float(v) for v in manifest.get("mean", IMAGENET_MEAN))
    default_std = tuple(float(v) for v in manifest.get("std", IMAGENET_STD))
    default_tta = bool(manifest.get("tta_flip", True))
    default_geom = bool(manifest.get("uses_geom", manifest.get("use_geom_features", False)))

    if isinstance(raw_models, list) and raw_models:
        fallback_weights = manifest.get("weights")
        for idx, item in enumerate(raw_models):
            if isinstance(item, str):
                item = {"path": item}
            if not isinstance(item, dict) or not item.get("path"):
                continue
            p = Path(item["path"])
            if not p.is_absolute():
                p = (base_dir / p).resolve()
            if not p.is_file():
                continue
            fmt = str(item.get("format") or ("onnx" if p.suffix.lower() == ".onnx" else "torchscript")).lower()
            w = item.get("weight")
            if w is None and isinstance(fallback_weights, list) and idx < len(fallback_weights):
                w = fallback_weights[idx]
            entries.append({
                "path": p,
                "format": fmt,
                "weight": float(w if w is not None else 1.0),
                "arch": item.get("arch") or item.get("backbone") or manifest.get("arch"),
                "input_size": int(item.get("input_size", default_size)),
                "padding": float(item.get("padding", default_padding)),
                "mean": tuple(float(v) for v in item.get("mean", default_mean)),
                "std": tuple(float(v) for v in item.get("std", default_std)),
                "tta_flip": bool(item.get("tta_flip", default_tta)),
                "uses_geom": bool(item.get("uses_geom", item.get("use_geom_features", default_geom))),
                "output_type": str(item.get("output_type", manifest.get("output_type", "logit"))).lower(),
                "dropout": float(item.get("dropout", 0.35)),
            })
    elif isinstance(manifest.get("checkpoints"), list):
        weights = manifest.get("weights") or []
        for idx, rel in enumerate(manifest["checkpoints"]):
            p = Path(rel)
            if not p.is_absolute():
                p = (base_dir / p).resolve()
            if not p.is_file():
                continue
            fmt = str(manifest.get("format") or ("onnx" if p.suffix.lower() == ".onnx" else "torchscript")).lower()
            w = float(weights[idx]) if idx < len(weights) else 1.0
            entries.append({
                "path": p,
                "format": fmt,
                "weight": w,
                "arch": manifest.get("arch"),
                "input_size": default_size,
                "padding": default_padding,
                "mean": default_mean,
                "std": default_std,
                "tta_flip": default_tta,
                "uses_geom": default_geom,
                "output_type": str(manifest.get("output_type", "logit")).lower(),
                "dropout": float(manifest.get("dropout", 0.35)),
            })
    return entries


def _crop_box(bbox: Sequence[float], size: Tuple[int, int], padding: float = 0.1) -> Tuple[int, int, int, int]:
    x1, y1, x2, y2 = (float(v) for v in bbox)
    width, height = size
    dx = (x2 - x1) * padding
    dy = (y2 - y1) * padding
    cx1 = max(0, math.floor(x1 - dx))
    cy1 = max(0, math.floor(y1 - dy))
    cx2 = min(width, math.ceil(x2 + dx))
    cy2 = min(height, math.ceil(y2 + dy))
    if cx2 <= cx1 + 1:
        cx1, cx2 = 0, width
    if cy2 <= cy1 + 1:
        cy1, cy2 = 0, height
    return (cx1, cy1, cx2, cy2)


def _crop_quality_issue(crop: Image.Image) -> Optional[Tuple[str, str]]:
    """Fast crop-level quality checks (aligned with research/coco-v1/predict_image.py)."""
    if min(crop.size) < 48:
        return ("face_not_present", "猫脸区域过小，请拉近距离使猫脸占据画面主要区域。")
    gray = ImageOps.grayscale(crop)
    gray.thumbnail((160, 160))
    stats = ImageStat.Stat(gray)
    if stats.mean[0] < 28:
        return ("brightness_invalid", "猫脸区域过暗，请在光线充足均匀的环境下重新拍摄。")
    if stats.mean[0] > 242:
        return ("brightness_invalid", "猫脸区域过曝，请避开强光直射后重新拍摄。")
    if stats.stddev[0] < 8:
        return ("image_blurry", "猫脸纹理细节不足，请对焦清晰后重新拍摄。")
    edges = gray.filter(ImageFilter.Kernel((3, 3), (0, 1, 0, 1, -4, 1, 0, 1, 0), scale=1, offset=128))
    interior = edges.crop((1, 1, max(2, edges.width - 1), max(2, edges.height - 1)))
    if ImageStat.Stat(interior).stddev[0] < 2.8:
        return ("image_blurry", "猫脸画面较模糊，请稳住设备在猫咪静止时重新拍摄。")
    width, height = crop.size
    flat_tiles = set()
    for y in range(3):
        for x in range(3):
            tile = crop.crop((x * width // 3, y * height // 3, (x + 1) * width // 3, (y + 1) * height // 3))
            if all(high - low <= 3 for low, high in tile.getextrema()):
                flat_tiles.add((x, y))
    if any((x + 1, y) in flat_tiles or (x, y + 1) in flat_tiles for x, y in flat_tiles):
        return ("face_occluded", "猫脸局部区域缺乏细节或存在遮挡，请完整拍清五官后重试。")
    return None


def compute_fgs_geometry_14(landmarks_px: np.ndarray) -> Tuple[np.ndarray, Dict[str, float]]:
    """Compute the 14 anatomical FGS geometric ratios (matching coco_pain_training.py)
    plus pose/roll diagnostics from 48 (x, y) landmarks.
    """
    pts = np.asarray(landmarks_px, dtype=np.float32).reshape(48, 2)
    eye = pts[list(EYE_INDICES)]
    ear = pts[list(EAR_INDICES)]
    muz = pts[list(MUZZLE_INDICES)]

    eye_w = max(1e-4, float(eye[:, 0].max() - eye[:, 0].min()))
    eye_h = float(eye[:, 1].max() - eye[:, 1].min())
    ear_w = max(1e-4, float(ear[:, 0].max() - ear[:, 0].min()))
    ear_h = float(ear[:, 1].max() - ear[:, 1].min())
    muz_w = max(1e-4, float(muz[:, 0].max() - muz[:, 0].min()))
    muz_h = float(muz[:, 1].max() - muz[:, 1].min())

    lid_l = float(np.linalg.norm(pts[6] - pts[7])) / eye_w
    lid_r = float(np.linalg.norm(pts[10] - pts[11])) / eye_w
    lid_l2 = float(np.linalg.norm(pts[4] - pts[5])) / eye_w
    lid_r2 = float(np.linalg.norm(pts[8] - pts[9])) / eye_w

    ear_eye_dy = float(eye[:, 1].mean() - ear[:, 1].mean()) / eye_w
    muz_eye_dy = float(muz[:, 1].mean() - eye[:, 1].mean()) / eye_w
    ear_tip_spread = float(np.linalg.norm(pts[24] - pts[29])) / eye_w

    vec = np.array([
        eye_h / eye_w,
        ear_h / ear_w,
        muz_h / muz_w,
        ear_w / eye_w,
        ear_h / eye_w,
        ear_eye_dy,
        muz_eye_dy,
        lid_l,
        lid_r,
        lid_l2,
        lid_r2,
        0.5 * (lid_l + lid_r),
        abs(lid_l - lid_r),
        ear_tip_spread,
    ], dtype=np.float32)

    # Pose yaw & roll diagnostics (aligned with predict_image.py)
    left_eye = pts[[4, 5]].mean(axis=0)
    right_eye = pts[[8, 9]].mean(axis=0)
    eye_axis = right_eye - left_eye
    dist_sq = float(np.dot(eye_axis, eye_axis))
    nose = pts[[12, 13, 14, 15]].mean(axis=0)
    widths = sorted(float(np.linalg.norm(pts[a] - pts[b])) for a, b in ((4, 5), (8, 9)))
    yaw_offset = abs(float(np.dot(nose - (left_eye + right_eye) / 2.0, eye_axis)) / dist_sq) if dist_sq > 1e-6 else 0.0
    eye_width_ratio = (widths[0] / widths[1]) if widths[1] > 1e-6 else 1.0
    head_roll_deg = abs(math.degrees(math.atan2(float(eye_axis[1]), max(1e-4, abs(float(eye_axis[0]))))))

    metrics = {
        "eye_aspect": round(float(eye_h / eye_w), 4),
        "mean_lid_aperture": round(float(0.5 * (lid_l + lid_r)), 4),
        "lid_asymmetry": round(float(abs(lid_l - lid_r)), 4),
        "ear_height_ratio": round(float(ear_h / ear_w), 4),
        "ear_tip_spread": round(float(ear_tip_spread), 4),
        "ear_eye_elevation": round(float(ear_eye_dy), 4),
        "muzzle_aspect": round(float(muz_h / muz_w), 4),
        "muzzle_eye_drop": round(float(muz_eye_dy), 4),
        "yaw_offset": round(float(yaw_offset), 4),
        "eye_width_ratio": round(float(eye_width_ratio), 4),
        "head_roll_deg": round(float(head_roll_deg), 2),
    }
    return vec, metrics


def compute_crop_geom_14(
    landmarks_px: np.ndarray,
    crop_box: Tuple[int, int, int, int],
    *,
    flipped: bool = False,
) -> np.ndarray:
    """Compute crop-normalized [0, 1] 14-d FGS geometry vector matching
    `differentiable_fgs_geometry` in `research/coco_pain_training.py`.

    When `flipped=True`, mirrors x -> 1 - x and swaps left/right eyelid apertures
    (6-7 <-> 10-11, 4-5 <-> 8-9) so TTA flip geometry is exact.
    """
    pts = np.asarray(landmarks_px, dtype=np.float32).reshape(48, 2).copy()
    cx1, cy1, cx2, cy2 = crop_box
    cw = max(1.0, float(cx2 - cx1))
    ch = max(1.0, float(cy2 - cy1))
    norm = np.empty_like(pts)
    norm[:, 0] = np.clip((pts[:, 0] - cx1) / cw, 0.0, 1.0)
    norm[:, 1] = np.clip((pts[:, 1] - cy1) / ch, 0.0, 1.0)
    if flipped:
        norm[:, 0] = 1.0 - norm[:, 0]
        # Swap left/right eye pairs (4,5 <-> 8,9 and 6,7 <-> 10,11) and ear tips (24 <-> 29).
        for a, b in ((4, 8), (5, 9), (6, 10), (7, 11), (24, 29)):
            tmp = norm[a].copy()
            norm[a] = norm[b]
            norm[b] = tmp
    vec, _ = compute_fgs_geometry_14(norm)
    return vec


def _is_clearly_turned(geom_metrics: Dict[str, float]) -> bool:
    yaw_offset = geom_metrics["yaw_offset"]
    eye_width_ratio = geom_metrics["eye_width_ratio"]
    head_roll_deg = geom_metrics["head_roll_deg"]
    return bool((yaw_offset >= 0.24 and eye_width_ratio <= 0.75) or head_roll_deg >= 38.0)


class _LocalSSDDetector:
    """In-process wrapper for `selected-gated.pt` preserving detector & verifier scores."""

    def __init__(self, checkpoint_path: Path, device: str):
        import torch
        from torchvision.models import MobileNet_V3_Small_Weights, mobilenet_v3_small
        from torchvision.models.detection import ssdlite320_mobilenet_v3_large

        self.path = Path(checkpoint_path)
        self.device = device
        checkpoint = torch.load(self.path, map_location="cpu", weights_only=True)
        if checkpoint.get("architecture") != SSD_ARCHITECTURE:
            raise ValueError(f"Unsupported face detector checkpoint architecture: {checkpoint.get('architecture')}")
        threshold = checkpoint.get("threshold")
        if not isinstance(threshold, (float, int)) or not math.isfinite(threshold) or not (0 < threshold < 1):
            raise ValueError("Invalid detector threshold")

        self.model = ssdlite320_mobilenet_v3_large(
            weights=None,
            weights_backbone=None,
            num_classes=2,
            score_thresh=0.03,
            nms_thresh=0.45,
            detections_per_img=20,
            topk_candidates=100,
        )
        self.model.load_state_dict(checkpoint["model_state"])
        self.model.to(device).eval()
        self.threshold = float(threshold)
        self.model_version = str(checkpoint.get("model_version", "catface-ssd-v1"))

        self.verifier = None
        self.verifier_threshold = 0.0
        self.verifier_preprocess = None
        if "verifier_state" in checkpoint:
            gate = checkpoint.get("verifier_threshold")
            if not isinstance(gate, (float, int)) or not math.isfinite(gate) or not (0 < gate < 1):
                raise ValueError("Invalid verifier threshold")
            self.verifier = mobilenet_v3_small(weights=None)
            self.verifier.load_state_dict(checkpoint["verifier_state"])
            self.verifier.to(device).eval()
            self.verifier_threshold = float(gate)
            self.verifier_preprocess = MobileNet_V3_Small_Weights.DEFAULT.transforms()

    def detect(self, image: Image.Image) -> List[DetectedFace]:
        import torch
        from torchvision.transforms.functional import to_tensor

        rgb = image.convert("RGB")
        w, h = rgb.size
        with torch.inference_mode():
            out = self.model([to_tensor(rgb).to(self.device)])[0]
            raw_boxes = out["boxes"].detach().cpu().numpy()
            raw_scores = out["scores"].detach().cpu().numpy()
            raw_labels = out["labels"].detach().cpu().numpy()

        candidates: List[Tuple[Tuple[int, int, int, int], float]] = []
        for box, score, label in zip(raw_boxes, raw_scores, raw_labels):
            if int(label) != 1 or not math.isfinite(float(score)) or float(score) < self.threshold:
                continue
            clipped = np.clip(np.asarray(box, dtype=float), 0, [w, h, w, h])
            if not np.isfinite(clipped).all() or (clipped[2] - clipped[0]) < 8 or (clipped[3] - clipped[1]) < 8:
                continue
            int_box = tuple(int(round(v)) for v in clipped.tolist())
            candidates.append((int_box, float(score)))

        if not candidates:
            return []

        if self.verifier is None:
            return [DetectedFace(bbox=b, detector_score=s, verifier_score=1.0) for b, s in candidates]

        with torch.inference_mode():
            crops = torch.stack([self.verifier_preprocess(rgb.crop(b)) for b, _ in candidates]).to(self.device)
            cat_scores = self.verifier(crops).softmax(dim=-1)[:, 281:286].sum(dim=-1).detach().cpu().numpy()

        verified: List[DetectedFace] = []
        for (box, det_score), ver_score in zip(candidates, cat_scores):
            v = float(ver_score)
            if math.isfinite(v) and v >= self.verifier_threshold:
                verified.append(DetectedFace(bbox=box, detector_score=round(det_score, 4), verifier_score=round(v, 4)))
        verified.sort(key=lambda item: item.detector_score * (0.5 + 0.5 * item.verifier_score), reverse=True)
        return verified


class _UnifiedLandmarkModel:
    """Loads either `ml/` multiscale/spatial checkpoints or legacy `catflw` checkpoints."""

    def __init__(self, checkpoint_path: Path, device: str):
        import torch
        from torch import nn
        from torchvision.models import mobilenet_v3_small

        self.path = Path(checkpoint_path)
        self.device = device
        ckpt = torch.load(self.path, map_location="cpu", weights_only=True)
        arch = ckpt.get("architecture")
        self.architecture = str(arch or "")
        self.model_version = str(ckpt.get("model_version") or self.architecture or "landmarks-48")

        if arch in (ML_LANDMARK_V1, ML_LANDMARK_V2):
            self.kind = "ml_ridge"
            self.padding = float(ckpt.get("padding", 0.1))
            self.image_size = int(ckpt.get("image_size", 224))
            dim = (24 + 48 + 96) * 7 * 7 if arch == ML_LANDMARK_V2 else 576 * 3 * 3
            backbone = mobilenet_v3_small(weights=None).features

            class _MLLandmarkNet(nn.Module):
                def __init__(self):
                    super().__init__()
                    self.architecture = arch
                    self.backbone = backbone
                    self.pool = nn.AdaptiveAvgPool2d((3, 3))
                    self.dropout = nn.Dropout(0.15)
                    self.head = nn.Linear(dim, 96)
                    self.register_buffer("feature_mean", torch.zeros(dim))
                    self.register_buffer("feature_std", torch.ones(dim))

                def forward(self, images):
                    if self.architecture == ML_LANDMARK_V2:
                        values = []
                        x = images
                        for idx, layer in enumerate(self.backbone):
                            x = layer(x)
                            if idx in (3, 8, 11):
                                values.append(torch.nn.functional.adaptive_avg_pool2d(x, (7, 7)).flatten(1))
                            if idx == 11:
                                break
                        feats = torch.cat(values, dim=1)
                    else:
                        feats = self.pool(self.backbone(images)).flatten(1)
                    normed = (feats - self.feature_mean) / self.feature_std
                    return self.head(self.dropout(normed)).reshape(-1, 48, 2)

            model = _MLLandmarkNet()
            model.load_state_dict(ckpt["model_state"])
            self.model = model.to(device).eval()
        elif arch in (CATFLW_V1, CATFLW_V2):
            self.kind = "catflw"
            self.padding = 0.0
            self.image_size = int(ckpt.get("image_size", 160))
            if arch == CATFLW_V2:
                from .catflw_model import make_model
                model = make_model(pretrained=False)
            else:
                model = mobilenet_v3_small(weights=None)
                model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, 96)
            model.load_state_dict(ckpt["state_dict"])
            self.model = model.to(device).eval()
        else:
            raise ValueError(f"Unsupported landmark checkpoint architecture: {arch}")

    def predict(self, image: Image.Image, bbox: Sequence[float]) -> Tuple[List[List[float]], List[Tuple[float, float]]]:
        """Return (landmarks_orig_px[48x2], points_box_normalized[48x2])."""
        import torch

        rgb = image.convert("RGB")
        x1, y1, x2, y2 = (float(v) for v in bbox)
        bw = max(1.0, x2 - x1)
        bh = max(1.0, y2 - y1)

        if self.kind == "ml_ridge":
            cbox = _crop_box((x1, y1, x2, y2), rgb.size, padding=self.padding)
            crop = rgb.crop(cbox).resize((self.image_size, self.image_size), Image.Resampling.BILINEAR)
            arr = np.asarray(crop, dtype=np.float32) / 255.0
            tensor = torch.from_numpy(arr).permute(2, 0, 1)
            mean = torch.tensor(IMAGENET_MEAN, dtype=torch.float32)[:, None, None]
            std = torch.tensor(IMAGENET_STD, dtype=torch.float32)[:, None, None]
            batch = ((tensor - mean) / std).unsqueeze(0).to(self.device)
            with torch.inference_mode():
                rel = self.model(batch)[0].detach().cpu().numpy()
            if not np.isfinite(rel).all():
                raise ValueError("Landmark model returned non-finite coordinates")
            cb = np.asarray(cbox, dtype=np.float32)
            full_px = rel * (cb[2:] - cb[:2]) + cb[:2]
        else:
            cbox = (math.floor(x1), math.floor(y1), math.ceil(x2), math.ceil(y2))
            crop = rgb.crop(cbox).resize((self.image_size, self.image_size), Image.Resampling.BILINEAR)
            arr = np.asarray(crop, dtype=np.float32) / 255.0
            tensor = torch.from_numpy(arr).permute(2, 0, 1)
            mean = torch.tensor(IMAGENET_MEAN, dtype=torch.float32)[:, None, None]
            std = torch.tensor(IMAGENET_STD, dtype=torch.float32)[:, None, None]
            batch = ((tensor - mean) / std).unsqueeze(0).to(self.device)
            with torch.inference_mode():
                logits = self.model(batch)
                if logits.shape != (1, 96) or not torch.isfinite(logits).all():
                    raise ValueError("Invalid CatFLW landmark output")
                rel = torch.sigmoid(logits).reshape(48, 2).detach().cpu().numpy()
            cw = max(1.0, float(cbox[2] - cbox[0]))
            ch = max(1.0, float(cbox[3] - cbox[1]))
            full_px = np.stack([cbox[0] + rel[:, 0] * cw, cbox[1] + rel[:, 1] * ch], axis=1)

        landmarks_px = [[round(float(px), 2), round(float(py), 2)] for px, py in full_px]
        points_norm = [
            (
                round(float(max(0.0, min(1.0, (px - x1) / bw))), 5),
                round(float(max(0.0, min(1.0, (py - y1) / bh))), 5),
            )
            for px, py in full_px
        ]
        return landmarks_px, points_norm


class _LoadedPainMember:
    """Single classifier member supporting torchscript, onnx, timm_state_dict, or coco_v2_multitask."""

    def __init__(self, spec: Dict[str, Any], device: str):
        self.spec = spec
        self.format = spec["format"]
        self.weight = float(spec["weight"])
        self.input_size = int(spec["input_size"])
        self.padding = float(spec.get("padding", 0.0))
        self.mean = tuple(float(v) for v in spec.get("mean", IMAGENET_MEAN))
        self.std = tuple(float(v) for v in spec.get("std", IMAGENET_STD))
        self.tta_flip = bool(spec.get("tta_flip", False))
        self.uses_geom = bool(spec.get("uses_geom", spec.get("use_geom_features", False)))
        self.output_type = str(spec.get("output_type", "logit")).lower()
        self.use_mobilenet_crop = bool(spec.get("use_mobilenet_crop", False))
        self.path: Path = spec["path"]
        self.device = device
        self._runtime_device = device
        self._model: Any = None
        self._onnx_session: Any = None
        self._preprocess: Any = None

        self._load()

    def _load(self) -> None:
        if self.format == "onnx":
            import onnxruntime as ort

            providers = ["CPUExecutionProvider"]
            if self.device == "cuda" and "CUDAExecutionProvider" in ort.get_available_providers():
                providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
            self._onnx_session = ort.InferenceSession(str(self.path), providers=providers)
            self._runtime_device = "cuda" if "CUDAExecutionProvider" in self._onnx_session.get_providers() else "cpu"
            return

        import torch
        from torchvision.models import MobileNet_V3_Small_Weights

        if self.use_mobilenet_crop:
            self._preprocess = MobileNet_V3_Small_Weights.DEFAULT.transforms()

        if self.format == "torchscript":
            # Load on CPU first; attempt move to target device and verify forward compatibility.
            model = torch.jit.load(str(self.path), map_location="cpu").eval()
            target = self.device
            if target != "cpu":
                try:
                    model_dev = model.to(target).eval()
                    dummy = torch.zeros(1, 3, self.input_size, self.input_size, device=target)
                    with torch.inference_mode():
                        if self.uses_geom:
                            dummy_geom = torch.zeros(1, 14, dtype=torch.float32, device=target)
                            _ = model_dev(dummy, dummy_geom)
                        else:
                            _ = model_dev(dummy)
                    model = model_dev
                    self._runtime_device = target
                except Exception as exc:
                    logger.info("TorchScript model %s kept on CPU (%s)", self.path.name, exc)
                    model = torch.jit.load(str(self.path), map_location="cpu").eval()
                    self._runtime_device = "cpu"
            else:
                self._runtime_device = "cpu"
            self._model = model
            return

        if self.format == "timm_state_dict":
            import timm

            state = torch.load(self.path, map_location="cpu", weights_only=True)
            arch = self.spec.get("arch") or (state.get("arch") if isinstance(state, dict) else None)
            if not arch:
                raise ValueError(f"timm_state_dict manifest entry missing 'arch' for {self.path}")
            state_dict = state.get("state_dict", state.get("model_state", state)) if isinstance(state, dict) else state
            model = timm.create_model(str(arch), pretrained=False, num_classes=1)
            model.load_state_dict(state_dict, strict=False)
            self._model = model.to(self.device).eval()
            self._runtime_device = self.device
            return

        if self.format == "coco_v2_multitask":
            import sys
            if str(REPO_ROOT) not in sys.path:
                sys.path.insert(0, str(REPO_ROOT))
            from research.coco_pain_training import CatPainMultiTaskNet

            state = torch.load(self.path, map_location="cpu", weights_only=True)
            backbone = state.get("backbone") or self.spec.get("arch") or "convnext_small"
            dropout = float(state.get("dropout", self.spec.get("dropout", 0.35)))
            model = CatPainMultiTaskNet(backbone_name=str(backbone), pretrained=False, dropout=dropout)
            model.load_state_dict(state["state_dict"])
            self._model = model.to(self.device).eval()
            self._runtime_device = self.device
            if "image_size" in state:
                self.input_size = int(state["image_size"])
            if "padding" in state:
                self.padding = float(state["padding"])
            return

        raise ValueError(f"Unsupported pain model format: {self.format}")

    def _prepare_array(self, crop: Image.Image) -> np.ndarray:
        resized = crop.resize((self.input_size, self.input_size), Image.Resampling.BICUBIC)
        arr = np.asarray(resized, dtype=np.float32) / 255.0
        mean = np.asarray(self.mean, dtype=np.float32).reshape(1, 1, 3)
        std = np.asarray(self.std, dtype=np.float32).reshape(1, 1, 3)
        arr = (arr - mean) / std
        return np.transpose(arr, (2, 0, 1))[None, ...]

    def predict_raw(
        self,
        image: Image.Image,
        bbox: Tuple[int, int, int, int],
        landmarks_px: Optional[np.ndarray] = None,
    ) -> float:
        """Return raw pain logit (averaged over original & flip when tta_flip=True)."""
        cbox = _crop_box(bbox, image.size, padding=self.padding) if self.padding > 0 else bbox
        base_crop = image.crop(cbox)
        views = [(base_crop, False), (ImageOps.mirror(base_crop), True)] if self.tta_flip else [(base_crop, False)]

        outputs: List[float] = []
        if self.format == "onnx":
            inputs = self._onnx_session.get_inputs()
            img_name = inputs[0].name
            for crop, is_flipped in views:
                feed: Dict[str, Any] = {img_name: self._prepare_array(crop).astype(np.float32)}
                if len(inputs) > 1 and self.uses_geom and landmarks_px is not None:
                    geom = compute_crop_geom_14(landmarks_px, cbox, flipped=is_flipped)
                    feed[inputs[1].name] = geom.astype(np.float32)[None, :]
                out = self._onnx_session.run(None, feed)[0]
                val = float(np.asarray(out).reshape(-1)[0])
                if self.output_type == "probability":
                    p = max(1e-5, min(1.0 - 1e-5, val))
                    val = math.log(p / (1.0 - p))
                outputs.append(val)
        else:
            import torch

            with torch.inference_mode():
                for crop, is_flipped in views:
                    if self._preprocess is not None:
                        tensor = self._preprocess(crop).unsqueeze(0).to(self._runtime_device)
                    else:
                        tensor = torch.from_numpy(self._prepare_array(crop)).to(self._runtime_device)
                    if self.uses_geom and landmarks_px is not None:
                        geom = compute_crop_geom_14(landmarks_px, cbox, flipped=is_flipped)
                        geom_tensor = torch.from_numpy(geom).unsqueeze(0).to(self._runtime_device)
                        out = self._model(tensor, geom_tensor)
                    else:
                        out = self._model(tensor)
                    if isinstance(out, tuple):
                        out = out[0]
                    val = float(out.reshape(-1)[0].detach().cpu().item())
                    if self.output_type == "probability":
                        p = max(1e-5, min(1.0 - 1e-5, val))
                        val = math.log(p / (1.0 - p))
                    outputs.append(val)

        return float(sum(outputs) / max(1, len(outputs)))


class _PainEnsemble:
    """Unified pain recognition classifier supporting pain-v3 manifest OR committed v1 ensemble."""

    def __init__(self, device: str, manifest_path: Optional[Path] = None):
        self.device = device
        v3_path = _manifest_path(manifest_path)

        self.tier: str = "v1-ensemble"
        self.model_version: str = "petmind-resnet18-ensemble-v1"
        self.dataset_version: str = "cat-pain-coco-catflw-v1"
        self.metrics: Dict[str, Any] = {}
        self.members: List[_LoadedPainMember] = []

        # Default calibration parameters (v1 committed ResNet18 margins are centered near 0,
        # scale ~[-1.0, +1.0]; Platt scaling maps them to calibrated [0, 1] probabilities).
        self.temperature: float = 1.0
        self.platt_a: float = 3.2
        self.platt_b: float = -0.15
        self.decision_threshold: float = 0.50
        self.min_margin: float = 0.04
        self.risk_low_max: float = 0.38
        self.risk_medium_max: float = 0.68
        self.max_model_disagreement: float = 0.45
        self.abstain_enabled: bool = True

        if v3_path.is_file():
            self._load_v3_manifest(v3_path)
        else:
            self._load_v1_committed()

    def _load_v3_manifest(self, manifest_file: Path) -> None:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        entries = _parse_manifest_entries(manifest, manifest_file.parent)
        if not entries:
            raise FileNotFoundError(f"pain-v3 manifest {manifest_file} references no existing model weights")
        self.members = [_LoadedPainMember(entry, self.device) for entry in entries]
        self.tier = "v3"
        self.model_version = str(manifest.get("model_version") or "petmind-pain-v3")
        self.dataset_version = str(manifest.get("dataset_version") or "cat-pain-coco-catflw-v3")
        self.metrics = dict(manifest.get("metrics") or {})

        cal = manifest.get("calibration") if isinstance(manifest.get("calibration"), dict) else {}
        self.temperature = max(1e-3, float(manifest.get("temperature", cal.get("temperature", 1.0))))
        self.platt_a = float(manifest.get("platt_a", cal.get("platt_a", cal.get("a", manifest.get("a", 1.0)))))
        self.platt_b = float(manifest.get("platt_b", cal.get("platt_b", cal.get("b", manifest.get("b", 0.0)))))
        self.decision_threshold = float(manifest.get("decision_threshold", cal.get("decision_threshold", 0.50)))

        rt = manifest.get("risk_thresholds") or {}
        self.risk_low_max = float(rt.get("low_max", 0.35))
        self.risk_medium_max = float(rt.get("medium_max", 0.65))

        ab = manifest.get("abstain_band") if isinstance(manifest.get("abstain_band"), dict) else None
        if ab is not None:
            # Match eval_pain_v3.py exactly: the v3 manifest owns both the
            # enable flag and the two abstention thresholds under abstain_band.
            # Do not silently apply a default disagreement gate when it is
            # disabled, otherwise a serving-only abstention skew is created.
            self.abstain_enabled = bool(ab.get("enabled", False))
            self.min_margin = float(ab.get("min_margin", 0.0))
            self.max_model_disagreement = float(ab.get("max_model_disagreement", math.inf))
        else:
            # Keep the pre-manifest flat-key contract working for custom/legacy
            # deployments, while making it opt-in instead of applying an
            # undeclared disagreement threshold.
            self.min_margin = float(manifest.get("min_margin", cal.get("min_margin", 0.0)))
            self.max_model_disagreement = float(
                manifest.get("max_model_disagreement", manifest.get("max_disagreement", math.inf))
            )
            self.abstain_enabled = any(
                key in manifest or key in cal
                for key in ("min_margin", "max_model_disagreement", "max_disagreement")
            )

    def _load_v1_committed(self) -> None:
        v1 = _committed_v1_paths()
        if not v1:
            raise FileNotFoundError("No committed pain classifier weights found under research/coco-v1/")
        for path, weight, tag in v1:
            self.members.append(
                _LoadedPainMember(
                    {
                        "path": path,
                        "format": "torchscript",
                        "weight": weight,
                        "input_size": 224,
                        "padding": 0.0,
                        "tta_flip": False,
                        "uses_geom": False,
                        "use_mobilenet_crop": True,
                        "output_type": "logit",
                        "tag": tag,
                    },
                    self.device,
                )
            )
        self.tier = "v1-ensemble"
        self.model_version = "petmind-resnet18-ensemble-v1"
        self.dataset_version = "cat-pain-coco-catflw-v1"
        self.metrics = {
            "acc85_holdout_accuracy": 0.8522,
            "acc85_holdout_balanced_accuracy": 0.8015,
            "multiscale_holdout_balanced_accuracy": 0.8119,
            "landmarks_holdout_accuracy": 0.8966,
        }

    def _platt_prob(self, raw_logit: float) -> float:
        scaled = (self.platt_a * raw_logit + self.platt_b) / self.temperature
        scaled = max(-30.0, min(30.0, scaled))
        return 1.0 / (1.0 + math.exp(-scaled))

    def predict(
        self,
        image: Image.Image,
        bbox: Tuple[int, int, int, int],
        landmarks_px: Optional[np.ndarray] = None,
    ) -> Dict[str, Any]:
        total_w = sum(m.weight for m in self.members)
        norm_weights = [m.weight / total_w for m in self.members]
        member_logits: List[float] = []
        member_probs: List[float] = []
        for member in self.members:
            raw_logit = member.predict_raw(image, bbox, landmarks_px)
            member_logits.append(raw_logit)
            member_probs.append(self._platt_prob(raw_logit))

        weighted_raw_logit = float(sum(w * logit for w, logit in zip(norm_weights, member_logits)))
        fused_prob = self._platt_prob(weighted_raw_logit)
        disagreement = float(max(member_probs) - min(member_probs)) if len(member_probs) > 1 else 0.0
        prob_std = float(np.std(member_probs)) if len(member_probs) > 1 else 0.0

        # Confidence combines decisiveness (distance from decision_threshold) and inter-model agreement.
        decisiveness = min(1.0, abs(fused_prob - self.decision_threshold) * 2.0)
        agreement = max(0.0, 1.0 - disagreement * 0.85)
        confidence = max(0.30, min(0.96, 0.55 * agreement + 0.45 * (0.45 + 0.55 * decisiveness)))

        margin_abstain = (
            self.abstain_enabled
            and self.min_margin > 0.0
            and abs(fused_prob - self.decision_threshold) < self.min_margin
        )
        disagree_abstain = self.abstain_enabled and disagreement > self.max_model_disagreement
        abstain = bool(margin_abstain or disagree_abstain)

        # The abstention band is an uncertainty signal around an otherwise
        # calibrated score, not a fourth clinical-risk class. Keep the
        # manifest-owned threshold and risk calibration intact so callers can
        # show a lower-confidence observation when image quality is sound.
        if fused_prob < self.risk_low_max:
            risk_level = "low"
        elif fused_prob < self.risk_medium_max:
            risk_level = "medium"
        else:
            risk_level = "high"

        abstain_reasons: List[str] = []
        if margin_abstain:
            abstain_reasons.append("min_margin")
        if disagree_abstain:
            abstain_reasons.append("model_disagreement")

        return {
            "pain_probability": round(fused_prob, 5),
            "fused_margin": round(weighted_raw_logit, 5),
            "confidence": round(confidence, 5),
            "risk_level": risk_level,
            "abstained": abstain,
            "abstain_band_triggered": abstain,
            "abstain_reasons": abstain_reasons,
            "margin_to_threshold": round(abs(fused_prob - self.decision_threshold), 5),
            "disagreement": round(disagreement, 4),
            "prob_std": round(prob_std, 4),
            "member_probabilities": [round(p, 4) for p in member_probs],
        }


def _boundary_reference_confidence(prediction: Dict[str, Any], ensemble: Any) -> float:
    """Map a manifest abstention-band hit to an honest, bounded reference confidence.

    The score remains calibrated by the frozen manifest. This display-only
    confidence describes how close the result is to a decision boundary or
    how much ensemble members disagree, and is deliberately held in a visibly
    lower band than ordinary completed observations.
    """
    probability = float(prediction["pain_probability"])
    threshold = float(getattr(ensemble, "decision_threshold", 0.5))
    min_margin = max(0.0, float(getattr(ensemble, "min_margin", 0.0)))
    max_disagreement = float(getattr(ensemble, "max_model_disagreement", math.inf))
    disagreement = max(0.0, float(prediction.get("disagreement", 0.0)))
    reasons = set(prediction.get("abstain_reasons") or ())

    uncertainty = 0.0
    if "min_margin" in reasons and min_margin > 0.0:
        # At the calibrated decision boundary uncertainty is greatest; it
        # tapers toward the edge of the manifest's abstention band.
        uncertainty = max(
            uncertainty,
            1.0 - min(1.0, abs(probability - threshold) / min_margin),
        )
    if "model_disagreement" in reasons and math.isfinite(max_disagreement):
        # Crossing the disagreement threshold starts in the lower-confidence
        # band and trends toward its floor as member predictions spread apart.
        spread = max(1e-6, 1.0 - max_disagreement)
        excess = min(1.0, max(0.0, (disagreement - max_disagreement) / spread))
        uncertainty = max(uncertainty, 0.35 + 0.65 * excess)

    return round(max(0.48, min(0.65, 0.65 - 0.17 * uncertainty)), 5)


def _build_anatomical_units(
    pain_prob: float,
    risk_level: str,
    geom: Dict[str, float],
) -> Tuple[Dict[str, int], Dict[str, Dict[str, Any]]]:
    """Derive 5 transparent anatomical visual cues from 48 landmarks + calibrated pain risk.

    These cues combine landmark geometry ratios with the visual classifier output to
    provide interpretable owner-facing observation clues. All text explicitly states
    that it is an AI visual/geometric observation reference, never a veterinary diagnosis.
    """
    # Normalize geometric cues (higher cue -> stronger visual similarity to FGS pain signs)
    # Typical neutral CatFLW geometry: mean_lid_aperture ~0.22-0.36, ear_height_ratio ~0.35-0.55,
    # ear_tip_spread ~1.25-1.65, muzzle_aspect ~0.55-0.85, head_roll_deg <15.
    lid = geom["mean_lid_aperture"]
    ear_h = geom["ear_height_ratio"]
    ear_spread = geom["ear_tip_spread"]
    muz_aspect = geom["muzzle_aspect"]
    roll = geom["head_roll_deg"]

    orbital_cue = max(0.0, min(1.0, (0.30 - lid) / 0.16))
    ear_cue = max(0.0, min(1.0, 0.55 * ((0.44 - ear_h) / 0.20) + 0.45 * ((ear_spread - 1.48) / 0.45)))
    muzzle_cue = max(0.0, min(1.0, (0.68 - muz_aspect) / 0.28))
    whisker_cue = max(0.0, min(1.0, 0.5 * muzzle_cue + 0.5 * pain_prob))
    head_cue = max(0.0, min(1.0, (roll - 10.0) / 25.0))

    def _to_level(cue: float, weight_prob: float = 0.65) -> int:
        blended = weight_prob * pain_prob + (1.0 - weight_prob) * cue
        if risk_level == "low":
            return 1 if (blended >= 0.48 and cue >= 0.65) else 0
        if risk_level == "high":
            if blended >= 0.66:
                return 2
            return 1 if blended >= 0.42 else 0
        # medium
        if blended >= 0.72:
            return 2
        if blended >= 0.42:
            return 1
        return 0

    ear_s = _to_level(ear_cue)
    orbital_s = _to_level(orbital_cue, weight_prob=0.60)
    muzzle_s = _to_level(muzzle_cue)
    whisker_s = _to_level(whisker_cue, weight_prob=0.70)
    head_s = _to_level(head_cue, weight_prob=0.55)

    # Ensure medium/high risk always surfaces at least one non-zero visual clue for explainability.
    if risk_level in ("medium", "high") and (ear_s + orbital_s + muzzle_s + whisker_s + head_s) == 0:
        if orbital_cue >= ear_cue:
            orbital_s = 1
        else:
            ear_s = 1

    fgs_scores = {
        "ear_score": ear_s,
        "orbital_score": orbital_s,
        "muzzle_score": muzzle_s,
        "whisker_score": whisker_s,
        "head_score": head_s,
    }

    level_desc = {
        "ear": (
            f"双耳轮廓基本直立自然（耳高宽比 {ear_h:.2f}，耳尖展距比 {ear_spread:.2f}），未见明显外旋压低。",
            f"双耳几何特征呈轻度外展或略压低趋势（耳高宽比 {ear_h:.2f}，耳尖展距比 {ear_spread:.2f}），建议结合安静状态复查。",
            f"双耳呈较明显外旋或压低形态（耳高宽比 {ear_h:.2f}，耳尖展距比 {ear_spread:.2f}），建议重点关注。",
        ),
        "orbital": (
            f"双眼眼睑开度自然（眼睑开度比 {lid:.2f}），未见明显眯眼收紧。",
            f"眼眶区域呈轻度收紧或半眯特征（眼睑开度比 {lid:.2f}），需排除困倦或强光影响。",
            f"眼眶区域呈较明显眯眼收紧特征（眼睑开度比 {lid:.2f}），建议结合清醒状态持续留意。",
        ),
        "muzzle": (
            f"口鼻轮廓自然圆润（口鼻纵横比 {muz_aspect:.2f}），未见明显紧绷变扁。",
            f"口鼻区域呈轻度紧张或扁平化趋势（口鼻纵横比 {muz_aspect:.2f}），建议结合多张照片对比。",
            f"口鼻区域呈较明显紧张或拉伸特征（口鼻纵横比 {muz_aspect:.2f}），建议结合整体状态观察。",
        ),
        "whisker": (
            "胡须垫区域未见明显异常紧张信号，建议结合近景自然光照片持续记录。",
            "结合口鼻轮廓与视觉特征提示胡须区可能存在轻度紧绷，建议近景复拍核对。",
            "结合面部视觉特征提示胡须区可能呈前伸或紧绷表现，建议留意猫咪是否持续不适。",
        ),
        "head": (
            f"头部姿态相对平稳（眼轴倾角 {roll:.1f}°），单图缺少完整肩线时请结合平时姿势观察。",
            f"头部姿态略有倾斜或低垂趋势（眼轴倾角 {roll:.1f}°），建议拍摄包含头颈肩线的照片复核。",
            f"头部姿态偏斜或低垂信号较明显（眼轴倾角 {roll:.1f}°），请结合精神食欲状态综合评估。",
        ),
    }

    obs_units = {
        "ears": {"score": ear_s, "evidence": level_desc["ear"][ear_s] + "（关键点几何辅助观察，非临床诊断）", "unscorable_reason": None},
        "eyes": {"score": orbital_s, "evidence": level_desc["orbital"][orbital_s] + "（关键点几何辅助观察，非临床诊断）", "unscorable_reason": None},
        "muzzle": {"score": muzzle_s, "evidence": level_desc["muzzle"][muzzle_s] + "（关键点几何辅助观察，非临床诊断）", "unscorable_reason": None},
        "whiskers": {"score": whisker_s, "evidence": level_desc["whisker"][whisker_s] + "（视觉特征辅助观察，非临床诊断）", "unscorable_reason": None},
        "head": {"score": head_s, "evidence": level_desc["head"][head_s] + "（关键点几何辅助观察，非临床诊断）", "unscorable_reason": None},
    }
    return fgs_scores, obs_units


class LocalVisionProvider:
    """Thread-safe local inference engine combining SSD cat detector, 48-pt landmarks & pain classifier."""

    provider_name = "local-vision"

    def __init__(
        self,
        *,
        ssd_path: Optional[str | Path] = None,
        landmark_path: Optional[str | Path] = None,
        manifest_path: Optional[str | Path] = None,
        device: str = "auto",
    ):
        self.device = resolve_vision_device(device)
        self.ssd_path = Path(ssd_path) if ssd_path else DEFAULT_SSD_WEIGHTS
        self.landmark_path = Path(landmark_path) if landmark_path else DEFAULT_LANDMARK_WEIGHTS
        self.manifest_path = _manifest_path(manifest_path)

        self._lock = threading.Lock()
        self._detector: Optional[_LocalSSDDetector] = None
        self._landmarks: Optional[_UnifiedLandmarkModel] = None
        self._pain_ensemble: Optional[_PainEnsemble] = None

    def _ensure_detector(self) -> _LocalSSDDetector:
        if self._detector is None:
            if not self.ssd_path.is_file():
                raise FileNotFoundError(f"SSD cat-face detector checkpoint missing: {self.ssd_path}")
            self._detector = _LocalSSDDetector(self.ssd_path, self.device)
        return self._detector

    def _ensure_landmarks(self) -> _UnifiedLandmarkModel:
        if self._landmarks is None:
            if not self.landmark_path.is_file():
                raise FileNotFoundError(f"Landmark checkpoint missing: {self.landmark_path}")
            self._landmarks = _UnifiedLandmarkModel(self.landmark_path, self.device)
        return self._landmarks

    def _ensure_pain(self) -> _PainEnsemble:
        if self._pain_ensemble is None:
            self._pain_ensemble = _PainEnsemble(self.device, self.manifest_path)
        return self._pain_ensemble

    @staticmethod
    def _is_cuda_oom(exc: RuntimeError) -> bool:
        """Return whether a runtime error is a CUDA memory-exhaustion failure.

        Do not treat arbitrary CUDA failures as retryable on CPU: an invalid
        checkpoint or an unsupported operation needs to remain visible to the
        worker.  PyTorch has used both wording variants across releases.
        """
        message = str(exc).lower()
        return "cuda" in message and ("out of memory" in message or "cuda oom" in message)

    def _fallback_to_cpu_after_oom(self, exc: RuntimeError) -> bool:
        """Atomically discard CUDA models so the current request can retry on CPU."""
        if self.device != "cuda" or not self._is_cuda_oom(exc):
            return False
        with self._lock:
            # Another request can win the fallback race while this one waits.
            if self.device != "cuda":
                # That request already discarded every CUDA model.  Retrying
                # this request is safe and avoids turning simultaneous OOMs
                # into an arbitrary failed analysis.
                return self.device == "cpu"
            logger.warning("CUDA out of memory in local vision; retrying this request on CPU")
            self._detector = None
            self._landmarks = None
            self._pain_ensemble = None
            self.device = "cpu"
            # Releasing the model references before empty_cache is important on
            # Windows where CUDA allocations can otherwise remain resident.
            gc.collect()
            try:
                import torch
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()
            except Exception:  # CUDA cleanup is best-effort only.
                pass
        return True

    def inspect_quality(self, image: Image.Image) -> VisionQualityAssessment:
        """Run real SSD cat-face detection + verifier + 48-landmark pose/visibility check."""
        rgb = ImageOps.exif_transpose(image).convert("RGB")
        iw, ih = rgb.size
        with self._lock:
            detector = self._ensure_detector()
            faces = detector.detect(rgb)

        if not faces:
            return VisionQualityAssessment(
                cat_present=False,
                faces_detected=0,
                face=None,
                landmarks_px=None,
                points_norm=None,
                face_angle_ok=False,
                blur_ok=True,
                brightness_ok=True,
                occlusion_ok=False,
                eyes_visible=False,
                ears_visible=False,
                muzzle_visible=False,
                failure_code="face_not_present",
                guidance=["未检测到清晰猫脸，请确保猫咪正脸入镜"],
                diagnostics={"cat_present": 0, "faces_detected": 0},
            )

        if len(faces) > 1:
            primary = faces[0]
            return VisionQualityAssessment(
                cat_present=True,
                faces_detected=len(faces),
                face=primary,
                landmarks_px=None,
                points_norm=None,
                face_angle_ok=False,
                blur_ok=True,
                brightness_ok=True,
                occlusion_ok=False,
                eyes_visible=False,
                ears_visible=False,
                muzzle_visible=False,
                failure_code="face_occluded",
                guidance=[f"检测到 {len(faces)} 只猫脸，请仅拍摄当前单只猫咪正脸"],
                diagnostics={
                    "cat_present": 1,
                    "faces_detected": len(faces),
                    "detector_score": primary.detector_score,
                    "verifier_score": primary.verifier_score,
                },
            )

        face = faces[0]
        x1, y1, x2, y2 = face.bbox
        crop = rgb.crop(face.bbox)
        bbox_area_ratio = ((x2 - x1) * (y2 - y1)) / max(1.0, float(iw * ih))

        issue = _crop_quality_issue(crop)
        blur_ok = True
        brightness_ok = True
        occlusion_ok = True
        failure_code: Optional[str] = None
        guidance: List[str] = []

        if issue is not None:
            code, tip = issue
            failure_code = code
            guidance.append(tip)
            if code == "image_blurry":
                blur_ok = False
            elif code == "brightness_invalid":
                brightness_ok = False
            elif code == "face_occluded":
                occlusion_ok = False

        with self._lock:
            lm_model = self._ensure_landmarks()
            landmarks_px, points_norm = lm_model.predict(rgb, face.bbox)

        pts = np.asarray(landmarks_px, dtype=np.float32)
        _, geom_metrics = compute_fgs_geometry_14(pts)
        turned = _is_clearly_turned(geom_metrics)
        face_angle_ok = not turned
        if turned:
            failure_code = failure_code or "face_angle_invalid"
            guidance.append("猫脸侧转或倾斜较明显，请尽量从正面平视拍摄。")

        def _region_in_frame(indices: Sequence[int]) -> bool:
            sub = pts[list(indices)]
            in_x = (sub[:, 0] >= -0.05 * iw) & (sub[:, 0] <= 1.05 * iw)
            in_y = (sub[:, 1] >= -0.05 * ih) & (sub[:, 1] <= 1.05 * ih)
            return bool(np.mean(in_x & in_y) >= 0.85)

        eyes_visible = _region_in_frame(EYE_INDICES) and occlusion_ok
        ears_visible = _region_in_frame(EAR_INDICES) and occlusion_ok
        muzzle_visible = _region_in_frame(MUZZLE_INDICES) and occlusion_ok
        if not eyes_visible:
            failure_code = failure_code or "eyes_not_visible"
            guidance.append("请确保猫咪双眼清晰入镜且未被遮挡。")
        if not ears_visible:
            failure_code = failure_code or "ears_not_visible"
            guidance.append("请确保猫咪双耳完整入镜，可略微拉远镜头。")
        if not muzzle_visible:
            failure_code = failure_code or "muzzle_not_visible"
            guidance.append("请确保猫咪口鼻区域清晰可见。")

        diagnostics: Dict[str, float | int] = {
            "cat_present": 1,
            "faces_detected": 1,
            "detector_score": face.detector_score,
            "verifier_score": face.verifier_score,
            "bbox_area_ratio": round(bbox_area_ratio, 4),
            "yaw_offset": geom_metrics["yaw_offset"],
            "head_roll_deg": geom_metrics["head_roll_deg"],
        }
        return VisionQualityAssessment(
            cat_present=True,
            faces_detected=1,
            face=face,
            landmarks_px=landmarks_px,
            points_norm=points_norm,
            face_angle_ok=face_angle_ok,
            blur_ok=blur_ok,
            brightness_ok=brightness_ok,
            occlusion_ok=occlusion_ok,
            eyes_visible=eyes_visible,
            ears_visible=ears_visible,
            muzzle_visible=muzzle_visible,
            failure_code=failure_code,
            guidance=guidance,
            diagnostics=diagnostics,
        )

    def analyze_image(self, image: Image.Image) -> Dict[str, Any]:
        """Run full local cat-face detection -> 48-landmark localization -> pain recognition."""
        start = time.monotonic()
        trace_id = f"local-{uuid.uuid4().hex[:16]}"
        rgb = ImageOps.exif_transpose(image).convert("RGB")
        iw, ih = rgb.size

        with self._lock:
            detector = self._ensure_detector()
            landmarks_model = self._ensure_landmarks()
            pain_model = self._ensure_pain()
            faces = detector.detect(rgb)

        model_version = pain_model.model_version
        dataset_version = pain_model.dataset_version

        def _unable(
            failure_code: str,
            explanation: str,
            quality_score: int,
            quality_checks: Dict[str, bool],
            *,
            loc_status: str = "no_face",
            boxes: Optional[List[List[float]]] = None,
            box: Optional[List[float]] = None,
            points_norm: Optional[List[Tuple[float, float]]] = None,
            landmarks_px: Optional[List[List[float]]] = None,
            det_score: Optional[float] = None,
            ver_score: Optional[float] = None,
        ) -> Dict[str, Any]:
            elapsed_ms = max(1, int((time.monotonic() - start) * 1000))
            localization = {
                "status": loc_status,
                "image_width": iw,
                "image_height": ih,
                "boxes": boxes or [],
                "box": tuple(box) if box is not None else None,
                "points": points_norm or [],
                "coordinate_space": "face_box_normalized",
                "detection_source": "local_ssd_catface",
                "landmark_source": "local_multiscale_48" if points_norm else None,
                "detector_score": det_score,
                "verifier_score": ver_score,
                "note": explanation,
            }
            observation = {
                "face_detection": {
                    "boxes": [
                        [
                            round(b[0] * 1000.0 / iw, 2),
                            round(b[1] * 1000.0 / ih, 2),
                            round(b[2] * 1000.0 / iw, 2),
                            round(b[3] * 1000.0 / ih, 2),
                        ]
                        for b in (boxes or [])[:5]
                    ]
                },
                "awake_state": "uncertain",
                "head_context_visible": False,
                "image_usable": False,
                "summary": explanation,
                "units": {
                    k: {"score": None, "evidence": explanation, "unscorable_reason": explanation}
                    for k in ("ears", "eyes", "muzzle", "whiskers", "head")
                },
                "next_steps": [
                    "请在光线柔和均匀处，从正面平视拍摄单只清醒猫咪的清晰正脸照片。",
                    "若猫咪持续出现精神差、食欲下降或明显不适，请直接联系兽医。",
                ],
                "limitations": [
                    "照片暂时不够清晰，暂无法给出可靠观察，建议换一张光线均匀的正面照再试。",
                    "本结果仅为健康观察辅助信息，不能替代专业兽医检查或诊断。",
                ],
                "localization": localization,
            }
            auto_loc = {
                "status": loc_status,
                "bbox": list(box) if box is not None else None,
                "box": list(box) if box is not None else None,
                "boxes": boxes or [],
                "image_width": iw,
                "image_height": ih,
                "landmarks": landmarks_px or [],
                "points": [list(pt) for pt in (points_norm or [])],
                "detector_score": det_score,
                "verifier_score": ver_score,
                "note": explanation,
            }
            return {
                "contract_version": "provider-result-v1",
                "status": "unable",
                "quality_score": quality_score,
                "pain_score": None,
                "risk_level": "unable",
                "confidence": None,
                "quality_checks": quality_checks,
                "explanation": explanation,
                "failure_code": failure_code,
                "model_version": model_version,
                "dataset_version": dataset_version,
                "provider_trace_id": trace_id,
                "inference_ms": elapsed_ms,
                "fgs": None,
                "observation": observation,
                "automatic_localization": auto_loc,
                "simulated": False,
            }

        if not faces:
            return _unable(
                "face_not_present",
                "未检测到清晰猫脸，请确保猫咪正脸入镜并占据足够画面后重新拍摄。",
                20,
                {
                    "face_present": False, "face_angle": False, "blur": True, "brightness": True,
                    "occlusion": False, "eyes_visible": False, "ears_visible": False, "muzzle_visible": False,
                },
                loc_status="no_face",
            )

        if len(faces) > 1:
            all_boxes = [list(f.bbox) for f in faces[:5]]
            return _unable(
                "face_occluded",
                f"检测到 {len(faces)} 只猫脸，请仅拍摄当前单只猫咪正脸后再进行分析。",
                45,
                {
                    "face_present": True, "face_angle": False, "blur": True, "brightness": True,
                    "occlusion": False, "eyes_visible": False, "ears_visible": False, "muzzle_visible": False,
                },
                loc_status="multiple_faces",
                boxes=all_boxes,
                det_score=faces[0].detector_score,
                ver_score=faces[0].verifier_score,
            )

        face = faces[0]
        box_list = list(face.bbox)
        crop = rgb.crop(face.bbox)

        issue = _crop_quality_issue(crop)
        if issue is not None:
            code, tip = issue
            checks = {
                "face_present": code != "face_not_present",
                "face_angle": True,
                "blur": code != "image_blurry",
                "brightness": code != "brightness_invalid",
                "occlusion": code != "face_occluded",
                "eyes_visible": code != "face_occluded",
                "ears_visible": code != "face_occluded",
                "muzzle_visible": code != "face_occluded",
            }
            return _unable(
                code,
                tip,
                48,
                checks,
                loc_status="unusable_image",
                boxes=[box_list],
                box=box_list,
                det_score=face.detector_score,
                ver_score=face.verifier_score,
            )

        with self._lock:
            landmarks_px, points_norm = landmarks_model.predict(rgb, face.bbox)

        pts_arr = np.asarray(landmarks_px, dtype=np.float32)
        geom_14, geom_metrics = compute_fgs_geometry_14(pts_arr)

        if _is_clearly_turned(geom_metrics):
            return _unable(
                "face_angle_invalid",
                "检测到猫脸侧转或倾斜角度较大，为避免误判已暂停输出风险分，请正面平视重拍。",
                52,
                {
                    "face_present": True, "face_angle": False, "blur": True, "brightness": True,
                    "occlusion": True, "eyes_visible": True, "ears_visible": True, "muzzle_visible": True,
                },
                loc_status="unusable_image",
                boxes=[box_list],
                box=box_list,
                points_norm=points_norm,
                landmarks_px=landmarks_px,
                det_score=face.detector_score,
                ver_score=face.verifier_score,
            )

        with self._lock:
            pred = pain_model.predict(rgb, face.bbox, pts_arr)

        quality_checks = {
            "face_present": True,
            "face_angle": True,
            "blur": True,
            "brightness": True,
            "occlusion": True,
            "eyes_visible": True,
            "ears_visible": True,
            "muzzle_visible": True,
        }
        quality_score = int(round(min(98.0, max(78.0, 82.0 + 10.0 * face.detector_score + 6.0 * min(1.0, face.verifier_score * 2.0)))))

        pain_prob = pred["pain_probability"]
        risk_level = pred["risk_level"]
        confidence = pred["confidence"]
        boundary_uncertain = bool(pred.get("abstain_band_triggered", pred.get("abstained", False)))
        if boundary_uncertain:
            confidence = _boundary_reference_confidence(pred, pain_model)
        boundary_note = (
            "这张照片的表情接近模型参考边界，光线或闪光也可能带来些许影响，"
            "因此这次参考的把握度较为有限；建议同时留意食欲和精神状态，"
            "并在明天柔和的自然光下再拍一张正面照作对比。"
        )
        fgs_scores, obs_units = _build_anatomical_units(pain_prob, risk_level, geom_metrics)

        risk_cn = {
            "low": "低疼痛风险参考",
            "medium": "中等关注提示",
            "high": "较高疼痛风险提示",
        }[risk_level]
        notable = [
            label for label, key in (
                ("耳朵姿态", "ear_score"),
                ("眼眶收紧", "orbital_score"),
                ("口鼻紧张", "muzzle_score"),
                ("胡须变化", "whisker_score"),
                ("头部姿态", "head_score"),
            )
            if fgs_scores[key] > 0
        ]
        if notable:
            cue_text = f"局部视觉与关键点几何在{'、'.join(notable)}观察到变化线索。"
        else:
            cue_text = "五项面部关键点与视觉特征未见明显紧张或不适表现。"

        explanation = (
            f"本地视觉模型分析完成（{risk_cn}，疼痛信号估计 {pain_prob * 100:.1f}%，置信度 {confidence * 100:.0f}%）。"
            f"{cue_text}{boundary_note if boundary_uncertain else ''}"
            "本结果仅为健康观察辅助信息，不能替代专业兽医检查或诊断。"
        )

        localization = {
            "status": "landmarks_ready",
            "image_width": iw,
            "image_height": ih,
            "boxes": [box_list],
            "box": tuple(box_list),
            "points": points_norm,
            "coordinate_space": "face_box_normalized",
            "detection_source": "local_ssd_catface",
            "landmark_source": "local_multiscale_48",
            "detector_score": face.detector_score,
            "verifier_score": face.verifier_score,
            "note": f"已由本地 SSD 检测猫脸（置信度 {face.detector_score:.2f}）并完成 48 个面部关键点定位。",
        }
        next_steps = (
            [
                "建议结合猫咪精神、食欲、躲藏和排泄变化，尽快携带近期照片与记录咨询兽医。",
                "如猫咪刚醒或受光线刺激，可在安静自然光下间隔片刻复拍对照。",
            ]
            if risk_level == "high"
            else [
                "建议在相近光线和正面角度下持续记录，对照该猫平时常态变化。",
                "若持续出现食欲下降、活动减少或反复异常提示，请及时联系兽医。",
            ]
        )
        if boundary_uncertain:
            next_steps = [
                "这次参考把握度较有限，请结合猫咪的食欲、精神和活动情况一起观察。",
                "建议明天在柔和自然光下拍一张正面照作对比；若持续不适，请及时联系兽医。",
            ]
        observation = {
            "face_detection": {
                "boxes": [[
                    round(box_list[0] * 1000.0 / iw, 2),
                    round(box_list[1] * 1000.0 / ih, 2),
                    round(box_list[2] * 1000.0 / iw, 2),
                    round(box_list[3] * 1000.0 / ih, 2),
                ]]
            },
            "awake_state": "awake",
            "head_context_visible": True,
            "image_usable": True,
            "summary": explanation,
            "units": obs_units,
            "next_steps": next_steps,
            "limitations": [
                f"由本地模型（{model_version} / {pain_model.tier}）纯图像推理生成，未经独立临床金标准验证。",
                "单张照片易受睡眠、强光、品种脸型和拍摄角度影响，低风险提示不能单独排除疼痛。",
                *(
                    ["本次结果触发了模型的边界不确定性提示，已降低参考置信度；评分仅供日常观察对照。"]
                    if boundary_uncertain
                    else []
                ),
            ],
            "localization": localization,
        }
        auto_loc = {
            "status": "landmarks_ready",
            "bbox": box_list,
            "box": box_list,
            "boxes": [box_list],
            "image_width": iw,
            "image_height": ih,
            "landmarks": landmarks_px,
            "points": [list(pt) for pt in points_norm],
            "detector_score": face.detector_score,
            "verifier_score": face.verifier_score,
            "note": localization["note"],
        }

        elapsed_ms = max(1, int((time.monotonic() - start) * 1000))
        return {
            "contract_version": "provider-result-v1",
            "status": "succeeded",
            "quality_score": quality_score,
            "pain_score": f"{pain_prob:.5f}",
            "risk_level": risk_level,
            "confidence": f"{confidence:.5f}",
            "quality_checks": quality_checks,
            "explanation": explanation,
            "failure_code": None,
            "model_version": model_version,
            "dataset_version": dataset_version,
            "provider_trace_id": trace_id,
            "inference_ms": elapsed_ms,
            "fgs": fgs_scores,
            "observation": observation,
            "automatic_localization": auto_loc,
            "simulated": False,
            "diagnostics": {
                "tier": pain_model.tier,
                "device": self.device,
                "member_probabilities": pred["member_probabilities"],
                "disagreement": pred["disagreement"],
                "boundary_uncertain": boundary_uncertain,
                "abstain_band_triggered": boundary_uncertain,
                "abstain_reasons": pred.get("abstain_reasons", []),
                "base_confidence": pred["confidence"],
                "reference_confidence": confidence,
                "geometry": geom_metrics,
            },
        }

    def analyze(self, raw: bytes, content_type: str = "image/jpeg") -> Dict[str, Any]:
        """Decode raw image bytes safely and execute local inference."""
        del content_type
        try:
            with Image.open(BytesIO(raw)) as source:
                if source.width < 1 or source.height < 1 or source.width * source.height > MAX_IMAGE_PIXELS:
                    raise ValueError("image dimensions out of bounds")
                source.load()
                # Persist a display-oriented pixel surface before closing the
                # source.  The same coordinates are later returned to the web
                # overlay, whose Image decoder also renders EXIF orientation.
                image = ImageOps.exif_transpose(source).convert("RGB")
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
            trace_id = f"local-{uuid.uuid4().hex[:16]}"
            explanation = "照片暂时无法读取，暂无法给出可靠观察，建议换一张光线均匀的正面照再试。"
            quality_checks = {
                "face_present": False,
                "face_angle": False,
                "blur": False,
                "brightness": False,
                "occlusion": False,
                "eyes_visible": False,
                "ears_visible": False,
                "muzzle_visible": False,
            }
            units = {
                key: {"score": None, "evidence": explanation, "unscorable_reason": explanation}
                for key in ("ears", "eyes", "muzzle", "whiskers", "head")
            }
            return {
                "contract_version": "provider-result-v1",
                "status": "unable",
                "quality_score": 0,
                "pain_score": None,
                "risk_level": "unable",
                "confidence": None,
                "quality_checks": quality_checks,
                "explanation": explanation,
                "failure_code": "invalid_image",
                "model_version": "local-vision-input-v1",
                "dataset_version": "not-applicable",
                "provider_trace_id": trace_id,
                "inference_ms": 0,
                "fgs": None,
                "observation": {
                    "face_detection": {"boxes": []},
                    "awake_state": "uncertain",
                    "head_context_visible": False,
                    "image_usable": False,
                    "summary": explanation,
                    "units": units,
                    "next_steps": ["请换一张光线均匀、猫咪正脸清晰入镜的照片后再试。"],
                    "limitations": ["图片无法读取，未输出疼痛风险评分。"],
                    "localization": None,
                },
                "automatic_localization": {
                    "status": "unusable_image",
                    "bbox": None,
                    "box": None,
                    "boxes": [],
                    "image_width": 0,
                    "image_height": 0,
                    "landmarks": [],
                    "points": [],
                    "detector_score": None,
                    "verifier_score": None,
                    "note": explanation,
                },
                "simulated": False,
                "diagnostics": {"invalid_image": True},
            }
        try:
            return self.analyze_image(image)
        except RuntimeError as exc:
            if not self._fallback_to_cpu_after_oom(exc):
                raise
            return self.analyze_image(image)


def get_local_vision_provider(
    *,
    ssd_path: Optional[str | Path] = None,
    landmark_path: Optional[str | Path] = None,
    manifest_path: Optional[str | Path] = None,
    device: str = "auto",
) -> LocalVisionProvider:
    """Return a cached singleton LocalVisionProvider (or custom instance if paths overridden)."""
    if ssd_path or landmark_path or manifest_path:
        return LocalVisionProvider(
            ssd_path=ssd_path,
            landmark_path=landmark_path,
            manifest_path=manifest_path,
            device=device,
        )
    global _SINGLETON
    with _SINGLETON_LOCK:
        if _SINGLETON is None:
            _SINGLETON = LocalVisionProvider(device=device)
        return _SINGLETON


def reset_local_vision_provider() -> None:
    """Clear the singleton cache (intended for tests)."""
    global _SINGLETON
    with _SINGLETON_LOCK:
        _SINGLETON = None
