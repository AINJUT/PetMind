"""Reproducible training, 5-fold group-CV, OOF calibration, and fp16 TorchScript export for Cat Pain v3.

Strict zero-leakage scientific protocol:
- Uses exact filename-family grouping & seed-42 frozen holdout from eval_pain_v3.py / features.py
  (holdout = 406 GT boxes / 68 families is NEVER touched during training, CV, calibration, or tuning).
- Excludes cross-split near-duplicate group from possible_cross_split_duplicates.csv.
- Runs 5-fold StratifiedGroupKFold strictly grouped by filename family on dev (270 groups).
- Fuses modern vision backbones (DINOv2-Small-Reg4, ConvNeXt-Tiny-IN22k, EfficientNetV2-S-IN21k)
  with 14-d FGS anatomical geometry features from multiscale/best.pt (exact differentiable_fgs_geometry order).
- Exports compact fp16-storage / fp32-compute self-contained TorchScript .pt models (< 90 MB each)
  that run cleanly on both CUDA and CPU with zero runtime downloads, matching Workstream B's manifest.json.
"""
from __future__ import annotations

import argparse
import copy
import io
import json
import math
import os
import random
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image, ImageFilter, ImageOps
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import StratifiedGroupKFold
import timm
import torch
from torch import nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler
from torchvision import transforms

REPO_ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from eval_pain_v3 import (
    DEFAULT_CACHE_DIR,
    build_or_load_cache,
    compute_full_metrics,
    fit_platt_scaling,
    flip_fgs_geometry_14,
    sigmoid_np,
    verify_manifest_cpu_and_cuda,
)

IMAGENET_MEAN = (0.485, 0.456, 0.406)
IMAGENET_STD = (0.229, 0.224, 0.225)

BACKBONE_SPECS: Dict[str, Dict[str, object]] = {
    "dinov2_s_reg4": {
        "timm_name": "vit_small_patch14_reg4_dinov2.lvd142m",
        "input_size": 252,
        "mean": IMAGENET_MEAN,
        "std": IMAGENET_STD,
        "kind": "vit",
        "unfreeze_blocks": 4,
        "lr_backbone": 3.5e-5,
        "lr_head": 3.5e-4,
        "drop_path": 0.15,
        "batch_size": 24,
        "epochs": 12,
    },
    "dinov2_s": {
        "timm_name": "vit_small_patch14_dinov2.lvd142m",
        "input_size": 252,
        "mean": IMAGENET_MEAN,
        "std": IMAGENET_STD,
        "kind": "vit",
        "unfreeze_blocks": 4,
        "lr_backbone": 3.5e-5,
        "lr_head": 3.5e-4,
        "drop_path": 0.15,
        "batch_size": 24,
        "epochs": 12,
    },
    "convnext_tiny": {
        "timm_name": "convnext_tiny.fb_in22k_ft_in1k_384",
        "input_size": 256,
        "mean": IMAGENET_MEAN,
        "std": IMAGENET_STD,
        "kind": "conv",
        "unfreeze_stages": 2,
        "lr_backbone": 6e-5,
        "lr_head": 4e-4,
        "drop_path": 0.20,
        "batch_size": 24,
        "epochs": 12,
    },
    "effnetv2_s": {
        "timm_name": "tf_efficientnetv2_s.in21k_ft_in1k",
        "input_size": 256,
        "mean": (0.5, 0.5, 0.5),
        "std": (0.5, 0.5, 0.5),
        "kind": "conv",
        "unfreeze_stages": 2,
        "lr_backbone": 1e-4,
        "lr_head": 5e-4,
        "drop_path": 0.20,
        "batch_size": 24,
        "epochs": 12,
    },
    "eva02_tiny": {
        "timm_name": "eva02_tiny_patch14_224.mim_in22k_ft_in1k",
        "input_size": 224,
        "mean": (0.48145466, 0.4578275, 0.40821073),
        "std": (0.26862954, 0.26130258, 0.27577711),
        "kind": "vit",
        "unfreeze_blocks": 4,
        "lr_backbone": 5e-5,
        "lr_head": 4e-4,
        "drop_path": 0.10,
        "batch_size": 32,
        "epochs": 14,
    },
}


def seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


class CroppedFaceCache:
    """Pre-crops each face box once (with 16% margin for jitter) into compact RGB PIL images in RAM.

    Eliminates repeated 1024x1024 JPEG decoding on Windows so the RTX 3060 stays saturated.
    """

    def __init__(self, root: Path, items: Sequence[Dict[str, object]], max_side: int = 384, margin: float = 0.16):
        self.root = Path(root)
        self.entries: Dict[int, Tuple[Image.Image, Tuple[float, float, float, float]]] = {}
        t0 = time.time()
        by_path: Dict[str, List[Dict[str, object]]] = {}
        for item in items:
            by_path.setdefault(str(item["rel_path"]), []).append(item)
        for rel, group_items in by_path.items():
            with Image.open(self.root / rel) as raw_im:
                rgb = raw_im.convert("RGB")
                w, h = rgb.size
                for item in group_items:
                    rec_idx = int(item["rec_idx"])
                    x1, y1, x2, y2 = [float(v) for v in item["box"]]
                    bw = max(4.0, x2 - x1)
                    bh = max(4.0, y2 - y1)
                    mx = bw * margin
                    my = bh * margin
                    px1 = max(0, int(math.floor(x1 - mx)))
                    py1 = max(0, int(math.floor(y1 - my)))
                    px2 = min(w, int(math.ceil(x2 + mx)))
                    py2 = min(h, int(math.ceil(y2 + my)))
                    if px2 <= px1 + 2 or py2 <= py1 + 2:
                        px1, py1, px2, py2 = 0, 0, w, h
                    patch = rgb.crop((px1, py1, px2, py2))
                    pw, ph = patch.size
                    scale = min(1.0, float(max_side) / float(max(pw, ph)))
                    if scale < 1.0:
                        nw = max(16, int(round(pw * scale)))
                        nh = max(16, int(round(ph * scale)))
                        patch = patch.resize((nw, nh), Image.Resampling.BILINEAR)
                    else:
                        nw, nh = pw, ph
                    sx = nw / max(1.0, float(pw))
                    sy = nh / max(1.0, float(ph))
                    rel_box = (
                        (x1 - px1) * sx,
                        (y1 - py1) * sy,
                        (x2 - px1) * sx,
                        (y2 - py1) * sy,
                    )
                    self.entries[rec_idx] = (patch, rel_box)
        print(f"[cache] Pre-cropped {len(self.entries)} face patches into RAM in {time.time() - t0:.1f}s", flush=True)

    def get(self, rec_idx: int) -> Tuple[Image.Image, Tuple[float, float, float, float]]:
        return self.entries[rec_idx]


def random_jpeg_compress(img: Image.Image, rng: random.Random, q_min: int = 40, q_max: int = 85) -> Image.Image:
    buf = io.BytesIO()
    quality = rng.randint(q_min, q_max)
    img.save(buf, format="JPEG", quality=quality)
    buf.seek(0)
    with Image.open(buf) as decoded:
        decoded.load()
        return decoded.convert("RGB")


