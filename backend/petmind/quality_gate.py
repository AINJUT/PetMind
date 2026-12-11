"""Deterministic local image quality checks (pixel + optional real SSD/48pt vision gate).

Measures pixels locally to reject corrupt, dark, washed out, blurred, badly
framed, or non-cat frames before analysis dispatch. When the local vision stack
(SSDLite cat-face detector + CatFLW 48-landmark model) is active, it verifies
that a single front-facing cat is genuinely present and its eyes/ears/muzzle
are visible.
"""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
import logging
import os
from typing import Any, Optional
import warnings

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

try:  # OpenCV is optional for a small Windows development installation.
    import cv2  # type: ignore
except ImportError:  # pragma: no cover - exercised by installations without cv2
    cv2 = None


logger = logging.getLogger("petmind.quality_gate")

QUALITY_DIMENSIONS = (
    "face_present",
    "face_angle",
    "blur",
    "brightness",
    "occlusion",
    "eyes_visible",
    "ears_visible",
    "muzzle_visible",
)

GUIDANCE = {
    "face_present": "未检测到清晰猫脸，请确保猫咪正脸入镜并占据足够画面。",
    "face_angle": "请尽量从正面拍摄，减少侧脸或明显倾斜。",
    "blur": "照片可能不够清晰，请稳住设备并在猫咪静止时重新拍摄。",
    "brightness": "请在光线均匀、不过暗不过曝的环境下重新拍摄。",
    "occlusion": "请移开遮挡猫脸的手、物体或毛发后重新拍摄。",
    "eyes_visible": "请确保双眼区域清楚可见。",
    "ears_visible": "请确保双耳轮廓尽量完整地出现在画面中。",
    "muzzle_visible": "请确保口鼻区域清楚可见。",
}


@dataclass(frozen=True)
class QualityGateResult:
    quality_score: int
    tier: str
    quality_checks: dict[str, bool]
    guidance: list[str]
    diagnostics: dict[str, float | int]
    cat_present: Optional[bool] = None

    @property
    def accepted(self) -> bool:
        return self.quality_score >= 60

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "quality_score": self.quality_score,
            "tier": self.tier,
            "quality_checks": self.quality_checks,
            "guidance": self.guidance,
            "diagnostics": self.diagnostics,
        }
        if self.cat_present is not None:
            payload["cat_present"] = self.cat_present
        return payload


def _should_use_vision_gate(explicit: Optional[bool] = None) -> bool:
    if explicit is not None:
        return bool(explicit)
    env_flag = os.environ.get("PETMIND_QUALITY_USE_VISION", "").strip().lower()
    if env_flag in ("true", "1", "yes", "on"):
        return True
    if env_flag in ("false", "0", "no", "off"):
        return False
    try:
        from .config import get_settings, resolve_analysis_provider

        settings = get_settings()
        setting_flag = str(getattr(settings, "quality_use_vision", "auto")).strip().lower()
        if setting_flag == "true":
            return True
        if setting_flag == "false":
            return False
        effective = resolve_analysis_provider(settings)
        if getattr(settings, "environment", "development") == "test" and effective != "local":
            return False
        if effective == "local":
            from .ai.local_vision import local_vision_capability
            return bool(local_vision_capability().get("detector_available"))
    except Exception:
        return False
    return False


def _gradient_detail(gray: np.ndarray) -> float:
    if cv2 is not None:
        return float(cv2.Laplacian(gray.astype(np.uint8), cv2.CV_64F).var())
    # Pillow/NumPy fallback: gradient-energy variance correlates with blur.
    vertical = np.diff(gray, axis=0)
    horizontal = np.diff(gray, axis=1)
    return float(np.var(vertical) + np.var(horizontal))


def _region_detail(gray: np.ndarray, y0: float, y1: float, x0: float, x1: float) -> float:
    height, width = gray.shape
    region = gray[int(height * y0):max(int(height * y1), int(height * y0) + 1),
                  int(width * x0):max(int(width * x1), int(width * x0) + 1)]
    if region.size < 4:
        return 0.0
    return _gradient_detail(region)


MAX_IMAGE_PIXELS = 16_000_000
ANALYSIS_MAX_SIDE = 320


