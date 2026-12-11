"""Cat pain binary classifier jointly supervised with CatFLW 48-point landmarks (v2).

v2 Architecture Upgrades:
- Preserves 2D spatial feature maps for the auxiliary CatFLW 48-point landmark head
  (with 2.5x loss weighting on FGS eye & ear anatomical landmarks).
- Dual AvgPool + MaxPool visual representation to retain localized orbital/ear cues.
- Differentiable anatomical FGS geometry features (eye aperture, ear spread/height,
  muzzle ratios) computed from predicted 48 landmarks and fused into the pain classifier.
- Exact 2D rotation transformation of CatFLW landmarks during data augmentation.
- In-memory raw image byte caching for fast Apple Silicon MPS / CUDA training.

Strict evaluation discipline:
- CatFLW landmarks are attached to COCO boxes only when IoU >= 0.30.
- Inference uses image pixels only (never ground-truth CatFLW landmarks at test time).
- Threshold & ensemble weights are calibrated strictly on training/OOF predictions.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import copy
from io import BytesIO
import json
import math
import os
from pathlib import Path
import random
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

os.environ.setdefault("TORCH_HOME", str(Path(__file__).resolve().parents[1] / "backend/data/torch-cache"))

import numpy as np
from PIL import Image, ImageOps
import torch
from torch import nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler
from torchvision import models, transforms


IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)

# CatFLW 48-point anatomical region indices (matching observation.js)
EYE_INDICES = (1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 36, 37, 38, 39, 40, 41)
EAR_INDICES = tuple(range(22, 32))
MUZZLE_INDICES = tuple(i for i in range(48) if i not in EYE_INDICES and i not in EAR_INDICES)


@dataclass
class FaceSample:
    image_path: str
    stem: str
    split: str
    bbox: Tuple[float, float, float, float]  # x1, y1, x2, y2
    label: Optional[int]  # 0=no_pain, 1=pain, None=landmark-only
    landmarks: Optional[List[Tuple[float, float]]]  # 48 (x, y) in image pixels
    image_id: int
    ann_id: int


def to_catflw_stem(file_name: str) -> str:
    base = file_name.split(".rf.")[0]
    for suffix in ("_png", "_jpg", "_jpeg"):
        if base.endswith(suffix):
            return base[: -len(suffix)]
    return base


def box_iou(a: Sequence[float], b: Sequence[float]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    return inter / max(1e-6, area_a + area_b - inter)


def load_catflw_index(catflw_dir: Optional[Path]) -> Dict[str, Tuple[Path, Tuple[float, float, float, float], List[Tuple[float, float]]]]:
    if catflw_dir is None or not catflw_dir.is_dir():
        return {}
    images = {p.stem: p for p in (catflw_dir / "images").iterdir() if p.is_file()}
    index = {}
    for label_path in (catflw_dir / "labels").iterdir():
        if not label_path.is_file() or label_path.suffix != ".json":
            continue
        stem = label_path.stem
        img_path = images.get(stem)
        if img_path is None:
            continue
        raw = json.loads(label_path.read_text())
        bbox = raw.get("bounding_boxes")
        pts = raw.get("labels")
        if (
            isinstance(bbox, list) and len(bbox) == 4
            and isinstance(pts, list) and len(pts) == 48
        ):
            index[stem] = (
                img_path,
                (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])),
                [(float(p[0]), float(p[1])) for p in pts],
            )
    return index


def load_coco_samples(
    coco_dir: Path,
    split: str,
    catflw_index: Dict[str, Tuple[Path, Tuple[float, float, float, float], List[Tuple[float, float]]]],
) -> List[FaceSample]:
    ann_path = coco_dir / split / "_annotations.coco.json"
    data = json.loads(ann_path.read_text())
    cat_map = {c["id"]: c["name"] for c in data["categories"]}
    img_map = {img["id"]: img for img in data["images"]}
    samples: List[FaceSample] = []
    for ann in data["annotations"]:
        cname = cat_map.get(ann["category_id"])
        if cname not in ("no_pain", "pain"):
            continue
        img_info = img_map[ann["image_id"]]
        fn = img_info["file_name"]
        stem = to_catflw_stem(fn)
        x, y, w, h = ann["bbox"]
        bbox = (float(x), float(y), float(x + w), float(y + h))
        landmarks = None
        cf = catflw_index.get(stem)
        if cf is not None and box_iou(bbox, cf[1]) >= 0.30:
            landmarks = cf[2]
        samples.append(
            FaceSample(
                image_path=str(coco_dir / split / fn),
                stem=stem,
                split=split,
                bbox=bbox,
                label=1 if cname == "pain" else 0,
                landmarks=landmarks,
                image_id=int(ann["image_id"]),
                ann_id=int(ann["id"]),
            )
        )
    return samples


def load_extra_catflw_samples(
    catflw_index: Dict[str, Tuple[Path, Tuple[float, float, float, float], List[Tuple[float, float]]]],
    excluded_stems: set[str],
) -> List[FaceSample]:
    extra: List[FaceSample] = []
    for idx, (stem, (img_path, bbox, pts)) in enumerate(sorted(catflw_index.items())):
        if stem in excluded_stems:
            continue
        extra.append(
            FaceSample(
                image_path=str(img_path),
                stem=stem,
                split="catflw_unlabeled",
                bbox=bbox,
                label=None,
                landmarks=pts,
                image_id=-(idx + 1),
                ann_id=-(idx + 1),
            )
        )
    return extra


def compute_crop_box(
    bbox: Tuple[float, float, float, float],
    img_w: int,
    img_h: int,
    padding: float = 0.15,
    jitter: float = 0.0,
    rng: Optional[random.Random] = None,
) -> Tuple[float, float, float, float]:
    x1, y1, x2, y2 = bbox
    bw = max(4.0, x2 - x1)
    bh = max(4.0, y2 - y1)
    side_w = bw * (1.0 + 2.0 * padding)
    side_h = bh * (1.0 + 2.0 * padding)
    cx = 0.5 * (x1 + x2)
    cy = 0.5 * (y1 + y2)
    if jitter > 0.0 and rng is not None:
        scale_j = 1.0 + rng.uniform(-jitter, jitter)
        side_w *= scale_j
        side_h *= scale_j
        cx += rng.uniform(-jitter, jitter) * bw
        cy += rng.uniform(-jitter, jitter) * bh
    nx1 = max(0.0, cx - 0.5 * side_w)
    ny1 = max(0.0, cy - 0.5 * side_h)
    nx2 = min(float(img_w), cx + 0.5 * side_w)
    ny2 = min(float(img_h), cy + 0.5 * side_h)
    if nx2 <= nx1 + 2.0:
        nx1, nx2 = 0.0, float(img_w)
    if ny2 <= ny1 + 2.0:
        ny1, ny2 = 0.0, float(img_h)
    return nx1, ny1, nx2, ny2


class ImageByteCache:
    """Caches raw JPEG/PNG bytes in RAM (~60MB for 2k images) to eliminate disk latency."""

    def __init__(self, samples: Sequence[FaceSample]):
        self._bytes: Dict[str, bytes] = {}
        for s in samples:
            if s.image_path not in self._bytes:
                self._bytes[s.image_path] = Path(s.image_path).read_bytes()

    def open_rgb(self, path: str) -> Image.Image:
        raw = self._bytes.get(path)
        if raw is None:
            raw = Path(path).read_bytes()
            self._bytes[path] = raw
        with Image.open(BytesIO(raw)) as img:
            return ImageOps.exif_transpose(img).convert("RGB")


def rotate_norm_point(nx: float, ny: float, angle_deg: float) -> Tuple[float, float]:
    """Match PIL Image.rotate(angle_deg) counter-clockwise rotation around image center (0.5, 0.5)."""
    rad = math.radians(angle_deg)
    c, s = math.cos(rad), math.sin(rad)
    dx, dy = nx - 0.5, ny - 0.5
    rx = dx * c + dy * s + 0.5
    ry = -dx * s + dy * c + 0.5
    return rx, ry


class CatPainDataset(Dataset):
    def __init__(
        self,
        samples: Sequence[FaceSample],
        cache: ImageByteCache,
        image_size: int = 288,
        padding: float = 0.15,
        train: bool = False,
        seed: int = 42,
    ):
        self.samples = list(samples)
        self.cache = cache
        self.image_size = image_size
        self.padding = padding
        self.train = train
        self.rng = random.Random(seed)
        if train:
            self.color_aug = transforms.Compose([
                transforms.ColorJitter(brightness=0.22, contrast=0.22, saturation=0.18, hue=0.03),
                transforms.RandomGrayscale(p=0.04),
                transforms.RandomApply([transforms.GaussianBlur(kernel_size=3, sigma=(0.1, 1.0))], p=0.12),
            ])
            self.erase = transforms.RandomErasing(p=0.12, scale=(0.02, 0.10), ratio=(0.3, 3.3), value="random")
        else:
            self.color_aug = None
            self.erase = None
        self.to_tensor = transforms.ToTensor()
        self.normalize = transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD)

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, idx: int):
        sample = self.samples[idx]
        img = self.cache.open_rgb(sample.image_path)
        w, h = img.size
        cx1, cy1, cx2, cy2 = compute_crop_box(
            sample.bbox,
            w,
            h,
            padding=self.padding,
            jitter=0.08 if self.train else 0.0,
            rng=self.rng if self.train else None,
        )
        ix1, iy1, ix2, iy2 = int(math.floor(cx1)), int(math.floor(cy1)), int(math.ceil(cx2)), int(math.ceil(cy2))
        crop = img.crop((ix1, iy1, ix2, iy2))
        crop = crop.resize((self.image_size, self.image_size), Image.Resampling.BICUBIC)

        flipped = False
        if self.train and self.rng.random() < 0.5:
            crop = ImageOps.mirror(crop)
            flipped = True

        angle = 0.0
        if self.train and self.rng.random() < 0.5:
            angle = self.rng.uniform(-10.0, 10.0)
            crop = crop.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=(128, 128, 128))

        if self.color_aug is not None:
            crop = self.color_aug(crop)

        tensor = self.normalize(self.to_tensor(crop))
        if self.erase is not None:
            tensor = self.erase(tensor)

        # Normalize CatFLW landmarks into crop [0, 1], applying exact rotation if rotated.
        has_lm = sample.landmarks is not None and (not flipped)
        lm_tensor = torch.zeros(96, dtype=torch.float32)
        if has_lm:
            cw = max(1.0, float(ix2 - ix1))
            ch = max(1.0, float(iy2 - iy1))
            coords = []
            valid = True
            for px, py in sample.landmarks:
                nx = (px - ix1) / cw
                ny = (py - iy1) / ch
                if abs(angle) > 1e-6:
                    nx, ny = rotate_norm_point(nx, ny, angle)
                if not (-0.08 <= nx <= 1.08 and -0.08 <= ny <= 1.08):
                    valid = False
                    break
                coords.append(min(1.0, max(0.0, nx)))
                coords.append(min(1.0, max(0.0, ny)))
            if valid:
                lm_tensor = torch.tensor(coords, dtype=torch.float32)
            else:
                has_lm = False

        label = -1.0 if sample.label is None else float(sample.label)
        return tensor, torch.tensor(label, dtype=torch.float32), lm_tensor, torch.tensor(1.0 if has_lm else 0.0, dtype=torch.float32)


class SpatialFeatureExtractor(nn.Module):
    """Wraps torchvision backbones so forward(x) returns NCHW spatial feature maps."""

    def __init__(self, name: str, pretrained: bool = True):
        super().__init__()
        self.name = name
        self.kind = "nchw"
        if name == "convnext_tiny":
            weights = models.ConvNeXt_Tiny_Weights.DEFAULT if pretrained else None
            net = models.convnext_tiny(weights=weights)
            self.features = net.features
            self.out_channels = 768
        elif name == "convnext_small":
            weights = models.ConvNeXt_Small_Weights.DEFAULT if pretrained else None
            net = models.convnext_small(weights=weights)
            self.features = net.features
            self.out_channels = 768
        elif name == "efficientnet_v2_s":
            weights = models.EfficientNet_V2_S_Weights.DEFAULT if pretrained else None
            net = models.efficientnet_v2_s(weights=weights)
            self.features = net.features
            self.out_channels = 1280
        elif name == "efficientnet_v2_m":
            weights = models.EfficientNet_V2_M_Weights.DEFAULT if pretrained else None
            net = models.efficientnet_v2_m(weights=weights)
            self.features = net.features
            self.out_channels = 1280
        elif name == "swin_t":
            weights = models.Swin_T_Weights.DEFAULT if pretrained else None
            net = models.swin_t(weights=weights)
            self.features = nn.Sequential(net.features, net.norm)
            self.kind = "nhwc"
            self.out_channels = 768
        elif name == "swin_s":
            weights = models.Swin_S_Weights.DEFAULT if pretrained else None
            net = models.swin_s(weights=weights)
            self.features = nn.Sequential(net.features, net.norm)
            self.kind = "nhwc"
            self.out_channels = 768
        elif name == "resnet50":
            weights = models.ResNet50_Weights.DEFAULT if pretrained else None
            net = models.resnet50(weights=weights)
            self.features = nn.Sequential(
                net.conv1, net.bn1, net.relu, net.maxpool,
                net.layer1, net.layer2, net.layer3, net.layer4,
            )
            self.out_channels = 2048
        elif name == "mobilenet_v3_small":
            weights = models.MobileNet_V3_Small_Weights.DEFAULT if pretrained else None
            net = models.mobilenet_v3_small(weights=weights)
            self.features = net.features
            self.out_channels = 576
        else:
            raise ValueError(f"Unsupported backbone: {name}")

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        fmap = self.features(x)
        if self.kind == "nhwc":
            fmap = fmap.permute(0, 3, 1, 2).contiguous()
        return fmap


def differentiable_fgs_geometry(landmarks_96: torch.Tensor) -> torch.Tensor:
    """Compute anatomical FGS geometric ratios directly from predicted 48 (x, y) landmarks."""
    pts = landmarks_96.view(-1, 48, 2)
    eye = pts[:, EYE_INDICES, :]
    ear = pts[:, EAR_INDICES, :]
    muz = pts[:, MUZZLE_INDICES, :]

    eye_w = (eye[:, :, 0].max(dim=1).values - eye[:, :, 0].min(dim=1).values).clamp(min=1e-4)
    eye_h = eye[:, :, 1].max(dim=1).values - eye[:, :, 1].min(dim=1).values
    ear_w = (ear[:, :, 0].max(dim=1).values - ear[:, :, 0].min(dim=1).values).clamp(min=1e-4)
    ear_h = ear[:, :, 1].max(dim=1).values - ear[:, :, 1].min(dim=1).values
    muz_w = (muz[:, :, 0].max(dim=1).values - muz[:, :, 0].min(dim=1).values).clamp(min=1e-4)
    muz_h = muz[:, :, 1].max(dim=1).values - muz[:, :, 1].min(dim=1).values

    # Key vertical eyelid apertures (6-7 and 10-11 are strongest orbital tightening indicators)
    lid_l = torch.norm(pts[:, 6, :] - pts[:, 7, :], dim=1) / eye_w
    lid_r = torch.norm(pts[:, 10, :] - pts[:, 11, :], dim=1) / eye_w
    lid_l2 = torch.norm(pts[:, 4, :] - pts[:, 5, :], dim=1) / eye_w
    lid_r2 = torch.norm(pts[:, 8, :] - pts[:, 9, :], dim=1) / eye_w

    ear_eye_dy = (eye[:, :, 1].mean(dim=1) - ear[:, :, 1].mean(dim=1)) / eye_w
    muz_eye_dy = (muz[:, :, 1].mean(dim=1) - eye[:, :, 1].mean(dim=1)) / eye_w
    ear_tip_spread = torch.norm(pts[:, 24, :] - pts[:, 29, :], dim=1) / eye_w

    return torch.stack([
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
        (lid_l - lid_r).abs(),
        ear_tip_spread,
    ], dim=1)


class SafeAdaptiveAvgPool2d(nn.Module):
    def __init__(self, output_size: Tuple[int, int]):
        super().__init__()
        self.output_size = output_size

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        oh, ow = self.output_size
        if x.device.type == "mps" and (x.shape[-2] % oh != 0 or x.shape[-1] % ow != 0):
            return F.adaptive_avg_pool2d(x.cpu(), self.output_size).to(x.device)
        return F.adaptive_avg_pool2d(x, self.output_size)


class CatPainMultiTaskNet(nn.Module):
    """Spatial backbone + CatFLW spatial 48-point head + Avg/MaxPool + FGS geometry fusion."""

    def __init__(self, backbone_name: str = "convnext_small", pretrained: bool = True, dropout: float = 0.35):
        super().__init__()
        self.backbone_name = backbone_name
        self.backbone = SpatialFeatureExtractor(backbone_name, pretrained=pretrained)
        c = self.backbone.out_channels

        # Spatial landmark head preserves (x, y) layout (mirrors catflw_model.py v2)
        self.landmark_head = nn.Sequential(
            nn.Conv2d(c, 128, kernel_size=1),
            nn.GELU(),
            SafeAdaptiveAvgPool2d((6, 6)),
            nn.Flatten(),
            nn.Linear(128 * 36, 96),
        )
        self.geo_proj = nn.Sequential(
            nn.Linear(96 + 14, 64),
            nn.LayerNorm(64),
            nn.GELU(),
        )
        self.vis_norm = nn.LayerNorm(c * 2)
        self.pain_head = nn.Sequential(
            nn.Dropout(dropout),
            nn.Linear(c * 2 + 64, 256),
            nn.LayerNorm(256),
            nn.GELU(),
            nn.Dropout(dropout * 0.5),
            nn.Linear(256, 1),
        )

    def forward(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        fmap = self.backbone(x)
        avg_f = fmap.mean(dim=(2, 3))
        max_f = fmap.amax(dim=(2, 3))
        vis = self.vis_norm(torch.cat([avg_f, max_f], dim=1))
        landmarks = torch.sigmoid(self.landmark_head(fmap))
        lm_det = landmarks.detach()
        geo = differentiable_fgs_geometry(lm_det)
        geo_feat = self.geo_proj(torch.cat([lm_det, geo], dim=1))
        logit = self.pain_head(torch.cat([vis, geo_feat], dim=1)).squeeze(-1)
        return logit, landmarks


def build_landmark_weights(device: torch.device) -> torch.Tensor:
    """2.5x weight on FGS eye and ear landmarks to sharpen facial pain zone localization."""
    w = torch.ones(48, 2, dtype=torch.float32, device=device)
    for idx in EYE_INDICES:
        w[idx, :] = 2.5
    for idx in EAR_INDICES:
        w[idx, :] = 2.0
    return (w / w.mean()).reshape(1, 96)


def pain_bce_loss(
    logits: torch.Tensor,
    targets: torch.Tensor,
    pos_weight: float = 1.6,
    gamma: float = 0.0,
    label_smoothing: float = 0.02,
) -> torch.Tensor:
    mask = targets >= 0.0
    if not mask.any():
        return logits.new_tensor(0.0)
    logits = logits[mask]
    targets = targets[mask]
    smooth_targets = targets * (1.0 - label_smoothing) + 0.5 * label_smoothing
    pw = logits.new_tensor(pos_weight)
    bce = F.binary_cross_entropy_with_logits(logits, smooth_targets, pos_weight=pw, reduction="none")
    if gamma > 0.0:
        probs = torch.sigmoid(logits)
        pt = probs * targets + (1.0 - probs) * (1.0 - targets)
        bce = ((1.0 - pt).clamp(min=1e-4) ** gamma) * bce
    return bce.mean()


def compute_binary_metrics(y_true: np.ndarray, y_prob: np.ndarray, threshold: float = 0.5) -> Dict[str, object]:
    y_true = np.asarray(y_true, dtype=int)
    y_prob = np.asarray(y_prob, dtype=float)
    y_pred = (y_prob >= threshold).astype(int)
    tp = int(((y_true == 1) & (y_pred == 1)).sum())
    tn = int(((y_true == 0) & (y_pred == 0)).sum())
    fp = int(((y_true == 0) & (y_pred == 1)).sum())
    fn = int(((y_true == 1) & (y_pred == 0)).sum())
    total = max(1, len(y_true))
    acc = (tp + tn) / total
    prec_1 = tp / max(1, tp + fp)
    rec_1 = tp / max(1, tp + fn)
    f1_1 = 2 * prec_1 * rec_1 / max(1e-9, prec_1 + rec_1)
    prec_0 = tn / max(1, tn + fn)
    rec_0 = tn / max(1, tn + fp)
    f1_0 = 2 * prec_0 * rec_0 / max(1e-9, prec_0 + rec_0)
    bal_acc = 0.5 * (rec_1 + rec_0)
    macro_f1 = 0.5 * (f1_1 + f1_0)

    order = np.argsort(-y_prob)
    y_sorted = y_true[order]
    n_pos = int((y_true == 1).sum())
    n_neg = int((y_true == 0).sum())
    roc_auc = None
    pr_auc = None
    if n_pos > 0 and n_neg > 0:
        tps = np.cumsum(y_sorted == 1)
        fps = np.cumsum(y_sorted == 0)
        tpr = np.concatenate(([0.0], tps / n_pos))
        fpr = np.concatenate(([0.0], fps / n_neg))
        roc_auc = float(np.trapezoid(tpr, fpr)) if hasattr(np, "trapezoid") else float(np.trapz(tpr, fpr))
        precisions = tps / np.maximum(1, tps + fps)
        recalls = tps / n_pos
        pr_auc = float(np.sum(np.diff(np.concatenate(([0.0], recalls))) * precisions))

    return {
        "threshold": round(float(threshold), 4),
        "samples": int(len(y_true)),
        "accuracy": round(float(acc), 5),
        "balanced_accuracy": round(float(bal_acc), 5),
        "macro_f1": round(float(macro_f1), 5),
        "pain_precision": round(float(prec_1), 5),
        "pain_recall": round(float(rec_1), 5),
        "pain_f1": round(float(f1_1), 5),
        "no_pain_precision": round(float(prec_0), 5),
        "no_pain_recall": round(float(rec_0), 5),
        "roc_auc": round(roc_auc, 5) if roc_auc is not None else None,
        "pr_auc": round(pr_auc, 5) if pr_auc is not None else None,
        "confusion_matrix": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
    }


def find_best_threshold(y_true: np.ndarray, y_prob: np.ndarray, metric: str = "accuracy") -> float:
    best_th = 0.5
    best_val = -1.0
    for th in np.linspace(0.15, 0.85, 141):
        m = compute_binary_metrics(y_true, y_prob, threshold=float(th))
        score = float(m[metric])
        key = score + 1e-4 * float(m["macro_f1"])
        if key > best_val:
            best_val = key
            best_th = float(th)
    return best_th


def resolve_device(requested: str = "auto") -> torch.device:
    if requested == "auto":
        if torch.backends.mps.is_available():
            return torch.device("mps")
        if torch.cuda.is_available():
            return torch.device("cuda")
        return torch.device("cpu")
    return torch.device(requested)


@torch.inference_mode()
def predict_probs_tta(
    model: nn.Module,
    samples: Sequence[FaceSample],
    cache: ImageByteCache,
    device: torch.device,
    image_size: int = 288,
    padding: float = 0.15,
    batch_size: int = 32,
    use_tta: bool = True,
) -> Tuple[np.ndarray, float]:
    model.eval()
    paddings = [padding, max(0.06, padding - 0.06), padding + 0.08] if use_tta else [padding]
    flips = [False, True] if use_tta else [False]
    norm = transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD)
    to_t = transforms.ToTensor()

    prob_sum = np.zeros(len(samples), dtype=np.float64)
    lm_err_sum = 0.0
    lm_count = 0
    views = 0

    for pad in paddings:
        for do_flip in flips:
            views += 1
            batch_tensors = []
            batch_indices = []
            for idx, s in enumerate(samples):
                img = cache.open_rgb(s.image_path)
                w, h = img.size
                cx1, cy1, cx2, cy2 = compute_crop_box(s.bbox, w, h, padding=pad)
                ix1, iy1, ix2, iy2 = int(math.floor(cx1)), int(math.floor(cy1)), int(math.ceil(cx2)), int(math.ceil(cy2))
                crop = img.crop((ix1, iy1, ix2, iy2)).resize((image_size, image_size), Image.Resampling.BICUBIC)
                if do_flip:
                    crop = ImageOps.mirror(crop)
                batch_tensors.append(norm(to_t(crop)))
                batch_indices.append((idx, ix1, iy1, ix2, iy2))
                if len(batch_tensors) == batch_size or idx == len(samples) - 1:
                    x = torch.stack(batch_tensors).to(device)
                    logits, lm_pred = model(x)
                    probs = torch.sigmoid(logits).cpu().numpy()
                    lm_np = lm_pred.cpu().numpy().reshape(-1, 48, 2)
                    for (bi, bx1, by1, bx2, by2), p, pred_pts in zip(batch_indices, probs, lm_np):
                        prob_sum[bi] += float(p)
                        if pad == padding and not do_flip and samples[bi].landmarks is not None:
                            cw = max(1.0, float(bx2 - bx1))
                            ch = max(1.0, float(by2 - by1))
                            gt = np.array([[(px - bx1) / cw, (py - by1) / ch] for px, py in samples[bi].landmarks], dtype=np.float32)
                            lm_err_sum += float(np.linalg.norm(pred_pts - gt, axis=1).mean())
                            lm_count += 1
                    batch_tensors.clear()
                    batch_indices.clear()

    return (prob_sum / max(1, views)), (lm_err_sum / max(1, lm_count)) if lm_count else 0.0


def stratified_image_folds(samples: Sequence[FaceSample], n_folds: int, seed: int = 42) -> List[Tuple[List[FaceSample], List[FaceSample]]]:
    by_image: Dict[int, List[FaceSample]] = defaultdict(list)
    for s in samples:
        by_image[s.image_id].append(s)
    pos_imgs = sorted([iid for iid, rows in by_image.items() if any(r.label == 1 for r in rows)])
    neg_imgs = sorted([iid for iid, rows in by_image.items() if all(r.label == 0 for r in rows)])
    rng = random.Random(seed)
    rng.shuffle(pos_imgs)
    rng.shuffle(neg_imgs)
    fold_imgs: List[set[int]] = [set() for _ in range(n_folds)]
    for idx, iid in enumerate(pos_imgs):
        fold_imgs[idx % n_folds].add(iid)
    for idx, iid in enumerate(neg_imgs):
        fold_imgs[idx % n_folds].add(iid)
    folds = []
    for k in range(n_folds):
        val_set = fold_imgs[k]
        tr = [s for s in samples if s.image_id not in val_set]
        va = [s for s in samples if s.image_id in val_set]
        folds.append((tr, va))
    return folds


def update_ema(ema_model: nn.Module, model: nn.Module, decay: float = 0.97):
    with torch.no_grad():
        for ema_p, p in zip(ema_model.parameters(), model.parameters()):
            ema_p.data.mul_(decay).add_(p.data, alpha=1.0 - decay)
        for ema_b, b in zip(ema_model.buffers(), model.buffers()):
            ema_b.copy_(b)


def train_one_model(
    train_samples: Sequence[FaceSample],
    val_samples: Sequence[FaceSample],
    extra_lm_samples: Sequence[FaceSample],
    cache: ImageByteCache,
    *,
    backbone: str = "convnext_small",
    image_size: int = 288,
    padding: float = 0.15,
    epochs: int = 12,
    batch_size: int = 24,
    lr: float = 2.5e-4,
    backbone_lr_mult: float = 0.12,
    pos_weight: float = 1.6,
    gamma: float = 0.0,
    lm_weight: float = 5.0,
    dropout: float = 0.35,
    mixup_prob: float = 0.25,
    use_sampler: bool = False,
    device: torch.device,
    seed: int = 42,
    pretrained: bool = True,
) -> Tuple[nn.Module, Dict[str, object], np.ndarray]:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    rng = random.Random(seed)

    all_train = list(train_samples) + list(extra_lm_samples)
    train_ds = CatPainDataset(all_train, cache=cache, image_size=image_size, padding=padding, train=True, seed=seed)

    if use_sampler:
        n_pos = max(1, sum(1 for s in all_train if s.label == 1))
        n_neg = max(1, sum(1 for s in all_train if s.label == 0))
        pos_w = math.sqrt(n_neg / n_pos)
        weights = [pos_w if s.label == 1 else 1.0 for s in all_train]
        sampler = WeightedRandomSampler(weights, num_samples=len(all_train), replacement=True)
        train_loader = DataLoader(train_ds, batch_size=batch_size, sampler=sampler, num_workers=0, drop_last=False)
    else:
        train_loader = DataLoader(train_ds, batch_size=batch_size, shuffle=True, num_workers=0, drop_last=False)

    model = CatPainMultiTaskNet(backbone_name=backbone, pretrained=pretrained, dropout=dropout).to(device)
    ema_model = copy.deepcopy(model).to(device)
    ema_model.eval()
    lm_w = build_landmark_weights(device)

    backbone_params = list(model.backbone.parameters())
    backbone_ids = {id(p) for p in backbone_params}
    head_params = [p for p in model.parameters() if id(p) not in backbone_ids]
    optimizer = torch.optim.AdamW(
        [
            {"params": backbone_params, "lr": lr * backbone_lr_mult},
            {"params": head_params, "lr": lr},
        ],
        weight_decay=2e-2,
    )
    warmup_epochs = min(2, max(1, epochs // 6))

    def lr_lambda(ep: int) -> float:
        if ep < warmup_epochs:
            return float(ep + 1) / float(warmup_epochs)
        progress = float(ep - warmup_epochs) / max(1.0, float(epochs - warmup_epochs))
        return 0.02 + 0.98 * 0.5 * (1.0 + math.cos(math.pi * progress))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda)

    y_val = np.array([s.label for s in val_samples], dtype=int)
    best_score = -1.0
    best_state = None
    best_probs = None
    best_epoch = 0
    history = []

    for epoch in range(1, epochs + 1):
        t0 = time.monotonic()
        model.train()
        loss_total = 0.0
        steps = 0
        for images, labels, lm_targets, lm_mask in train_loader:
            images = images.to(device)
            labels = labels.to(device)
            lm_targets = lm_targets.to(device)
            lm_mask = lm_mask.to(device)

            # Optional Mixup on labeled pain samples (masks landmark loss on mixed batch)
            did_mixup = False
            if mixup_prob > 0.0 and rng.random() < mixup_prob and (labels >= 0).all() and len(images) >= 4:
                lam = float(np.random.beta(0.3, 0.3))
                perm = torch.randperm(len(images), device=device)
                images = lam * images + (1.0 - lam) * images[perm]
                labels = lam * labels + (1.0 - lam) * labels[perm]
                did_mixup = True

            optimizer.zero_grad(set_to_none=True)
            logits, lm_pred = model(images)
            l_pain = pain_bce_loss(logits, labels, pos_weight=pos_weight, gamma=gamma)
            if (not did_mixup) and lm_mask.sum() > 0:
                per_coord = F.smooth_l1_loss(lm_pred, lm_targets, beta=0.02, reduction="none") * lm_w
                per_sample_lm = per_coord.mean(dim=1)
                l_lm = (per_sample_lm * lm_mask).sum() / lm_mask.sum()
            else:
                l_lm = logits.new_tensor(0.0)
            loss = l_pain + lm_weight * l_lm
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            optimizer.step()
            update_ema(ema_model, model, decay=0.95 if epoch <= 3 else 0.975)
            loss_total += float(loss.item())
            steps += 1
        scheduler.step()

        # Check both raw and EMA model on val; keep the better one
        raw_probs, raw_lm_err = predict_probs_tta(model, val_samples, cache, device, image_size, padding, batch_size, use_tta=False)
        ema_probs, ema_lm_err = predict_probs_tta(ema_model, val_samples, cache, device, image_size, padding, batch_size, use_tta=False)
        m_raw = compute_binary_metrics(y_val, raw_probs, threshold=0.5)
        m_ema = compute_binary_metrics(y_val, ema_probs, threshold=0.5)
        sel_raw = 0.50 * (m_raw["roc_auc"] or 0.0) + 0.30 * (m_raw["pr_auc"] or 0.0) + 0.20 * m_raw["macro_f1"]
        sel_ema = 0.50 * (m_ema["roc_auc"] or 0.0) + 0.30 * (m_ema["pr_auc"] or 0.0) + 0.20 * m_ema["macro_f1"]
        if sel_ema >= sel_raw and epoch >= 3:
            chosen_net, chosen_m, chosen_probs, chosen_lm, sel = ema_model, m_ema, ema_probs, ema_lm_err, sel_ema
            tag = "ema"
        else:
            chosen_net, chosen_m, chosen_probs, chosen_lm, sel = model, m_raw, raw_probs, raw_lm_err, sel_raw
            tag = "raw"

        dt = time.monotonic() - t0
        history.append({
            "epoch": epoch,
            "source": tag,
            "train_loss": round(loss_total / max(1, steps), 5),
            "val_acc_05": chosen_m["accuracy"],
            "val_pain_f1_05": chosen_m["pain_f1"],
            "val_roc_auc": chosen_m["roc_auc"],
            "val_pr_auc": chosen_m["pr_auc"],
            "val_lm_err": round(chosen_lm, 5),
            "sec": round(dt, 1),
        })
        print(
            f"  ep {epoch:02d}/{epochs} ({tag}) | loss={loss_total/max(1,steps):.4f} "
            f"| acc@0.5={chosen_m['accuracy']*100:.2f}% | pain_f1={chosen_m['pain_f1']*100:.2f}% "
            f"| auc={chosen_m['roc_auc']:.4f} | pr_auc={chosen_m['pr_auc']:.4f} | lm={chosen_lm:.4f} ({dt:.1f}s)",
            flush=True,
        )
        if sel > best_score:
            best_score = sel
            best_epoch = epoch
            best_state = {k: v.detach().cpu().clone() for k, v in chosen_net.state_dict().items()}
            best_probs = chosen_probs

    model.load_state_dict(best_state)
    return model, {"best_epoch": best_epoch, "best_selection_score": round(best_score, 5), "history": history}, best_probs


def main():
    parser = argparse.ArgumentParser(description="Train Cat Pain + CatFLW Multi-Task Vision Model (v2)")
    parser.add_argument("--coco", required=True, help="Path to cat pain.v1i.coco directory")
    parser.add_argument("--catflw", default="", help="Path to CatFLW dataset directory")
    parser.add_argument("--out", default="artifacts/pain-coco-v2", help="Output directory")
    parser.add_argument("--backbone", default="convnext_small", choices=["convnext_tiny", "convnext_small", "efficientnet_v2_s", "efficientnet_v2_m", "swin_t", "swin_s", "resnet50", "mobilenet_v3_small"])
    parser.add_argument("--image-size", type=int, default=288)
    parser.add_argument("--padding", type=float, default=0.15)
    parser.add_argument("--epochs", type=int, default=12)
    parser.add_argument("--batch-size", type=int, default=24)
    parser.add_argument("--lr", type=float, default=2.5e-4)
    parser.add_argument("--backbone-lr-mult", type=float, default=0.12)
    parser.add_argument("--pos-weight", type=float, default=1.6)
    parser.add_argument("--gamma", type=float, default=0.0)
    parser.add_argument("--lm-weight", type=float, default=5.0)
    parser.add_argument("--dropout", type=float, default=0.35)
    parser.add_argument("--mixup-prob", type=float, default=0.25)
    parser.add_argument("--folds", type=int, default=1, help="1=single train/valid run; >1=K-fold CV on train + ensemble on valid")
    parser.add_argument("--use-sampler", action="store_true")
    parser.add_argument("--no-tta", action="store_true")
    parser.add_argument("--device", default="auto")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    coco_dir = Path(args.coco)
    catflw_dir = Path(args.catflw) if args.catflw else None
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    device = resolve_device(args.device)
    print(f"Device: {device} | Backbone: {args.backbone} | Size: {args.image_size} | Pad: {args.padding} | Folds: {args.folds}", flush=True)

    catflw_index = load_catflw_index(catflw_dir)
    train_samples = load_coco_samples(coco_dir, "train", catflw_index)
    valid_samples = load_coco_samples(coco_dir, "valid", catflw_index)
    used_stems = {s.stem for s in train_samples} | {s.stem for s in valid_samples}
    extra_lm = load_extra_catflw_samples(catflw_index, used_stems)
    cache = ImageByteCache(train_samples + valid_samples + extra_lm)
    print(
        f"Loaded & cached train={len(train_samples)} (pain={sum(s.label==1 for s in train_samples)}), "
        f"valid={len(valid_samples)} (pain={sum(s.label==1 for s in valid_samples)}), "
        f"extra_catflw={len(extra_lm)}",
        flush=True,
    )

    y_valid = np.array([s.label for s in valid_samples], dtype=int)
    use_tta = not args.no_tta

    if args.folds <= 1:
        folds = stratified_image_folds(train_samples, n_folds=6, seed=args.seed)
        tr_sub, cal_sub = folds[0]
        model, info, _ = train_one_model(
            tr_sub, cal_sub, extra_lm, cache,
            backbone=args.backbone, image_size=args.image_size, padding=args.padding,
            epochs=args.epochs, batch_size=args.batch_size, lr=args.lr,
            backbone_lr_mult=args.backbone_lr_mult, pos_weight=args.pos_weight,
            gamma=args.gamma, lm_weight=args.lm_weight, dropout=args.dropout,
            mixup_prob=args.mixup_prob, use_sampler=args.use_sampler, device=device, seed=args.seed,
        )
        cal_probs, _ = predict_probs_tta(model, cal_sub, cache, device, args.image_size, args.padding, args.batch_size, use_tta=use_tta)
        y_cal = np.array([s.label for s in cal_sub], dtype=int)
        cal_th = find_best_threshold(y_cal, cal_probs, metric="accuracy")
        valid_probs, valid_lm_err = predict_probs_tta(model, valid_samples, cache, device, args.image_size, args.padding, args.batch_size, use_tta=use_tta)
        ckpt_path = out_dir / f"{args.backbone}_single.pt"
        torch.save({
            "schema_version": 2,
            "backbone": args.backbone,
            "image_size": args.image_size,
            "padding": args.padding,
            "dropout": args.dropout,
            "threshold": cal_th,
            "state_dict": {k: v.cpu() for k, v in model.state_dict().items()},
        }, ckpt_path)
        report = {
            "schema_version": 2,
            "mode": "single_split_with_internal_cal",
            "backbone": args.backbone,
            "image_size": args.image_size,
            "padding": args.padding,
            "use_tta": use_tta,
            "cal_threshold": cal_th,
            "internal_cal_metrics": compute_binary_metrics(y_cal, cal_probs, threshold=cal_th),
            "valid_metrics_at_0_5": compute_binary_metrics(y_valid, valid_probs, threshold=0.5),
            "valid_metrics_at_cal_threshold": compute_binary_metrics(y_valid, valid_probs, threshold=cal_th),
            "valid_landmark_error": round(valid_lm_err, 5),
            "train_info": info,
            "checkpoint": str(ckpt_path),
        }
        np.save(out_dir / f"{args.backbone}_cal_probs.npy", cal_probs)
        np.save(out_dir / f"{args.backbone}_cal_labels.npy", y_cal)
        np.save(out_dir / f"{args.backbone}_valid_probs.npy", valid_probs)
        np.save(out_dir / f"{args.backbone}_valid_labels.npy", y_valid)
    else:
        folds = stratified_image_folds(train_samples, n_folds=args.folds, seed=args.seed)
        oof_probs = np.zeros(len(train_samples), dtype=np.float64)
        idx_by_ann = {s.ann_id: i for i, s in enumerate(train_samples)}
        valid_probs_folds = []
        fold_reports = []
        checkpoints = []
        for fold_idx, (tr_fold, va_fold) in enumerate(folds):
            print(f"\n--- Fold {fold_idx + 1}/{args.folds} (train={len(tr_fold)}, oof_val={len(va_fold)}) ---", flush=True)
            model, info, _ = train_one_model(
                tr_fold, va_fold, extra_lm, cache,
                backbone=args.backbone, image_size=args.image_size, padding=args.padding,
                epochs=args.epochs, batch_size=args.batch_size, lr=args.lr,
                backbone_lr_mult=args.backbone_lr_mult, pos_weight=args.pos_weight,
                gamma=args.gamma, lm_weight=args.lm_weight, dropout=args.dropout,
                mixup_prob=args.mixup_prob, use_sampler=args.use_sampler, device=device, seed=args.seed + fold_idx * 17,
            )
            va_probs, va_lm_err = predict_probs_tta(model, va_fold, cache, device, args.image_size, args.padding, args.batch_size, use_tta=use_tta)
            for s, p in zip(va_fold, va_probs):
                oof_probs[idx_by_ann[s.ann_id]] = float(p)
            v_probs, v_lm_err = predict_probs_tta(model, valid_samples, cache, device, args.image_size, args.padding, args.batch_size, use_tta=use_tta)
            valid_probs_folds.append(v_probs)
            ckpt_path = out_dir / f"{args.backbone}_fold{fold_idx}.pt"
            torch.save({
                "schema_version": 2,
                "backbone": args.backbone,
                "fold": fold_idx,
                "image_size": args.image_size,
                "padding": args.padding,
                "dropout": args.dropout,
                "state_dict": {k: v.cpu() for k, v in model.state_dict().items()},
            }, ckpt_path)
            checkpoints.append(str(ckpt_path))
            y_va = np.array([s.label for s in va_fold], dtype=int)
            fold_reports.append({
                "fold": fold_idx,
                "best_epoch": info["best_epoch"],
                "oof_metrics_05": compute_binary_metrics(y_va, va_probs, threshold=0.5),
                "valid_metrics_05": compute_binary_metrics(y_valid, v_probs, threshold=0.5),
                "oof_lm_err": round(va_lm_err, 5),
                "valid_lm_err": round(v_lm_err, 5),
            })

        y_train = np.array([s.label for s in train_samples], dtype=int)
        oof_th = find_best_threshold(y_train, oof_probs, metric="accuracy")
        oof_th_f1 = find_best_threshold(y_train, oof_probs, metric="macro_f1")
        ens_valid_probs = np.mean(valid_probs_folds, axis=0)
        np.save(out_dir / f"{args.backbone}_oof_probs.npy", oof_probs)
        np.save(out_dir / f"{args.backbone}_train_labels.npy", y_train)
        np.save(out_dir / f"{args.backbone}_valid_probs.npy", ens_valid_probs)
        np.save(out_dir / f"{args.backbone}_valid_labels.npy", y_valid)
        report = {
            "schema_version": 2,
            "mode": f"{args.folds}_fold_cv_ensemble",
            "backbone": args.backbone,
            "image_size": args.image_size,
            "padding": args.padding,
            "use_tta": use_tta,
            "oof_threshold_accuracy": oof_th,
            "oof_threshold_macro_f1": oof_th_f1,
            "oof_metrics_at_oof_acc_th": compute_binary_metrics(y_train, oof_probs, threshold=oof_th),
            "valid_metrics_at_0_5": compute_binary_metrics(y_valid, ens_valid_probs, threshold=0.5),
            "valid_metrics_at_oof_acc_th": compute_binary_metrics(y_valid, ens_valid_probs, threshold=oof_th),
            "valid_metrics_at_oof_f1_th": compute_binary_metrics(y_valid, ens_valid_probs, threshold=oof_th_f1),
            "folds": fold_reports,
            "checkpoints": checkpoints,
        }

    report_path = out_dir / f"{args.backbone}_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print("\n=== FINAL REPORT ===", flush=True)
    print(json.dumps({k: v for k, v in report.items() if k != "train_info"}, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