class PainCropDataset(Dataset):
    """Dataset serving pre-cropped SSD/GT patches + 14-d FGS geometry with realistic mobile & flip-synced augs."""

    def __init__(
        self,
        items: Sequence[Dict[str, object]],
        face_cache: CroppedFaceCache,
        input_size: int = 224,
        mean: Sequence[float] = IMAGENET_MEAN,
        std: Sequence[float] = IMAGENET_STD,
        train: bool = False,
        seed: int = 42,
    ):
        self.items = list(items)
        self.face_cache = face_cache
        self.input_size = int(input_size)
        self.train = bool(train)
        self.rng = random.Random(seed)
        self.to_tensor = transforms.ToTensor()
        self.normalize = transforms.Normalize(mean=tuple(mean), std=tuple(std))

    def __len__(self) -> int:
        return len(self.items)

    def __getitem__(self, idx: int):
        item = self.items[idx]
        patch, rel_box = self.face_cache.get(int(item["rec_idx"]))
        w, h = patch.size
        x1, y1, x2, y2 = rel_box
        geom = np.array(item["geom"], dtype=np.float32, copy=True)

        if self.train:
            if self.rng.random() < 0.75:
                bw = max(4.0, x2 - x1)
                bh = max(4.0, y2 - y1)
                cx = 0.5 * (x1 + x2) + self.rng.uniform(-0.07, 0.07) * bw
                cy = 0.5 * (y1 + y2) + self.rng.uniform(-0.07, 0.07) * bh
                sw = bw * self.rng.uniform(0.90, 1.14)
                sh = bh * self.rng.uniform(0.90, 1.14)
                nx1 = max(0.0, cx - 0.5 * sw)
                ny1 = max(0.0, cy - 0.5 * sh)
                nx2 = min(float(w), cx + 0.5 * sw)
                ny2 = min(float(h), cy + 0.5 * sh)
                if nx2 - nx1 >= 8.0 and ny2 - ny1 >= 8.0:
                    x1, y1, x2, y2 = nx1, ny1, nx2, ny2

        ix1, iy1 = max(0, int(math.floor(x1))), max(0, int(math.floor(y1)))
        ix2, iy2 = min(w, int(math.ceil(x2))), min(h, int(math.ceil(y2)))
        if ix2 <= ix1 + 2 or iy2 <= iy1 + 2:
            ix1, iy1, ix2, iy2 = 0, 0, w, h
        crop = patch.crop((ix1, iy1, ix2, iy2))
        crop = crop.resize((self.input_size, self.input_size), Image.Resampling.BILINEAR)

        if self.train:
            # Realistic mobile JPEG compression (Q40..85)
            if self.rng.random() < 0.40:
                crop = random_jpeg_compress(crop, self.rng, 40, 85)
            # Horizontal flip synced with exact 14-d FGS geometry flip
            if self.rng.random() < 0.5:
                crop = ImageOps.mirror(crop)
                geom = flip_fgs_geometry_14(geom)
            # Mild head-roll rotation
            if self.rng.random() < 0.35:
                angle = self.rng.uniform(-10.0, 10.0)
                crop = crop.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=(128, 128, 128))
            # Return [0, 1] tensor; fast GPU-batched color/lighting/erasing + normalize runs on GPU
            tensor = self.to_tensor(crop)
        else:
            tensor = self.normalize(self.to_tensor(crop))

        label = float(item["label"])
        sample_weight = float(item.get("sample_weight", 1.0))
        return (
            tensor,
            torch.from_numpy(geom),
            torch.tensor(label, dtype=torch.float32),
            torch.tensor(sample_weight, dtype=torch.float32),
        )


def gpu_batch_augment_and_normalize(
    imgs: torch.Tensor,
    mean_t: torch.Tensor,
    std_t: torch.Tensor,
) -> torch.Tensor:
    """Fast GPU-batched brightness/contrast/saturation/grayscale/noise/erasing + normalization."""
    b, _, h, w = imgs.shape
    x = imgs
    # Brightness & contrast jitter (p=0.8)
    bright = 1.0 + (torch.rand(b, 1, 1, 1, device=x.device) * 0.44 - 0.22)
    contrast = 1.0 + (torch.rand(b, 1, 1, 1, device=x.device) * 0.44 - 0.22)
    mean_img = x.mean(dim=(2, 3), keepdim=True)
    x = ((x - mean_img) * contrast + mean_img) * bright
    # Saturation jitter + occasional grayscale (p=0.05)
    luma = (x * torch.tensor([0.299, 0.587, 0.114], device=x.device).view(1, 3, 1, 1)).sum(dim=1, keepdim=True)
    sat = 1.0 + (torch.rand(b, 1, 1, 1, device=x.device) * 0.36 - 0.18)
    gray_mask = (torch.rand(b, 1, 1, 1, device=x.device) < 0.05).to(x.dtype)
    sat = sat * (1.0 - gray_mask)
    x = luma + (x - luma) * sat
    # Mild sensor noise (p=0.15)
    noise_mask = (torch.rand(b, 1, 1, 1, device=x.device) < 0.15).to(x.dtype)
    x = (x + torch.randn_like(x) * 0.025 * noise_mask).clamp(0.0, 1.0)
    # Normalize
    x = (x - mean_t) / std_t
    # Random erasing on ~15% of batch samples
    for i in range(b):
        if torch.rand(1, device=x.device).item() < 0.15:
            eh = int(h * (0.08 + 0.14 * torch.rand(1, device=x.device).item()))
            ew = int(w * (0.08 + 0.14 * torch.rand(1, device=x.device).item()))
            top = int(torch.randint(0, max(1, h - eh), (1,)).item())
            left = int(torch.randint(0, max(1, w - ew), (1,)).item())
            x[i, :, top : top + eh, left : left + ew] = 0.0
    return x