def inspect_image(image_bytes: bytes, *, use_vision: Optional[bool] = None) -> QualityGateResult:
    """Evaluate the eight stable quality dimensions from local image bytes.

    Invalid image bytes deliberately produce a zero-score reject response so a
    caller can use the same recapture UI for decode failures and poor photos.
    """
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(image_bytes)) as source:
                if source.width < 1 or source.height < 1 or source.width * source.height > MAX_IMAGE_PIXELS:
                    raise ValueError("image dimensions out of bounds")
                source.load()
                transposed = ImageOps.exif_transpose(source)
                image = transposed.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombWarning):
        checks = {name: False for name in QUALITY_DIMENSIONS}
        return QualityGateResult(0, "reject", checks, ["图片无法读取，请重新选择一张清晰的猫脸照片。"], {}, cat_present=False)

    orig_width, orig_height = image.size
    max_side = max(orig_width, orig_height)
    if max_side > ANALYSIS_MAX_SIDE:
        scale = ANALYSIS_MAX_SIDE / float(max_side)
        analysis_image = image.resize(
            (max(1, int(round(orig_width * scale))), max(1, int(round(orig_height * scale)))),
            Image.Resampling.BILINEAR,
        )
    else:
        analysis_image = image

    pixels = np.asarray(analysis_image, dtype=np.float32)
    height, width = pixels.shape[:2]
    gray = pixels[..., 0] * 0.299 + pixels[..., 1] * 0.587 + pixels[..., 2] * 0.114
    brightness = float(gray.mean())
    channel_range = pixels.max(axis=2) - pixels.min(axis=2)
    chroma = float(channel_range.mean())
    detail = _gradient_detail(gray)
    center = gray[int(height * 0.2):max(int(height * 0.8), 1), int(width * 0.2):max(int(width * 0.8), 1)]
    center_std = float(center.std()) if center.size else 0.0

    usable_size = orig_width >= 48 and orig_height >= 48
    aspect_ratio = orig_width / float(orig_height) if orig_height else 0.0
    aspect_ok = 0.4 <= aspect_ratio <= 2.5
    brightness_ok = 35.0 <= brightness <= 225.0
    blur_ok = bool(usable_size and detail >= 12.0)

    diagnostics: dict[str, float | int] = {
        "width": orig_width,
        "height": orig_height,
        "aspect_ratio": round(aspect_ratio, 3),
        "brightness_mean": round(brightness, 2),
        "chroma_mean": round(chroma, 2),
        "detail": round(detail, 2),
        "vision_gate": 0,
    }

    # Optional real SSD cat-face + 48-landmark quality verification.
    if _should_use_vision_gate(use_vision) and usable_size and aspect_ok:
        try:
            from .ai.local_vision import get_local_vision_provider

            vq = get_local_vision_provider().inspect_quality(image)
            diagnostics.update(vq.diagnostics)
            diagnostics["vision_gate"] = 1

            if not vq.cat_present or vq.faces_detected != 1:
                checks = {
                    "face_present": False,
                    "face_angle": False,
                    "blur": blur_ok,
                    "brightness": brightness_ok,
                    "occlusion": False,
                    "eyes_visible": False,
                    "ears_visible": False,
                    "muzzle_visible": False,
                }
                score = min(45, int(round(100 * sum(checks.values()) / len(QUALITY_DIMENSIONS))))
                guidance = list(vq.guidance) or ["未检测到清晰猫脸，请确保猫咪正脸入镜"]
                if not blur_ok:
                    guidance.append(GUIDANCE["blur"])
                if not brightness_ok:
                    guidance.append(GUIDANCE["brightness"])
                return QualityGateResult(
                    score,
                    "reject",
                    checks,
                    guidance,
                    diagnostics,
                    cat_present=vq.cat_present,
                )

            checks = {
                "face_present": True,
                "face_angle": vq.face_angle_ok,
                "blur": bool(blur_ok and vq.blur_ok),
                "brightness": bool(brightness_ok and vq.brightness_ok),
                "occlusion": vq.occlusion_ok,
                "eyes_visible": vq.eyes_visible,
                "ears_visible": vq.ears_visible,
                "muzzle_visible": vq.muzzle_visible,
            }
            score = int(round(100 * sum(checks.values()) / len(QUALITY_DIMENSIONS)))
            if not checks["face_angle"] or not checks["blur"] or not checks["brightness"]:
                score = min(score, 75)
            tier = "pass" if score >= 80 else "caution" if score >= 60 else "reject"
            guidance = list(vq.guidance)
            for name in QUALITY_DIMENSIONS:
                if not checks[name] and GUIDANCE[name] not in guidance:
                    guidance.append(GUIDANCE[name])
            if not guidance:
                guidance = ["已通过猫脸检测与质量检查，可继续进行健康观察。"]
            return QualityGateResult(
                score,
                tier,
                checks,
                guidance,
                diagnostics,
                cat_present=True,
            )
        except Exception as exc:
            logger.warning("Vision quality gate unavailable, falling back to pixel checks: %s", exc)

    # Pixel-heuristic fallback (used when vision weights are disabled/unavailable or in fast demo unit tests).
    face_present = bool(usable_size and aspect_ok and brightness_ok and detail >= 5.0 and center_std >= 8.0)

    left = gray[:, : width // 2]
    right = np.fliplr(gray[:, width - width // 2:])
    paired_width = min(left.shape[1], right.shape[1])
    symmetry_delta = float(np.abs(left[:, :paired_width] - right[:, :paired_width]).mean()) if paired_width else 255.0
    face_angle = bool(face_present and symmetry_delta <= 65.0)
    occlusion = bool(face_present and center_std >= 10.0)

    eye_detail = min(_region_detail(gray, 0.30, 0.55, 0.18, 0.46), _region_detail(gray, 0.30, 0.55, 0.54, 0.82))
    ear_detail = min(_region_detail(gray, 0.05, 0.35, 0.08, 0.38), _region_detail(gray, 0.05, 0.35, 0.62, 0.92))
    muzzle_detail = _region_detail(gray, 0.52, 0.82, 0.32, 0.68)
    eyes_visible = bool(face_present and eye_detail >= 4.0)
    ears_visible = bool(face_present and ear_detail >= 4.0)
    muzzle_visible = bool(face_present and muzzle_detail >= 3.0)

    checks = {
        "face_present": face_present,
        "face_angle": face_angle,
        "blur": blur_ok,
        "brightness": brightness_ok,
        "occlusion": occlusion,
        "eyes_visible": eyes_visible,
        "ears_visible": ears_visible,
        "muzzle_visible": muzzle_visible,
    }
    score = int(round(100 * sum(checks.values()) / len(QUALITY_DIMENSIONS)))
    tier = "pass" if score >= 80 else "caution" if score >= 60 else "reject"
    guidance = [GUIDANCE[name] for name in QUALITY_DIMENSIONS if not checks[name]]
    if not guidance:
        guidance = ["照片质量满足观察前检查，可继续进行健康观察。"]
    diagnostics["symmetry_delta"] = round(symmetry_delta, 2)
    return QualityGateResult(
        score,
        tier,
        checks,
        guidance,
        diagnostics,
        cat_present=face_present,
    )