class PainV3Net(nn.Module):
    """Vision backbone + 14-d FGS anatomical geometry fusion head returning (B, 1) raw logit."""

    def __init__(
        self,
        arch_key: str,
        pretrained: bool = True,
        uses_geom: bool = True,
        dropout: float = 0.35,
        geom_mean: Optional[np.ndarray] = None,
        geom_std: Optional[np.ndarray] = None,
    ):
        super().__init__()
        if arch_key not in BACKBONE_SPECS:
            raise ValueError(f"Unknown arch_key: {arch_key}")
        spec = BACKBONE_SPECS[arch_key]
        self.arch_key = arch_key
        self.kind = str(spec["kind"])
        self.input_size = int(spec["input_size"])
        self.uses_geom = bool(uses_geom)

        # Disable fused attention for 100% clean TorchScript CPU/CUDA tracing on ViTs
        if hasattr(timm, "layers") and hasattr(timm.layers, "set_fused_attn"):
            timm.layers.set_fused_attn(False)

        create_kwargs = dict(
            pretrained=pretrained,
            num_classes=0,
            drop_path_rate=float(spec["drop_path"]),
        )
        if self.kind == "vit":
            create_kwargs["img_size"] = self.input_size
        self.backbone = timm.create_model(str(spec["timm_name"]), **create_kwargs)

        # Infer visual feature dimension via dummy pass
        with torch.no_grad():
            dummy = torch.zeros(1, 3, self.input_size, self.input_size)
            vfeat = self._extract_visual(dummy)
            vis_dim = int(vfeat.shape[1])

        self.vis_norm = nn.LayerNorm(vis_dim)
        self.register_buffer(
            "geom_mean",
            torch.zeros(14, dtype=torch.float32) if geom_mean is None else torch.as_tensor(geom_mean, dtype=torch.float32),
        )
        self.register_buffer(
            "geom_std",
            torch.ones(14, dtype=torch.float32) if geom_std is None else torch.as_tensor(geom_std, dtype=torch.float32).clamp_min(1e-3),
        )

        if self.uses_geom:
            self.geom_mlp = nn.Sequential(
                nn.Linear(14, 64),
                nn.LayerNorm(64),
                nn.GELU(),
                nn.Dropout(0.20),
                nn.Linear(64, 64),
                nn.LayerNorm(64),
                nn.GELU(),
            )
            head_in = vis_dim + 64
        else:
            self.geom_mlp = None
            head_in = vis_dim

        self.head = nn.Sequential(
            nn.Dropout(dropout),
            nn.Linear(head_in, 256),
            nn.LayerNorm(256),
            nn.GELU(),
            nn.Dropout(dropout * 0.5),
            nn.Linear(256, 1),
        )

        self.geom_dropout_p = 0.15
        self.geom_noise_std = 0.05
        self._apply_freeze_policy(spec)

    def _apply_freeze_policy(self, spec: Dict[str, object]) -> None:
        for p in self.backbone.parameters():
            p.requires_grad = False
        if self.kind == "vit":
            n_unfreeze = int(spec.get("unfreeze_blocks", 4))
            blocks = list(self.backbone.blocks)
            for blk in blocks[-n_unfreeze:]:
                for p in blk.parameters():
                    p.requires_grad = True
            for attr in ("norm", "fc_norm"):
                mod = getattr(self.backbone, attr, None)
                if mod is not None:
                    for p in mod.parameters():
                        p.requires_grad = True
        else:
            n_stages = int(spec.get("unfreeze_stages", 2))
            if hasattr(self.backbone, "stages"):
                stages = list(self.backbone.stages)
                for st in stages[-n_stages:]:
                    for p in st.parameters():
                        p.requires_grad = True
                for attr in ("norm_pre", "head"):
                    mod = getattr(self.backbone, attr, None)
                    if mod is not None:
                        for p in mod.parameters():
                            p.requires_grad = True
            elif hasattr(self.backbone, "blocks"):
                blocks = list(self.backbone.blocks)
                for blk in blocks[-n_stages:]:
                    for p in blk.parameters():
                        p.requires_grad = True
                for attr in ("conv_head", "bn2"):
                    mod = getattr(self.backbone, attr, None)
                    if mod is not None:
                        for p in mod.parameters():
                            p.requires_grad = True
            else:
                for p in self.backbone.parameters():
                    p.requires_grad = True

    def _extract_visual(self, x: torch.Tensor) -> torch.Tensor:
        feats = self.backbone.forward_features(x)
        if self.kind == "vit":
            # tokens: (B, 1 + num_reg + N_patches, C)
            num_prefix = int(getattr(self.backbone, "num_prefix_tokens", 1))
            cls_tok = feats[:, 0, :]
            patch_toks = feats[:, num_prefix:, :]
            mean_tok = patch_toks.mean(dim=1)
            max_tok = patch_toks.amax(dim=1)
            return torch.cat([cls_tok, mean_tok, max_tok], dim=1)
        # Conv spatial map (B, C, H, W)
        avg_f = feats.mean(dim=(2, 3))
        max_f = feats.amax(dim=(2, 3))
        return torch.cat([avg_f, max_f], dim=1)

    def forward(self, x: torch.Tensor, geom: Optional[torch.Tensor] = None) -> torch.Tensor:
        vis = self.vis_norm(self._extract_visual(x))
        if self.uses_geom:
            if geom is None:
                raise ValueError("geom tensor required when uses_geom=True")
            g = ((geom - self.geom_mean) / self.geom_std).clamp(-5.0, 5.0)
            if self.training:
                if self.geom_noise_std > 0:
                    g = g + torch.randn_like(g) * self.geom_noise_std
                if self.geom_dropout_p > 0:
                    keep = (torch.rand(g.shape[0], 1, device=g.device) >= self.geom_dropout_p).to(g.dtype)
                    g = g * keep
            g_feat = self.geom_mlp(g)
            fused = torch.cat([vis, g_feat], dim=1)
        else:
            fused = vis
        return self.head(fused)  # (B, 1) float32


class Fp16StorageLinear(nn.Module):
    """Stores linear weight in float16 (~50% disk size) while computing natively in input float32."""

    def __init__(self, linear: nn.Linear):
        super().__init__()
        self.register_buffer("weight_fp16", linear.weight.detach().to(torch.float16))
        if linear.bias is not None:
            self.register_buffer("bias_fp32", linear.bias.detach().to(torch.float32))
        else:
            self.bias_fp32 = None

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        w = self.weight_fp16.to(x.dtype)
        b = self.bias_fp32.to(x.dtype) if self.bias_fp32 is not None else None
        return F.linear(x, w, b)


class Fp16StorageConv2d(nn.Module):
    """Stores Conv2d weight in float16 (~50% disk size) while computing natively in input float32."""

    def __init__(self, conv: nn.Conv2d):
        super().__init__()
        self.stride = conv.stride
        self.padding = conv.padding
        self.dilation = conv.dilation
        self.groups = conv.groups
        self.register_buffer("weight_fp16", conv.weight.detach().to(torch.float16))
        if conv.bias is not None:
            self.register_buffer("bias_fp32", conv.bias.detach().to(torch.float32))
        else:
            self.bias_fp32 = None

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        w = self.weight_fp16.to(x.dtype)
        b = self.bias_fp32.to(x.dtype) if self.bias_fp32 is not None else None
        return F.conv2d(x, w, b, self.stride, self.padding, self.dilation, self.groups)


def convert_to_fp16_storage(module: nn.Module) -> nn.Module:
    """Recursively replace exact nn.Linear and nn.Conv2d with fp16-storage / fp32-compute equivalents."""
    for name, child in list(module.named_children()):
        if type(child) is nn.Linear:
            setattr(module, name, Fp16StorageLinear(child))
        elif type(child) is nn.Conv2d and child.padding_mode == "zeros":
            setattr(module, name, Fp16StorageConv2d(child))
        else:
            convert_to_fp16_storage(child)
    return module


class ExportWrapperGeom(nn.Module):
    def __init__(self, net: PainV3Net):
        super().__init__()
        self.net = net

    def forward(self, img: torch.Tensor, geom: torch.Tensor) -> torch.Tensor:
        return self.net(img.float(), geom.float()).float()


class ExportWrapperImgOnly(nn.Module):
    def __init__(self, net: PainV3Net):
        super().__init__()
        self.net = net

    def forward(self, img: torch.Tensor) -> torch.Tensor:
        return self.net(img.float()).float()


def export_fp16_torchscript(model: PainV3Net, out_path: Path) -> float:
    """Export PainV3Net as self-contained fp16-storage TorchScript .pt verified on CPU & CUDA."""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    export_net = copy.deepcopy(model).cpu().eval()
    convert_to_fp16_storage(export_net)
    wrapper: nn.Module = ExportWrapperGeom(export_net) if export_net.uses_geom else ExportWrapperImgOnly(export_net)
    wrapper.eval()

    sz = export_net.input_size
    dummy_img = torch.zeros(1, 3, sz, sz, dtype=torch.float32)
    dummy_geom = torch.zeros(1, 14, dtype=torch.float32)

    with torch.inference_mode():
        if export_net.uses_geom:
            traced = torch.jit.trace(wrapper, (dummy_img, dummy_geom), check_trace=False)
            ref = model.cpu().eval()(dummy_img, dummy_geom).numpy()
            got = traced(dummy_img, dummy_geom).numpy()
        else:
            traced = torch.jit.trace(wrapper, (dummy_img,), check_trace=False)
            ref = model.cpu().eval()(dummy_img).numpy()
            got = traced(dummy_img).numpy()
        diff = float(np.max(np.abs(ref - got)))
        if diff > 5e-2 or not np.isfinite(got).all():
            raise RuntimeError(f"Export numerical drift too large: {diff}")

    tmp = out_path.with_suffix(".pt.tmp")
    traced.save(str(tmp))
    tmp.replace(out_path)
    size_mb = out_path.stat().st_size / (1024 * 1024)
    if size_mb >= 90.0:
        raise RuntimeError(f"Exported TorchScript {out_path.name} is {size_mb:.2f} MB (>= 90 MB limit!)")
    print(f"[export] Saved {out_path.name} ({size_mb:.2f} MB, fp16-storage drift={diff:.5f})", flush=True)
    return size_mb


class ModelEMA:
    def __init__(self, model: nn.Module, decay: float = 0.992):
        self.ema = copy.deepcopy(model).eval()
        self.decay = float(decay)
        for p in self.ema.parameters():
            p.requires_grad_(False)

    @torch.no_grad()
    def update(self, model: nn.Module) -> None:
        d = self.decay
        msd = model.state_dict()
        for k, v in self.ema.state_dict().items():
            if v.dtype.is_floating_point:
                v.mul_(d).add_(msd[k].detach(), alpha=1.0 - d)
            else:
                v.copy_(msd[k])


def focal_bce_loss(
    logits: torch.Tensor,
    targets: torch.Tensor,
    sample_weights: torch.Tensor,
    pos_weight: float = 2.0,
    gamma: float = 1.0,
    label_smoothing: float = 0.03,
) -> torch.Tensor:
    logits = logits.reshape(-1)
    targets = targets.reshape(-1)
    smooth_t = targets * (1.0 - label_smoothing) + 0.5 * label_smoothing
    pw = logits.new_tensor(pos_weight)
    bce = F.binary_cross_entropy_with_logits(logits, smooth_t, pos_weight=pw, reduction="none")
    if gamma > 0.0:
        probs = torch.sigmoid(logits)
        pt = probs * targets + (1.0 - probs) * (1.0 - targets)
        bce = ((1.0 - pt).clamp_min(1e-4) ** gamma) * bce
    w = sample_weights.reshape(-1)
    return (bce * w).sum() / w.sum().clamp_min(1e-6)


def prebuild_val_tensors(
    items: Sequence[Dict[str, object]],
    face_cache: CroppedFaceCache,
    input_size: int,
    mean: Sequence[float],
    std: Sequence[float],
) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
    """Pre-compute validation image and geom tensors once per fold (eliminates repeated PIL work)."""
    ds = PainCropDataset(items, face_cache, input_size=input_size, mean=mean, std=std, train=False)
    imgs, geoms, geoms_f = [], [], []
    for i in range(len(ds)):
        t, g, _, _ = ds[i]
        imgs.append(t)
        geoms.append(g)
        geoms_f.append(torch.from_numpy(flip_fgs_geometry_14(g.numpy())))
    return torch.stack(imgs), torch.stack(geoms), torch.stack(geoms_f)


@torch.inference_mode()
def predict_prebuilt_logits_tta(
    model: PainV3Net,
    val_imgs: torch.Tensor,
    val_geoms: torch.Tensor,
    val_geoms_f: torch.Tensor,
    device: torch.device,
    batch_size: int = 64,
    tta_flip: bool = True,
) -> np.ndarray:
    model.eval()
    out = []
    use_amp = device.type == "cuda"
    n = val_imgs.shape[0]
    for start in range(0, n, batch_size):
        imgs = val_imgs[start : start + batch_size].to(device, non_blocking=True)
        g = val_geoms[start : start + batch_size].to(device, non_blocking=True)
        with torch.amp.autocast("cuda", dtype=torch.float16, enabled=use_amp):
            logits = model(imgs, g) if model.uses_geom else model(imgs)
            if tta_flip:
                imgs_f = torch.flip(imgs, dims=[-1])
                if model.uses_geom:
                    gf = val_geoms_f[start : start + batch_size].to(device, non_blocking=True)
                    logits_f = model(imgs_f, gf)
                else:
                    logits_f = model(imgs_f)
                logits = 0.5 * (logits + logits_f)
        out.append(logits.reshape(-1).float().cpu().numpy())
    return np.concatenate(out) if out else np.zeros((0,), dtype=np.float32)


def build_dev_items(
    cache: Dict[str, object],
    noise_weights: Optional[Dict[int, float]] = None,
) -> List[Dict[str, object]]:
    """Build training/CV items from dev split (SSD box when matched, else GT box)."""
    coco = cache["coco"]
    records = coco["records"]
    dev_mask = coco["dev_mask"]
    ssd_has_match = cache["ssd_has_match"]
    ssd_boxes = cache["ssd_matched_boxes"]
    ssd_geom = cache["ssd_geom"]
    gt_geom = cache["gt_geom"]

    items = []
    for idx in np.flatnonzero(dev_mask):
        r = records[idx]
        if ssd_has_match[idx]:
            box = ssd_boxes[idx].tolist()
            geom = ssd_geom[idx]
            is_ssd = True
        else:
            box = r["gt_box"]
            geom = gt_geom[idx]
            is_ssd = False
        items.append(
            {
                "rec_idx": int(idx),
                "rel_path": r["rel_path"],
                "box": box,
                "geom": geom,
                "label": int(r["label"]),
                "group": r["group"],
                "is_ssd": is_ssd,
                "sample_weight": float(noise_weights.get(int(idx), 1.0)) if noise_weights else 1.0,
            }
        )
    return items


def make_balanced_sampler(train_items: Sequence[Dict[str, object]], target_pos_frac: float = 0.34) -> WeightedRandomSampler:
    """Group-moderated + class-balanced sampler preventing large families from dominating."""
    group_counts = Counter(item["group"] for item in train_items)
    raw_w = np.array(
        [(group_counts[item["group"]] ** -0.5) * float(item.get("sample_weight", 1.0)) for item in train_items],
        dtype=np.float64,
    )
    y = np.array([item["label"] for item in train_items], dtype=int)
    pos = y == 1
    neg = y == 0
    if pos.any() and neg.any():
        raw_w[pos] *= target_pos_frac / max(1e-9, raw_w[pos].sum())
        raw_w[neg] *= (1.0 - target_pos_frac) / max(1e-9, raw_w[neg].sum())
    return WeightedRandomSampler(
        weights=torch.from_numpy(raw_w),
        num_samples=len(train_items),
        replacement=True,
    )


def train_one_split(
    arch_key: str,
    train_items: Sequence[Dict[str, object]],
    val_items: Optional[Sequence[Dict[str, object]]],
    face_cache: CroppedFaceCache,
    device: torch.device,
    *,
    uses_geom: bool = True,
    epochs: Optional[int] = None,
    seed: int = 42,
    pos_weight: float = 1.6,
    gamma: float = 1.0,
    label_smoothing: float = 0.03,
    ema_decay: float = 0.99,
) -> Dict[str, object]:
    seed_everything(seed)
    spec = BACKBONE_SPECS[arch_key]
    total_epochs = int(epochs if epochs is not None else spec["epochs"])
    batch_size = int(spec["batch_size"])
    input_size = int(spec["input_size"])

    train_geoms = np.stack([item["geom"] for item in train_items], axis=0)
    geom_mean = train_geoms.mean(axis=0).astype(np.float32)
    geom_std = np.clip(train_geoms.std(axis=0), 1e-3, None).astype(np.float32)

    model = PainV3Net(
        arch_key=arch_key,
        pretrained=True,
        uses_geom=uses_geom,
        dropout=0.35,
        geom_mean=geom_mean,
        geom_std=geom_std,
    ).to(device)

    backbone_params = [p for n, p in model.named_parameters() if p.requires_grad and n.startswith("backbone.")]
    head_params = [p for n, p in model.named_parameters() if p.requires_grad and not n.startswith("backbone.")]
    optimizer = torch.optim.AdamW(
        [
            {"params": backbone_params, "lr": float(spec["lr_backbone"]), "weight_decay": 0.05},
            {"params": head_params, "lr": float(spec["lr_head"]), "weight_decay": 0.02},
        ]
    )

    train_ds = PainCropDataset(
        train_items,
        face_cache,
        input_size=input_size,
        mean=spec["mean"],
        std=spec["std"],
        train=True,
        seed=seed,
    )
    sampler = make_balanced_sampler(train_items, target_pos_frac=0.34)
    train_loader = DataLoader(train_ds, batch_size=batch_size, sampler=sampler, num_workers=0, drop_last=False, pin_memory=(device.type == "cuda"))

    val_imgs = val_geoms = val_geoms_f = None
    if val_items is not None:
        val_imgs, val_geoms, val_geoms_f = prebuild_val_tensors(
            val_items, face_cache, input_size=input_size, mean=spec["mean"], std=spec["std"]
        )

    steps_per_epoch = max(1, len(train_loader))
    total_steps = total_epochs * steps_per_epoch
    warmup_steps = min(steps_per_epoch * 2, max(1, total_steps // 6))

    def lr_lambda(step: int) -> float:
        if step < warmup_steps:
            return float(step + 1) / float(max(1, warmup_steps))
        prog = float(step - warmup_steps) / float(max(1, total_steps - warmup_steps))
        return 0.05 + 0.95 * 0.5 * (1.0 + math.cos(math.pi * min(1.0, prog)))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda)
    use_amp = device.type == "cuda"
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)
    ema = ModelEMA(model, decay=ema_decay)

    best_score = -1.0
    best_epoch = total_epochs
    best_state = None
    best_val_logits = None
    history = []

    val_y = np.array([item["label"] for item in val_items], dtype=int) if val_items else None
    mean_t = torch.tensor(spec["mean"], dtype=torch.float32, device=device).view(1, 3, 1, 1)
    std_t = torch.tensor(spec["std"], dtype=torch.float32, device=device).view(1, 3, 1, 1)

    for ep in range(1, total_epochs + 1):
        model.train()
        loss_sum = 0.0
        n_batches = 0
        for imgs, geoms, labels, sw in train_loader:
            imgs = gpu_batch_augment_and_normalize(imgs.to(device, non_blocking=True), mean_t, std_t)
            geoms = geoms.to(device, non_blocking=True)
            labels = labels.to(device, non_blocking=True)
            sw = sw.to(device, non_blocking=True)

            optimizer.zero_grad(set_to_none=True)
            with torch.amp.autocast("cuda", dtype=torch.float16, enabled=use_amp):
                logits = model(imgs, geoms) if uses_geom else model(imgs)
                loss = focal_bce_loss(
                    logits, labels, sw, pos_weight=pos_weight, gamma=gamma, label_smoothing=label_smoothing
                )
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(optimizer)
            scaler.update()
            scheduler.step()
            ema.update(model)

            loss_sum += float(loss.item())
            n_batches += 1

        avg_loss = loss_sum / max(1, n_batches)

        if val_items is not None and val_y is not None and val_imgs is not None:
            logits_live = predict_prebuilt_logits_tta(model, val_imgs, val_geoms, val_geoms_f, device, batch_size=64, tta_flip=True)
            logits_ema = predict_prebuilt_logits_tta(ema.ema, val_imgs, val_geoms, val_geoms_f, device, batch_size=64, tta_flip=True)

            p_live = sigmoid_np(logits_live)
            p_ema = sigmoid_np(logits_ema)
            auc_live = roc_auc_score(val_y, p_live)
            pr_live = average_precision_score(val_y, p_live)
            sc_live = 0.5 * auc_live + 0.5 * pr_live

            auc_ema = roc_auc_score(val_y, p_ema)
            pr_ema = average_precision_score(val_y, p_ema)
            sc_ema = 0.5 * auc_ema + 0.5 * pr_ema

            use_ema_cur = sc_ema >= sc_live
            cur_score = sc_ema if use_ema_cur else sc_live
            cur_auc = auc_ema if use_ema_cur else auc_live
            cur_pr = pr_ema if use_ema_cur else pr_live
            cur_logits = logits_ema if use_ema_cur else logits_live

            history.append(
                {
                    "epoch": ep,
                    "train_loss": round(avg_loss, 5),
                    "val_roc_auc": round(float(cur_auc), 5),
                    "val_pr_auc": round(float(cur_pr), 5),
                    "val_score": round(float(cur_score), 5),
                    "used_ema": bool(use_ema_cur),
                }
            )
            if cur_score > best_score:
                best_score = float(cur_score)
                best_epoch = ep
                best_val_logits = cur_logits.copy()
                src = ema.ema if use_ema_cur else model
                best_state = {k: v.detach().cpu().clone() for k, v in src.state_dict().items()}
        else:
            history.append({"epoch": ep, "train_loss": round(avg_loss, 5)})

    if val_items is None:
        best_state = {k: v.detach().cpu().clone() for k, v in ema.ema.state_dict().items()}

    model.load_state_dict(best_state)
    model.eval()
    return {
        "model": model,
        "best_epoch": int(best_epoch),
        "best_score": float(best_score),
        "val_logits": best_val_logits,
        "history": history,
    }


def run_5fold_cv(
    arch_key: str,
    dev_items: Sequence[Dict[str, object]],
    face_cache: CroppedFaceCache,
    device: torch.device,
    *,
    uses_geom: bool = True,
    n_folds: int = 5,
    seed: int = 42,
    epochs: Optional[int] = None,
) -> Dict[str, object]:
    """Run leak-free 5-fold StratifiedGroupKFold on dev items and return OOF logits & summary."""
    t0 = time.time()
    y_dev = np.array([item["label"] for item in dev_items], dtype=int)
    g_dev = np.array([item["group"] for item in dev_items])
    sgkf = StratifiedGroupKFold(n_splits=n_folds, shuffle=True, random_state=seed)

    oof_logits = np.zeros(len(dev_items), dtype=np.float32)
    fold_metrics = []
    best_epochs = []

    print(f"\n=== 5-Fold StratifiedGroupKFold: {arch_key} (uses_geom={uses_geom}, n_dev={len(dev_items)}) ===", flush=True)
    for fold_idx, (tr_idx, va_idx) in enumerate(sgkf.split(np.zeros(len(dev_items)), y_dev, g_dev)):
        tr_groups = set(g_dev[tr_idx])
        va_groups = set(g_dev[va_idx])
        assert len(tr_groups & va_groups) == 0, "CRITICAL: group leakage between train and val fold!"

        tr_items = [dev_items[i] for i in tr_idx]
        va_items = [dev_items[i] for i in va_idx]
        ft0 = time.time()
        res = train_one_split(
            arch_key=arch_key,
            train_items=tr_items,
            val_items=va_items,
            face_cache=face_cache,
            device=device,
            uses_geom=uses_geom,
            epochs=epochs,
            seed=seed + fold_idx * 17,
        )
        oof_logits[va_idx] = res["val_logits"]
        best_epochs.append(res["best_epoch"])

        p_va = sigmoid_np(res["val_logits"])
        f_auc = float(roc_auc_score(y_dev[va_idx], p_va))
        f_pr = float(average_precision_score(y_dev[va_idx], p_va))
        fold_metrics.append(
            {
                "fold": fold_idx,
                "n_val": int(len(va_idx)),
                "n_val_pain": int(y_dev[va_idx].sum()),
                "best_epoch": int(res["best_epoch"]),
                "val_roc_auc": round(f_auc, 5),
                "val_pr_auc": round(f_pr, 5),
                "seconds": round(time.time() - ft0, 1),
            }
        )
        print(
            f"  [{arch_key}] fold {fold_idx + 1}/{n_folds}: best_ep={res['best_epoch']:2d} | "
            f"ROC-AUC={f_auc:.4f} | PR-AUC={f_pr:.4f} ({time.time() - ft0:.1f}s)",
            flush=True,
        )
        del res["model"]
        if device.type == "cuda":
            torch.cuda.empty_cache()

    a, b = fit_platt_scaling(oof_logits, y_dev)
    oof_probs = sigmoid_np(a * oof_logits + b)
    best_th, _ = tune_decision_threshold(y_dev, oof_probs)
    oof_summary = compute_full_metrics(y_dev, oof_probs, threshold=best_th, groups=g_dev, n_bootstrap=500)
    median_ep = int(round(float(np.median(best_epochs))))
    print(
        f"==> [{arch_key}] OOF (n={len(dev_items)}): ROC-AUC={oof_summary['roc_auc']:.4f} | "
        f"PR-AUC={oof_summary['pr_auc']:.4f} | BalAcc={oof_summary['balanced_accuracy']:.4f} | "
        f"PainF1={oof_summary['pain_f1']:.4f} | Brier={oof_summary['brier']:.4f} | "
        f"median_ep={median_ep} ({time.time() - t0:.1f}s)",
        flush=True,
    )
    return {
        "arch_key": arch_key,
        "uses_geom": uses_geom,
        "oof_logits": oof_logits,
        "platt": {"a": a, "b": b},
        "oof_summary": oof_summary,
        "fold_metrics": fold_metrics,
        "best_epochs": best_epochs,
        "median_best_epoch": median_ep,
    }


def tune_decision_threshold(y_true: np.ndarray, probs: np.ndarray) -> Tuple[float, Dict[str, float]]:
    """Select balanced & high-F1 decision threshold strictly on OOF probabilities."""
    best_th = 0.5
    best_obj = -1.0
    best_stats = {}
    for th in np.linspace(0.15, 0.75, 121):
        pred = (probs >= th).astype(int)
        tp = int(((y_true == 1) & (pred == 1)).sum())
        tn = int(((y_true == 0) & (pred == 0)).sum())
        fp = int(((y_true == 0) & (pred == 1)).sum())
        fn = int(((y_true == 1) & (pred == 0)).sum())
        rec1 = tp / max(1, tp + fn)
        rec0 = tn / max(1, tn + fp)
        prec1 = tp / max(1, tp + fp)
        f1 = 2 * prec1 * rec1 / max(1e-9, prec1 + rec1)
        bal = 0.5 * (rec1 + rec0)
        acc = (tp + tn) / max(1, len(y_true))
        # Balanced objective: reward both balanced accuracy (clinical sensitivity + specificity) and pain F1
        obj = 0.55 * bal + 0.45 * f1
        if obj > best_obj:
            best_obj = obj
            best_th = float(th)
            best_stats = {"balanced_accuracy": bal, "pain_f1": f1, "accuracy": acc, "pain_recall": rec1, "pain_precision": prec1}
    return best_th, best_stats


def optimize_ensemble_weights_oof(
    oof_dict: Dict[str, np.ndarray],
    y_dev: np.ndarray,
) -> Tuple[Dict[str, float], np.ndarray]:
    """Grid-search simplex weights over raw OOF logits maximizing 0.5*ROC-AUC + 0.5*PR-AUC."""
    names = list(oof_dict.keys())
    mats = [np.asarray(oof_dict[k], dtype=np.float64) for k in names]
    n = len(names)
    if n == 1:
        return {names[0]: 1.0}, mats[0]

    best_w = [1.0 / n] * n
    best_score = -1.0
    steps = 20

    def dfs(depth: int, rem: int, cur: List[int]) -> None:
        nonlocal best_w, best_score
        if depth == n - 1:
            ws = [c / steps for c in cur] + [rem / steps]
            blend = sum(w * m for w, m in zip(ws, mats))
            auc = roc_auc_score(y_dev, blend)
            pr = average_precision_score(y_dev, blend)
            sc = 0.5 * auc + 0.5 * pr
            if sc > best_score:
                best_score = float(sc)
                best_w = ws
            return
        for s in range(rem + 1):
            dfs(depth + 1, rem - s, cur + [s])

    dfs(0, steps, [])
    weight_map = {name: round(float(w), 4) for name, w in zip(names, best_w) if w > 0}
    total = sum(weight_map.values())
    weight_map = {k: round(v / total, 4) for k, v in weight_map.items()}
    blend_logits = sum(weight_map[k] * np.asarray(oof_dict[k], dtype=np.float64) for k in weight_map)
    return weight_map, blend_logits


def tune_risk_and_abstain_oof(
    y_dev: np.ndarray,
    oof_probs: np.ndarray,
    per_model_oof_probs: np.ndarray,
    decision_th: float,
) -> Tuple[Dict[str, float], Dict[str, object]]:
    """Tune risk_thresholds (low_max, medium_max) and abstain_band strictly on OOF."""
    # low_max: highest threshold <= decision_th - 0.05 achieving >= 90% sensitivity (high NPV)
    low_max = max(0.12, min(0.35, round(decision_th * 0.65, 3)))
    for th in np.linspace(0.08, max(0.10, decision_th - 0.05), 40):
        rec = ((y_dev == 1) & (oof_probs >= th)).sum() / max(1, (y_dev == 1).sum())
        if rec >= 0.88:
            low_max = round(float(th), 3)

    # medium_max: lowest threshold >= decision_th + 0.08 achieving >= 70% pain precision
    medium_max = min(0.82, max(decision_th + 0.15, 0.65))
    for th in np.linspace(min(0.85, decision_th + 0.08), 0.88, 40):
        pred = oof_probs >= th
        if pred.sum() >= 20:
            prec = ((y_dev == 1) & pred).sum() / max(1, pred.sum())
            if prec >= 0.72:
                medium_max = round(float(th), 3)
                break

    if medium_max <= low_max + 0.15:
        medium_max = round(min(0.85, low_max + 0.25), 3)

    # Tune abstain_band for ~87-90% OOF coverage with highest selective accuracy
    spread = (
        per_model_oof_probs.max(axis=0) - per_model_oof_probs.min(axis=0)
        if per_model_oof_probs.shape[0] > 1
        else np.zeros_like(oof_probs)
    )
    best_cfg = {"enabled": True, "min_margin": 0.08, "max_model_disagreement": 0.35}
    best_sel = -1.0
    for mm in (0.04, 0.06, 0.08, 0.10, 0.12, 0.15):
        for md in (0.25, 0.30, 0.35, 0.40, 0.45):
            abstain = (np.abs(oof_probs - decision_th) < mm) | (spread > md)
            cov = float((~abstain).mean())
            if 0.84 <= cov <= 0.92:
                keep = ~abstain
                preds = (oof_probs[keep] >= decision_th).astype(int)
                acc = float((preds == y_dev[keep]).mean())
                if acc > best_sel:
                    best_sel = acc
                    best_cfg = {
                        "enabled": True,
                        "min_margin": round(float(mm), 3),
                        "max_model_disagreement": round(float(md), 3),
                    }

    return {"low_max": low_max, "medium_max": medium_max}, best_cfg


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True, help="Extracted cat pain COCO root")
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--out-dir", type=Path, default=HERE / "weights" / "pain-v3")
    parser.add_argument(
        "--candidates",
        nargs="+",
        default=["dinov2_s_reg4", "convnext_tiny", "effnetv2_s"],
        choices=list(BACKBONE_SPECS.keys()),
    )
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--epochs", type=int, default=None, help="Override epochs per candidate")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--no-geom", action="store_true", help="Ablation: disable 14-d FGS geometry")
    parser.add_argument("--noise-reweight-pass", action="store_true", help="Run Stage-2 OOF label-noise downweighting check")
    parser.add_argument("--export-final", action="store_true", help="Train final full-dev models and export manifest.json")
    parser.add_argument("--device", default="auto")
    args = parser.parse_args()

    dev_str = "cuda" if (args.device == "auto" and torch.cuda.is_available()) else ("cpu" if args.device == "auto" else args.device)
    device = torch.device(dev_str)
    print(f"[train_pain_v3] Device={dev_str}, candidates={args.candidates}, folds={args.folds}, uses_geom={not args.no_geom}", flush=True)

    torch.set_num_threads(4)
    cache = build_or_load_cache(args.dataset, cache_dir=args.cache_dir, device=dev_str)
    coco = cache["coco"]
    dev_items = build_dev_items(cache)
    y_dev = np.array([item["label"] for item in dev_items], dtype=int)
    g_dev = np.array([item["group"] for item in dev_items])
    face_cache = CroppedFaceCache(coco["root"], dev_items)

    cv_results: Dict[str, Dict[str, object]] = {}
    oof_logits_map: Dict[str, np.ndarray] = {}
    for arch in args.candidates:
        res = run_5fold_cv(
            arch_key=arch,
            dev_items=dev_items,
            face_cache=face_cache,
            device=device,
            uses_geom=not args.no_geom,
            n_folds=args.folds,
            seed=args.seed,
            epochs=args.epochs,
        )
        cv_results[arch] = res
        oof_logits_map[arch] = res["oof_logits"]

    # Optimize ensemble strictly on 5-fold OOF raw logits
    ens_weights, ens_oof_logits = optimize_ensemble_weights_oof(oof_logits_map, y_dev)
    a_ens, b_ens = fit_platt_scaling(ens_oof_logits, y_dev)
    ens_oof_probs = sigmoid_np(a_ens * ens_oof_logits + b_ens)
    dec_th, _ = tune_decision_threshold(y_dev, ens_oof_probs)
    selected_names = list(ens_weights.keys())
    per_model_oof_probs = np.stack([sigmoid_np(a_ens * oof_logits_map[k] + b_ens) for k in selected_names], axis=0)
    risk_thresholds, abstain_band = tune_risk_and_abstain_oof(y_dev, ens_oof_probs, per_model_oof_probs, dec_th)

    spread_oof = (
        per_model_oof_probs.max(axis=0) - per_model_oof_probs.min(axis=0)
        if len(selected_names) > 1
        else np.zeros_like(ens_oof_probs)
    )
    abstain_oof = (np.abs(ens_oof_probs - dec_th) < abstain_band["min_margin"]) | (
        spread_oof > abstain_band["max_model_disagreement"]
    )
    ens_oof_metrics = compute_full_metrics(
        y_dev, ens_oof_probs, threshold=dec_th, groups=g_dev, abstain_mask=abstain_oof, n_bootstrap=1000
    )

    print("\n=== 5-Fold OOF ENSEMBLE SUMMARY ===", flush=True)
    print(f"Weights: {ens_weights}", flush=True)
    print(f"Platt: a={a_ens:.5f}, b={b_ens:.5f}, decision_th={dec_th:.4f}", flush=True)
    print(f"Risk thresholds: {risk_thresholds}, Abstain band: {abstain_band}", flush=True)
    print(
        f"OOF ROC-AUC={ens_oof_metrics['roc_auc']:.4f} | PR-AUC={ens_oof_metrics['pr_auc']:.4f} | "
        f"Acc={ens_oof_metrics['accuracy']:.4f} | BalAcc={ens_oof_metrics['balanced_accuracy']:.4f} | "
        f"PainF1={ens_oof_metrics['pain_f1']:.4f} | Brier={ens_oof_metrics['brier']:.4f}",
        flush=True,
    )

    # Optional Stage-2 OOF label-noise down-weighting check
    chosen_noise_weights: Optional[Dict[int, float]] = None
    noise_pass_report = None
    if args.noise_reweight_pass:
        print("\n=== Stage-2 OOF Label-Noise Soft Down-Weighting Check ===", flush=True)
        errs = np.abs(y_dev - ens_oof_probs)
        nw = {}
        n_down = 0
        for item, err in zip(dev_items, errs):
            if err > 0.55:
                w_val = max(0.35, 1.0 - 0.65 * (float(err) - 0.55) / 0.45)
                nw[int(item["rec_idx"])] = w_val
                n_down += 1
            else:
                nw[int(item["rec_idx"])] = 1.0
        print(f"[noise] Softly down-weighted {n_down}/{len(dev_items)} high-residual dev samples (min_w=0.35)", flush=True)
        dev_items_nw = build_dev_items(cache, noise_weights=nw)
        oof_nw_map = {}
        cv_nw = {}
        for arch in selected_names:
            res_nw = run_5fold_cv(
                arch_key=arch,
                dev_items=dev_items_nw,
                face_cache=face_cache,
                device=device,
                uses_geom=not args.no_geom,
                n_folds=args.folds,
                seed=args.seed + 101,
                epochs=args.epochs,
            )
            cv_nw[arch] = res_nw
            oof_nw_map[arch] = res_nw["oof_logits"]
        w_nw, logits_nw = optimize_ensemble_weights_oof(oof_nw_map, y_dev)
        a_nw, b_nw = fit_platt_scaling(logits_nw, y_dev)
        probs_nw = sigmoid_np(a_nw * logits_nw + b_nw)
        th_nw, _ = tune_decision_threshold(y_dev, probs_nw)
        m_nw = compute_full_metrics(y_dev, probs_nw, threshold=th_nw, groups=g_dev, n_bootstrap=500)
        sc_orig = 0.5 * ens_oof_metrics["roc_auc"] + 0.5 * ens_oof_metrics["pr_auc"]
        sc_nw = 0.5 * m_nw["roc_auc"] + 0.5 * m_nw["pr_auc"]
        noise_pass_report = {
            "downweighted_count": n_down,
            "orig_oof_score": round(sc_orig, 5),
            "reweighted_oof_score": round(sc_nw, 5),
            "reweighted_oof_metrics": m_nw,
            "promoted": bool(sc_nw > sc_orig + 1e-4),
        }
        print(f"[noise] orig={sc_orig:.4f} vs reweighted={sc_nw:.4f} -> promoted={noise_pass_report['promoted']}", flush=True)
        if noise_pass_report["promoted"]:
            chosen_noise_weights = nw
            cv_results = cv_nw
            oof_logits_map = oof_nw_map
            ens_weights, ens_oof_logits = w_nw, logits_nw
            a_ens, b_ens, ens_oof_probs, dec_th = a_nw, b_nw, probs_nw, th_nw
            selected_names = list(ens_weights.keys())
            per_model_oof_probs = np.stack([sigmoid_np(a_ens * oof_logits_map[k] + b_ens) for k in selected_names], axis=0)
            risk_thresholds, abstain_band = tune_risk_and_abstain_oof(y_dev, ens_oof_probs, per_model_oof_probs, dec_th)
            ens_oof_metrics = m_nw

    # Save CV summary to cache dir (never pollute repo with intermediate scratch)
    cv_summary_path = Path(args.cache_dir) / "pain_v3_cv_summary.json"
    cv_dump = {
        "candidates": {
            k: {
                "uses_geom": v["uses_geom"],
                "platt": v["platt"],
                "oof_summary": v["oof_summary"],
                "fold_metrics": v["fold_metrics"],
                "median_best_epoch": v["median_best_epoch"],
            }
            for k, v in cv_results.items()
        },
        "ensemble_weights": ens_weights,
        "calibration": {"method": "platt", "a": round(a_ens, 6), "b": round(b_ens, 6)},
        "decision_threshold": round(dec_th, 4),
        "risk_thresholds": risk_thresholds,
        "abstain_band": abstain_band,
        "ensemble_oof_metrics": ens_oof_metrics,
        "noise_pass": noise_pass_report,
    }
    cv_summary_path.write_text(json.dumps(cv_dump, indent=2) + "\n", encoding="utf-8")
    np.savez_compressed(Path(args.cache_dir) / "pain_v3_oof_logits.npz", **{k: v for k, v in oof_logits_map.items()}, y_dev=y_dev)
    print(f"[cv] Saved CV summary to {cv_summary_path}", flush=True)

    if not args.export_final:
        return

    # Train final full-dev models (100% of dev groups, using median best OOF epoch + EMA) and export fp16 TorchScript
    args.out_dir.mkdir(parents=True, exist_ok=True)
    final_items = build_dev_items(cache, noise_weights=chosen_noise_weights)
    manifest_models = []

    for arch in selected_names:
        spec = BACKBONE_SPECS[arch]
        final_epochs = max(6, int(cv_results[arch]["median_best_epoch"]))
        print(f"\n=== Training Final Full-Dev Model: {arch} (epochs={final_epochs}, n={len(final_items)}) ===", flush=True)
        res = train_one_split(
            arch_key=arch,
            train_items=final_items,
            val_items=None,
            face_cache=face_cache,
            device=device,
            uses_geom=not args.no_geom,
            epochs=final_epochs,
            seed=args.seed + 777,
        )
        fname = f"pain_v3_{arch}_fp16.pt"
        out_pt = args.out_dir / fname
        size_mb = export_fp16_torchscript(res["model"], out_pt)
        manifest_models.append(
            {
                "name": f"pain_v3_{arch}",
                "path": fname,
                "format": "torchscript",
                "weight": float(ens_weights[arch]),
                "input_size": int(spec["input_size"]),
                "mean": [float(v) for v in spec["mean"]],
                "std": [float(v) for v in spec["std"]],
                "tta_flip": True,
                "uses_geom": bool(not args.no_geom),
                "size_mb": round(size_mb, 2),
            }
        )
        del res["model"]
        if device.type == "cuda":
            torch.cuda.empty_cache()

    version_tag = "-".join(selected_names)
    manifest = {
        "schema_version": 1,
        "model_version": f"pain-v3-{version_tag}-ensemble",
        "dataset_version": "cat-pain-coco-v1-family-grouped",
        "models": manifest_models,
        "calibration": {
            "method": "platt",
            "a": round(float(a_ens), 6),
            "b": round(float(b_ens), 6),
        },
        "decision_threshold": round(float(dec_th), 4),
        "risk_thresholds": risk_thresholds,
        "abstain_band": abstain_band,
        "metrics": {
            "roc_auc": ens_oof_metrics["roc_auc"],
            "pr_auc": ens_oof_metrics["pr_auc"],
            "accuracy": ens_oof_metrics["accuracy"],
            "balanced_accuracy": ens_oof_metrics["balanced_accuracy"],
            "pain_f1": ens_oof_metrics["pain_f1"],
            "brier": ens_oof_metrics["brier"],
        },
        "oof_metrics_summary": ens_oof_metrics,
    }
    manifest_path = args.out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"\n[export] Wrote {manifest_path}", flush=True)

    # Immediately verify all exported TorchScript models on BOTH CPU and CUDA
    rt = verify_manifest_cpu_and_cuda(manifest_path)
    print("[verify] CPU & CUDA verification passed:", json.dumps(rt, indent=2), flush=True)


if __name__ == "__main__":
    main()
