"""Apples-to-apples E2E SSD-crop & GT-box evaluation and cache builder for Cat Pain v1 vs v3.

Strict scientific & zero-leakage protocol:
- Dataset root lives outside the Git repo (e.g. %TEMP%/petmind-datasets/cat-pain-coco).
- Cache (SSD detections, 48-point landmarks, 14-d FGS geometry) is stored in %TEMP%/petmind-datasets/cache.
- Primary benchmark: frozen seed-42 filename-family holdout (holdout_rounds4_8.csv, 406 GT boxes,
  68 filename families, 0% overlap with dev training families).
- Secondary benchmark: official Roboflow valid/ (411 boxes), reported with explicit leakage audit notes.
- Supports evaluating committed v1 TorchScript models, their dev-calibrated ensemble, and any pain-v3
  manifest.json ensemble on BOTH CUDA and CPU.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image
from scipy.optimize import minimize
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    roc_auc_score,
)
import torch
from torchvision import transforms
from torchvision.models import MobileNet_V3_Small_Weights

REPO_ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from ml.inference import LandmarkPredictor
from ml.ssd_detector import SSDCatFaceDetector

# Exact CatFLW 48-point anatomical indices matching research/coco_pain_training.py
EYE_INDICES = (1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 36, 37, 38, 39, 40, 41)
EAR_INDICES = tuple(range(22, 32))
MUZZLE_INDICES = tuple(i for i in range(48) if i not in EYE_INDICES and i not in EAR_INDICES)

V1_MODELS: Dict[str, str] = {
    "multiscale_soft2": "face_crop_loop80_group_power1_full_dedup_resnet18_finetuned_stages2_flip_light_multiscale_groupstats_soft2.pt",
    "acc85": "face_crop_loop80_group_power1_full_acc85_dedup_resnet18_finetuned_stages2_flip_light_multiscale_groupstats_soft2.pt",
    "landmarks_maxaccuracy": "face_crop_loop80_landmarks_group_power1_full_maxaccuracy_dedup_resnet18_finetuned_stages2_flip_light_multiscale_groupstats_soft2.pt",
}

DEFAULT_DETECTOR = HERE / "weights" / "ssd-detector" / "selected-gated.pt"
DEFAULT_LANDMARK = HERE / "weights" / "multiscale" / "best.pt"
DEFAULT_CACHE_DIR = Path(os.environ.get("TEMP", "/tmp")) / "petmind-datasets" / "cache"
IOU_THRESHOLD = 0.5


def resolve_coco_root(path: Path) -> Path:
    path = Path(path)
    if (path / "train" / "_annotations.coco.json").is_file():
        return path
    nested = path / "cat pain.v1i.coco"
    if (nested / "train" / "_annotations.coco.json").is_file():
        return nested
    raise FileNotFoundError(f"Could not find train/_annotations.coco.json under {path}")


def compute_fgs_geometry_14(points_48x2: np.ndarray) -> np.ndarray:
    """Compute exact 14-d FGS geometry matching differentiable_fgs_geometry in coco_pain_training.py.

    Args:
        points_48x2: (48, 2) float32 array normalized to [0, 1] within the face crop.
    Returns:
        (14,) float32 feature vector.
    """
    pts = np.asarray(points_48x2, dtype=np.float32).reshape(48, 2)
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

    return np.array(
        [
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
        ],
        dtype=np.float32,
    )


def flip_fgs_geometry_14(geom: np.ndarray) -> np.ndarray:
    """Exact horizontal-flip + left/right landmark swap transform on 14-d FGS geometry.

    Under mirror (x -> 1 - x) + left/right swap:
    - indices 0..6, 11, 12, 13 are strictly invariant
    - lid_l (7) <-> lid_r (8)
    - lid_l2 (9) <-> lid_r2 (10)
    """
    flipped = np.array(geom, dtype=np.float32, copy=True)
    if flipped.ndim == 1:
        flipped[7], flipped[8] = geom[8], geom[7]
        flipped[9], flipped[10] = geom[10], geom[9]
    else:
        flipped[:, 7], flipped[:, 8] = geom[:, 8], geom[:, 7]
        flipped[:, 9], flipped[:, 10] = geom[:, 10], geom[:, 9]
    return flipped


def box_iou(a: Sequence[float], b: Sequence[float]) -> float:
    left = max(float(a[0]), float(b[0]))
    top = max(float(a[1]), float(b[1]))
    right = min(float(a[2]), float(b[2]))
    bottom = min(float(a[3]), float(b[3]))
    inter = max(0.0, right - left) * max(0.0, bottom - top)
    if inter <= 0.0:
        return 0.0
    area_a = max(0.0, float(a[2]) - float(a[0])) * max(0.0, float(a[3]) - float(a[1]))
    area_b = max(0.0, float(b[2]) - float(b[0])) * max(0.0, float(b[3]) - float(b[1]))
    return inter / max(1e-9, area_a + area_b - inter)


def match_boxes_greedy(
    ground_truth: Sequence[Sequence[float]],
    detections: Sequence[Sequence[float]],
    iou_threshold: float = IOU_THRESHOLD,
) -> Tuple[set[int], Dict[int, int]]:
    """Exact one-to-one descending IoU >= 0.5 matching (identical to evaluate_auto.py)."""
    edges = sorted(
        (-box_iou(gt, det), i, j)
        for i, gt in enumerate(ground_truth)
        for j, det in enumerate(detections)
    )
    matched_gt: set[int] = set()
    matched_det: Dict[int, int] = {}
    for neg_iou, gt_idx, det_idx in edges:
        if -neg_iou < iou_threshold:
            break
        if gt_idx not in matched_gt and det_idx not in matched_det:
            matched_gt.add(gt_idx)
            matched_det[det_idx] = gt_idx
    return matched_gt, matched_det


def load_grouped_coco(root: Path) -> Dict[str, object]:
    """Reproduce exact grouping & seed-42 frozen holdout from features.py + cross-split dedup."""
    root = resolve_coco_root(root)
    parent: Dict[str, str] = {}
    representatives: Dict[str, str] = {}

    def find_group(key: str) -> str:
        parent.setdefault(key, key)
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    records = []
    image_relpaths = []
    split_families: Dict[str, set[str]] = defaultdict(set)
    for manifest in sorted(root.glob("*/_annotations.coco.json")):
        split = manifest.parent.name
        data = json.loads(manifest.read_text(encoding="utf-8"))
        categories = {r["id"]: r["name"] for r in data["categories"]}
        images = {r["id"]: r for r in data["images"]}
        for row in images.values():
            path = manifest.parent / row["file_name"]
            rel = path.relative_to(root).as_posix()
            image_relpaths.append(rel)
            family = Path(row["extra"]["name"]).stem.rsplit("_", 1)[0]
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            parent[find_group(family)] = find_group(representatives.setdefault(digest, family))
            split_families[split].add(family)
        for ann in data["annotations"]:
            row = images[ann["image_id"]]
            path = manifest.parent / row["file_name"]
            rel = path.relative_to(root).as_posix()
            raw_family = Path(row["extra"]["name"]).stem.rsplit("_", 1)[0]
            x, y, w, h = ann["bbox"]
            box = (
                max(0, int(x)),
                max(0, int(y)),
                min(int(row["width"]), int(np.ceil(x + w))),
                min(int(row["height"]), int(np.ceil(y + h))),
            )
            if box[2] <= box[0] or box[3] <= box[1]:
                continue
            label = categories[ann["category_id"]]
            if label not in ("pain", "no_pain"):
                raise ValueError(f"Unexpected label: {label}")
            records.append(
                {
                    "idx": len(records),
                    "rel_path": rel,
                    "abs_path": str(path),
                    "roboflow_split": split,
                    "raw_family": raw_family,
                    "gt_box": list(box),
                    "label_str": label,
                    "label": 1 if label == "pain" else 0,
                }
            )

    groups = np.array([find_group(r["raw_family"]) for r in records])
    y = np.array([r["label"] for r in records], dtype=np.int64)
    order = np.random.default_rng(42).permutation(np.unique(groups))
    holdout_mask = np.isin(groups, order[: round(0.2 * len(order))])

    # Cross-split near-duplicate exclusion (matches loop80.py --exclude-duplicate-groups)
    dup_csv = HERE / "possible_cross_split_duplicates.csv"
    excluded_groups: set[str] = set()
    if dup_csv.is_file():
        with dup_csv.open(encoding="utf-8") as stream:
            excluded_paths = {row["training_image"] for row in csv.DictReader(stream)}
        excluded_groups = {
            str(g) for r, g in zip(records, groups) if r["rel_path"] in excluded_paths
        }
    excluded_mask = np.isin(groups, list(excluded_groups)) & (~holdout_mask)
    dev_mask = (~holdout_mask) & (~excluded_mask)

    for i, r in enumerate(records):
        r["group"] = str(groups[i])
        r["is_holdout"] = bool(holdout_mask[i])
        r["is_excluded_dup"] = bool(excluded_mask[i])
        r["is_dev"] = bool(dev_mask[i])

    overlap_families = split_families.get("train", set()) & split_families.get("valid", set())
    valid_recs = [r for r in records if r["roboflow_split"] == "valid"]
    valid_overlap_count = sum(1 for r in valid_recs if r["raw_family"] in overlap_families)

    return {
        "root": root,
        "records": records,
        "unique_images": sorted(set(image_relpaths)),
        "groups": groups,
        "y": y,
        "holdout_mask": holdout_mask,
        "dev_mask": dev_mask,
        "excluded_mask": excluded_mask,
        "audit": {
            "total_boxes": len(records),
            "total_images": len(set(image_relpaths)),
            "total_pain": int(y.sum()),
            "total_no_pain": int((y == 0).sum()),
            "unique_groups": int(len(np.unique(groups))),
            "holdout_boxes": int(holdout_mask.sum()),
            "holdout_pain": int(y[holdout_mask].sum()),
            "holdout_no_pain": int((y[holdout_mask] == 0).sum()),
            "holdout_groups": int(len(np.unique(groups[holdout_mask]))),
            "dev_boxes": int(dev_mask.sum()),
            "dev_pain": int(y[dev_mask].sum()),
            "dev_no_pain": int((y[dev_mask] == 0).sum()),
            "dev_groups": int(len(np.unique(groups[dev_mask]))),
            "excluded_dup_boxes": int(excluded_mask.sum()),
            "excluded_dup_groups": sorted(excluded_groups),
            "roboflow_train_boxes": sum(1 for r in records if r["roboflow_split"] == "train"),
            "roboflow_valid_boxes": len(valid_recs),
            "roboflow_valid_families": len(split_families.get("valid", set())),
            "roboflow_train_valid_overlapping_families": len(overlap_families),
            "roboflow_valid_boxes_in_train_families": valid_overlap_count,
        },
    }


def predict_landmarks_crop_norm(
    predictor: LandmarkPredictor,
    image: Image.Image,
    box: Sequence[float],
) -> Tuple[np.ndarray, np.ndarray]:
    """Run multiscale/best.pt and return crop-normalized (48, 2) landmarks + (14,) FGS geometry."""
    pred = predictor.predict(image, [float(v) for v in box])
    full_pts = np.asarray(pred["landmarks"], dtype=np.float32)  # (48, 2) in image pixels
    x1, y1, x2, y2 = [float(v) for v in box]
    bw = max(1.0, x2 - x1)
    bh = max(1.0, y2 - y1)
    norm_pts = np.empty((48, 2), dtype=np.float32)
    norm_pts[:, 0] = np.clip((full_pts[:, 0] - x1) / bw, 0.0, 1.0)
    norm_pts[:, 1] = np.clip((full_pts[:, 1] - y1) / bh, 0.0, 1.0)
    geom = compute_fgs_geometry_14(norm_pts)
    return norm_pts, geom


def build_or_load_cache(
    dataset_root: Path,
    cache_dir: Path = DEFAULT_CACHE_DIR,
    detector_ckpt: Path = DEFAULT_DETECTOR,
    landmark_ckpt: Path = DEFAULT_LANDMARK,
    device: str = "auto",
    force: bool = False,
) -> Dict[str, object]:
    """Run SSD detector + 48-landmark model on all images and cache crops/landmarks/14-d FGS."""
    root = resolve_coco_root(dataset_root)
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    meta_path = cache_dir / "coco_v1_ssd_landmarks_meta.json"
    npz_path = cache_dir / "coco_v1_ssd_landmarks_arrays.npz"

    coco = load_grouped_coco(root)
    records = coco["records"]

    if not force and meta_path.is_file() and npz_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if meta.get("total_boxes") == len(records):
            arrays = np.load(npz_path)
            return {
                "coco": coco,
                "ssd_boxes_by_image": meta["ssd_boxes_by_image"],
                "ssd_match_info": meta["ssd_match_info"],
                "gt_landmarks": arrays["gt_landmarks"],
                "gt_geom": arrays["gt_geom"],
                "ssd_landmarks": arrays["ssd_landmarks"],
                "ssd_geom": arrays["ssd_geom"],
                "ssd_has_match": arrays["ssd_has_match"],
                "ssd_matched_boxes": arrays["ssd_matched_boxes"],
                "ssd_matched_ious": arrays["ssd_matched_ious"],
                "extra_ssd_detections": meta["extra_ssd_detections"],
                "detector_version": meta["detector_version"],
                "landmark_version": meta["landmark_version"],
            }

    t0 = time.time()
    use_dev = "cuda" if (device == "auto" and torch.cuda.is_available()) else ("cpu" if device == "auto" else device)
    print(f"[cache] Running SSD detector + 48-landmark model on {len(coco['unique_images'])} images (device={use_dev})...", flush=True)

    detector = SSDCatFaceDetector(detector_ckpt, device=use_dev)
    landmarks_model = LandmarkPredictor(landmark_ckpt, device=use_dev)

    # 1) Run SSD on every unique image
    ssd_boxes_by_image: Dict[str, List[List[int]]] = {}
    for idx, rel in enumerate(coco["unique_images"]):
        with Image.open(root / rel) as im:
            ssd_boxes_by_image[rel] = detector.detect(im)
        if (idx + 1) % 400 == 0 or idx + 1 == len(coco["unique_images"]):
            print(f"[cache] SSD detected {idx + 1}/{len(coco['unique_images'])} images ({time.time() - t0:.1f}s)", flush=True)

    # Verify agreement with committed ssd_boxes.json if available
    committed_ssd_path = HERE / "ssd_boxes.json"
    exact_matches = 0
    if committed_ssd_path.is_file():
        committed_ssd = json.loads(committed_ssd_path.read_text(encoding="utf-8"))
        for rel, boxes in ssd_boxes_by_image.items():
            if committed_ssd.get(rel) == boxes:
                exact_matches += 1
        print(f"[cache] SSD exact agreement with committed ssd_boxes.json: {exact_matches}/{len(ssd_boxes_by_image)}", flush=True)

    # 2) Match SSD boxes to GT per image & extract 48 landmarks + 14-d geom
    n = len(records)
    gt_landmarks = np.zeros((n, 48, 2), dtype=np.float32)
    gt_geom = np.zeros((n, 14), dtype=np.float32)
    ssd_landmarks = np.zeros((n, 48, 2), dtype=np.float32)
    ssd_geom = np.zeros((n, 14), dtype=np.float32)
    ssd_has_match = np.zeros((n,), dtype=np.bool_)
    ssd_matched_boxes = np.zeros((n, 4), dtype=np.int32)
    ssd_matched_ious = np.zeros((n,), dtype=np.float32)

    by_image: Dict[str, List[int]] = defaultdict(list)
    for i, r in enumerate(records):
        by_image[r["rel_path"]].append(i)

    extra_ssd_detections = []
    t1 = time.time()
    for img_idx, (rel, rec_indices) in enumerate(sorted(by_image.items())):
        gt_boxes = [records[i]["gt_box"] for i in rec_indices]
        det_boxes = ssd_boxes_by_image.get(rel, [])
        _, det_to_gt = match_boxes_greedy(gt_boxes, det_boxes, IOU_THRESHOLD)
        gt_to_det = {gt_local: det_local for det_local, gt_local in det_to_gt.items()}

        with Image.open(root / rel) as im:
            rgb = im.convert("RGB")
            for local_i, rec_i in enumerate(rec_indices):
                gbox = gt_boxes[local_i]
                lm_gt, g_gt = predict_landmarks_crop_norm(landmarks_model, rgb, gbox)
                gt_landmarks[rec_i] = lm_gt
                gt_geom[rec_i] = g_gt

                if local_i in gt_to_det:
                    dbox = det_boxes[gt_to_det[local_i]]
                    lm_ssd, g_ssd = predict_landmarks_crop_norm(landmarks_model, rgb, dbox)
                    ssd_landmarks[rec_i] = lm_ssd
                    ssd_geom[rec_i] = g_ssd
                    ssd_has_match[rec_i] = True
                    ssd_matched_boxes[rec_i] = np.array(dbox, dtype=np.int32)
                    ssd_matched_ious[rec_i] = float(box_iou(gbox, dbox))
                else:
                    # Fallback arrays stay zeroed; ssd_has_match=False
                    pass

            for det_local, dbox in enumerate(det_boxes):
                if det_local not in det_to_gt:
                    lm_ex, g_ex = predict_landmarks_crop_norm(landmarks_model, rgb, dbox)
                    extra_ssd_detections.append(
                        {
                            "rel_path": rel,
                            "box": list(dbox),
                            "is_holdout": bool(records[rec_indices[0]]["is_holdout"]),
                            "roboflow_split": records[rec_indices[0]]["roboflow_split"],
                            "geom": g_ex.tolist(),
                        }
                    )

        if (img_idx + 1) % 400 == 0 or img_idx + 1 == len(by_image):
            print(f"[cache] Landmarks extracted for {img_idx + 1}/{len(by_image)} images ({time.time() - t1:.1f}s)", flush=True)

    ssd_match_info = {
        "total_gt": n,
        "total_matched": int(ssd_has_match.sum()),
        "holdout_gt": int(coco["holdout_mask"].sum()),
        "holdout_matched": int((ssd_has_match & coco["holdout_mask"]).sum()),
        "holdout_missed_pain": int(((~ssd_has_match) & coco["holdout_mask"] & (coco["y"] == 1)).sum()),
        "holdout_missed_no_pain": int(((~ssd_has_match) & coco["holdout_mask"] & (coco["y"] == 0)).sum()),
        "holdout_extra_detections": sum(1 for e in extra_ssd_detections if e["is_holdout"]),
        "dev_gt": int(coco["dev_mask"].sum()),
        "dev_matched": int((ssd_has_match & coco["dev_mask"]).sum()),
        "committed_ssd_exact_matches": exact_matches,
    }
    print(f"[cache] Done in {time.time() - t0:.1f}s: {json.dumps(ssd_match_info)}", flush=True)

    meta = {
        "total_boxes": n,
        "detector_version": detector.model_version,
        "landmark_version": landmarks_model.model_version,
        "ssd_match_info": ssd_match_info,
        "ssd_boxes_by_image": ssd_boxes_by_image,
        "extra_ssd_detections": extra_ssd_detections,
    }
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    np.savez_compressed(
        npz_path,
        gt_landmarks=gt_landmarks,
        gt_geom=gt_geom,
        ssd_landmarks=ssd_landmarks,
        ssd_geom=ssd_geom,
        ssd_has_match=ssd_has_match,
        ssd_matched_boxes=ssd_matched_boxes,
        ssd_matched_ious=ssd_matched_ious,
    )
    return {
        "coco": coco,
        "ssd_boxes_by_image": ssd_boxes_by_image,
        "ssd_match_info": ssd_match_info,
        "gt_landmarks": gt_landmarks,
        "gt_geom": gt_geom,
        "ssd_landmarks": ssd_landmarks,
        "ssd_geom": ssd_geom,
        "ssd_has_match": ssd_has_match,
        "ssd_matched_boxes": ssd_matched_boxes,
        "ssd_matched_ious": ssd_matched_ious,
        "extra_ssd_detections": extra_ssd_detections,
        "detector_version": detector.model_version,
        "landmark_version": landmarks_model.model_version,
    }


def sigmoid_np(x: np.ndarray) -> np.ndarray:
    x = np.clip(np.asarray(x, dtype=np.float64), -40.0, 40.0)
    return 1.0 / (1.0 + np.exp(-x))


def fit_platt_scaling(logits: np.ndarray, y_true: np.ndarray) -> Tuple[float, float]:
    """Fit Platt calibration prob = sigmoid(a * logit + b) minimizing NLL on dev/OOF only."""
    z = np.asarray(logits, dtype=np.float64)
    y = np.asarray(y_true, dtype=np.float64)

    def nll(params):
        a, b = params
        s = np.clip(a * z + b, -40.0, 40.0)
        # Stable log-loss + mild L2 regularization on (a-1, b)
        loss = np.mean(np.logaddexp(0.0, s) - y * s)
        reg = 1e-4 * ((a - 1.0) ** 2 + b ** 2)
        return float(loss + reg)

    res = minimize(nll, x0=[1.0, 0.0], method="BFGS")
    a, b = float(res.x[0]), float(res.x[1])
    if a <= 0.05:
        a = 0.05
    return a, b


def compute_selective_accuracy(
    y_true: np.ndarray,
    probs: np.ndarray,
    threshold: float,
    target_coverage: float,
) -> Dict[str, float]:
    """Selective prediction accuracy when keeping top `target_coverage` most confident predictions."""
    y_true = np.asarray(y_true, dtype=int)
    probs = np.asarray(probs, dtype=float)
    margins = np.abs(probs - threshold)
    k = max(1, int(round(target_coverage * len(y_true))))
    top_idx = np.argsort(-margins)[:k]
    preds = (probs[top_idx] >= threshold).astype(int)
    acc = float((preds == y_true[top_idx]).mean())
    y_sub = y_true[top_idx]
    p_sub = preds
    pos = y_sub == 1
    neg = y_sub == 0
    rec_1 = float((p_sub[pos] == 1).mean()) if pos.any() else 0.0
    rec_0 = float((p_sub[neg] == 0).mean()) if neg.any() else 0.0
    return {
        "coverage": round(k / len(y_true), 4),
        "kept": int(k),
        "accuracy": round(acc, 5),
        "balanced_accuracy": round(0.5 * (rec_1 + rec_0), 5),
    }


def compute_full_metrics(
    y_true: np.ndarray,
    probs: np.ndarray,
    threshold: float = 0.5,
    groups: Optional[Sequence[str]] = None,
    missed_pain: int = 0,
    missed_no_pain: int = 0,
    extra_predicted_pain: int = 0,
    abstain_mask: Optional[np.ndarray] = None,
    n_bootstrap: int = 2000,
) -> Dict[str, object]:
    """Compute comprehensive binary, calibration, selective, and E2E detection metrics."""
    y_true = np.asarray(y_true, dtype=int)
    probs = np.asarray(probs, dtype=float)
    preds = (probs >= threshold).astype(int)

    tp = int(((y_true == 1) & (preds == 1)).sum())
    tn = int(((y_true == 0) & (preds == 0)).sum())
    fp = int(((y_true == 0) & (preds == 1)).sum())
    fn = int(((y_true == 1) & (preds == 0)).sum())

    n_matched = len(y_true)
    acc = (tp + tn) / max(1, n_matched)
    pain_rec = tp / max(1, tp + fn)
    pain_prec = tp / max(1, tp + fp)
    pain_f1 = 2 * pain_prec * pain_rec / max(1e-9, pain_prec + pain_rec)
    no_pain_rec = tn / max(1, tn + fp)
    bal_acc = 0.5 * (pain_rec + no_pain_rec)

    roc_auc = float(roc_auc_score(y_true, probs)) if len(np.unique(y_true)) == 2 else 0.0
    pr_auc = float(average_precision_score(y_true, probs)) if len(np.unique(y_true)) == 2 else 0.0
    brier = float(brier_score_loss(y_true, np.clip(probs, 0.0, 1.0)))

    # All-GT E2E metrics (accounting for SSD missed faces & extra false-positive detections)
    total_pain_gt = tp + fn + int(missed_pain)
    total_no_pain_gt = tn + fp + int(missed_no_pain)
    total_gt = total_pain_gt + total_no_pain_gt
    e2e_acc = (tp + tn) / max(1, total_gt)
    e2e_pain_rec = tp / max(1, total_pain_gt)
    e2e_no_pain_rec = tn / max(1, total_no_pain_gt)
    e2e_bal_acc = 0.5 * (e2e_pain_rec + e2e_no_pain_rec)
    e2e_pain_prec = tp / max(1, tp + fp + int(extra_predicted_pain))
    e2e_pain_f1 = 2 * e2e_pain_prec * e2e_pain_rec / max(1e-9, e2e_pain_prec + e2e_pain_rec)

    out: Dict[str, object] = {
        "n_matched": int(n_matched),
        "n_total_gt": int(total_gt),
        "threshold": round(float(threshold), 4),
        "roc_auc": round(roc_auc, 5),
        "pr_auc": round(pr_auc, 5),
        "accuracy": round(acc, 5),
        "balanced_accuracy": round(bal_acc, 5),
        "pain_recall": round(pain_rec, 5),
        "pain_precision": round(pain_prec, 5),
        "pain_f1": round(pain_f1, 5),
        "no_pain_recall": round(no_pain_rec, 5),
        "brier": round(brier, 5),
        "confusion": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
        "selective_85": compute_selective_accuracy(y_true, probs, threshold, 0.85),
        "selective_90": compute_selective_accuracy(y_true, probs, threshold, 0.90),
        "e2e_all_gt": {
            "missed_pain": int(missed_pain),
            "missed_no_pain": int(missed_no_pain),
            "extra_predicted_pain": int(extra_predicted_pain),
            "accuracy": round(e2e_acc, 5),
            "balanced_accuracy": round(e2e_bal_acc, 5),
            "pain_recall": round(e2e_pain_rec, 5),
            "pain_precision": round(e2e_pain_prec, 5),
            "pain_f1": round(e2e_pain_f1, 5),
            "no_pain_recall": round(e2e_no_pain_rec, 5),
        },
    }

    if abstain_mask is not None:
        keep = ~np.asarray(abstain_mask, dtype=bool)
        if keep.any():
            yk, pk = y_true[keep], preds[keep]
            tp_k = int(((yk == 1) & (pk == 1)).sum())
            tn_k = int(((yk == 0) & (pk == 0)).sum())
            fp_k = int(((yk == 0) & (pk == 1)).sum())
            fn_k = int(((yk == 1) & (pk == 0)).sum())
            r1 = tp_k / max(1, tp_k + fn_k)
            r0 = tn_k / max(1, tn_k + fp_k)
            p1 = tp_k / max(1, tp_k + fp_k)
            f1k = 2 * p1 * r1 / max(1e-9, p1 + r1)
            out["abstain_band_eval"] = {
                "coverage": round(float(keep.mean()), 4),
                "abstained": int((~keep).sum()),
                "kept": int(keep.sum()),
                "accuracy": round((tp_k + tn_k) / max(1, int(keep.sum())), 5),
                "balanced_accuracy": round(0.5 * (r1 + r0), 5),
                "pain_recall": round(r1, 5),
                "pain_precision": round(p1, 5),
                "pain_f1": round(f1k, 5),
            }

    if groups is not None and n_bootstrap > 0 and len(np.unique(y_true)) == 2:
        grp_arr = np.asarray(groups)
        uniq = np.unique(grp_arr)
        grp_indices = [np.flatnonzero(grp_arr == g) for g in uniq]
        rng = np.random.default_rng(42)
        aucs, pr_aucs, bals = [], [], []
        for _ in range(n_bootstrap):
            draw = rng.integers(0, len(uniq), size=len(uniq))
            idx = np.concatenate([grp_indices[g] for g in draw])
            yb = y_true[idx]
            if len(np.unique(yb)) < 2:
                continue
            pb = probs[idx]
            prb = (pb >= threshold).astype(int)
            aucs.append(roc_auc_score(yb, pb))
            pr_aucs.append(average_precision_score(yb, pb))
            r1 = ((yb == 1) & (prb == 1)).sum() / max(1, (yb == 1).sum())
            r0 = ((yb == 0) & (prb == 0)).sum() / max(1, (yb == 0).sum())
            bals.append(0.5 * (r1 + r0))
        if aucs:
            out["group_bootstrap_ci95"] = {
                "groups": int(len(uniq)),
                "roc_auc": [round(float(v), 4) for v in np.quantile(aucs, [0.025, 0.975])],
                "pr_auc": [round(float(v), 4) for v in np.quantile(pr_aucs, [0.025, 0.975])],
                "balanced_accuracy": [round(float(v), 4) for v in np.quantile(bals, [0.025, 0.975])],
            }

    return out


@torch.inference_mode()
def run_v1_model_logits(
    model_path: Path,
    root: Path,
    items: Sequence[Tuple[str, Sequence[int]]],
    device: torch.device,
    batch_size: int = 32,
) -> np.ndarray:
    """Evaluate a committed v1 TorchScript model (MobileNetV3-style crop_transform -> raw margin)."""
    model = torch.jit.load(str(model_path), map_location=device).eval()
    tfm = MobileNet_V3_Small_Weights.DEFAULT.transforms()
    outputs = []
    for start in range(0, len(items), batch_size):
        batch = []
        for rel, box in items[start : start + batch_size]:
            with Image.open(root / rel) as im:
                crop = im.convert("RGB").crop(tuple(int(v) for v in box))
                batch.append(tfm(crop))
        x = torch.stack(batch).to(device)
        scores = model(x).reshape(-1).detach().cpu().numpy()
        outputs.append(scores)
    if not outputs:
        return np.zeros((0,), dtype=np.float32)
    return np.concatenate(outputs).astype(np.float32)


@torch.inference_mode()
def run_v3_manifest_predict(
    manifest_path: Path,
    root: Path,
    items: Sequence[Tuple[str, Sequence[int], np.ndarray]],
    device: torch.device,
    batch_size: int = 32,
) -> Dict[str, np.ndarray]:
    """Run exact Workstream B manifest.json inference contract on a list of (rel_path, box, geom_14)."""
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    model_specs = manifest["models"]
    weights = np.array([float(m["weight"]) for m in model_specs], dtype=np.float64)
    weights = weights / max(1e-12, weights.sum())

    per_model_logits: List[np.ndarray] = []
    for spec in model_specs:
        mpath = (manifest_path.parent / spec["path"]).resolve()
        model = torch.jit.load(str(mpath), map_location=device).eval()
        sz = int(spec["input_size"])
        mean = tuple(float(v) for v in spec["mean"])
        std = tuple(float(v) for v in spec["std"])
        tta_flip = bool(spec.get("tta_flip", False))
        uses_geom = bool(spec.get("uses_geom", False))

        tfm = transforms.Compose(
            [
                transforms.Resize((sz, sz), interpolation=transforms.InterpolationMode.BICUBIC),
                transforms.ToTensor(),
                transforms.Normalize(mean=mean, std=std),
            ]
        )

        chunks = []
        for start in range(0, len(items), batch_size):
            sub = items[start : start + batch_size]
            imgs = []
            geoms = []
            for rel, box, geom in sub:
                with Image.open(root / rel) as im:
                    crop = im.convert("RGB").crop(tuple(int(v) for v in box))
                    imgs.append(tfm(crop))
                geoms.append(geom)
            x = torch.stack(imgs).to(device=device, dtype=torch.float32)
            g = torch.from_numpy(np.stack(geoms)).to(device=device, dtype=torch.float32)

            if uses_geom:
                logit = model(x, g).reshape(-1)
                if tta_flip:
                    x_f = torch.flip(x, dims=[-1])
                    g_f = torch.from_numpy(flip_fgs_geometry_14(np.stack(geoms))).to(device=device, dtype=torch.float32)
                    logit = 0.5 * (logit + model(x_f, g_f).reshape(-1))
            else:
                logit = model(x).reshape(-1)
                if tta_flip:
                    x_f = torch.flip(x, dims=[-1])
                    logit = 0.5 * (logit + model(x_f).reshape(-1))
            chunks.append(logit.detach().cpu().numpy().astype(np.float32))
        per_model_logits.append(np.concatenate(chunks) if chunks else np.zeros((0,), dtype=np.float32))

    stacked = np.stack(per_model_logits, axis=0)  # (M, N)
    weighted_logit = np.tensordot(weights, stacked, axes=([0], [0]))  # (N,)

    cal = manifest.get("calibration", {"method": "platt", "a": 1.0, "b": 0.0})
    a = float(cal.get("a", 1.0))
    b = float(cal.get("b", 0.0))
    probs = sigmoid_np(a * weighted_logit + b)

    # Individual model calibrated probabilities for disagreement check
    per_model_probs = sigmoid_np(a * stacked + b)
    spread = per_model_probs.max(axis=0) - per_model_probs.min(axis=0) if len(model_specs) > 1 else np.zeros_like(probs)

    th = float(manifest.get("decision_threshold", 0.5))
    abstain_cfg = manifest.get("abstain_band", {})
    if abstain_cfg.get("enabled", False):
        min_margin = float(abstain_cfg.get("min_margin", 0.08))
        max_disagree = float(abstain_cfg.get("max_model_disagreement", 0.35))
        abstain = (np.abs(probs - th) < min_margin) | (spread > max_disagree)
    else:
        abstain = np.zeros(len(probs), dtype=bool)

    return {
        "per_model_logits": stacked,
        "weighted_logit": weighted_logit,
        "probs": probs,
        "spread": spread,
        "abstain": abstain,
        "threshold": th,
    }


def evaluate_v1_baselines(
    cache: Dict[str, object],
    device: torch.device,
    cache_dir: Path = DEFAULT_CACHE_DIR,
) -> Dict[str, object]:
    """Benchmark all 3 committed v1 models + dev-calibrated ensemble on holdout & Roboflow valid."""
    coco = cache["coco"]
    root: Path = coco["root"]
    records = coco["records"]
    y_all = coco["y"]
    groups_all = coco["groups"]
    holdout_mask = coco["holdout_mask"]
    dev_mask = coco["dev_mask"]
    ssd_has_match = cache["ssd_has_match"]
    ssd_boxes = cache["ssd_matched_boxes"]
    extra_dets = cache["extra_ssd_detections"]

    v1_cache_path = cache_dir / "v1_baseline_logits_cache.npz"
    if v1_cache_path.is_file():
        saved = np.load(v1_cache_path)
        gt_logits = {k: saved[f"gt_{k}"] for k in V1_MODELS}
        ssd_logits = {k: saved[f"ssd_{k}"] for k in V1_MODELS}
        extra_logits = {k: saved[f"extra_{k}"] for k in V1_MODELS}
    else:
        gt_items = [(r["rel_path"], r["gt_box"]) for r in records]
        ssd_indices = np.flatnonzero(ssd_has_match)
        ssd_items = [(records[i]["rel_path"], ssd_boxes[i].tolist()) for i in ssd_indices]
        extra_items = [(e["rel_path"], e["box"]) for e in extra_dets]

        gt_logits, ssd_logits, extra_logits = {}, {}, {}
        for name, fname in V1_MODELS.items():
            mpath = HERE / fname
            print(f"[v1-eval] Scoring committed v1 model '{name}' on GT ({len(gt_items)}), SSD ({len(ssd_items)}), extra ({len(extra_items)})...", flush=True)
            gt_logits[name] = run_v1_model_logits(mpath, root, gt_items, device)
            ssd_scores_matched = run_v1_model_logits(mpath, root, ssd_items, device)
            full_ssd = np.full((len(records),), np.nan, dtype=np.float32)
            full_ssd[ssd_indices] = ssd_scores_matched
            ssd_logits[name] = full_ssd
            extra_logits[name] = run_v1_model_logits(mpath, root, extra_items, device)

        save_dict = {}
        for k in V1_MODELS:
            save_dict[f"gt_{k}"] = gt_logits[k]
            save_dict[f"ssd_{k}"] = ssd_logits[k]
            save_dict[f"extra_{k}"] = extra_logits[k]
        np.savez_compressed(v1_cache_path, **save_dict)

    # Fit Platt calibration strictly on dev matched SSD crops (zero holdout peeking)
    dev_ssd_mask = dev_mask & ssd_has_match
    hold_ssd_mask = holdout_mask & ssd_has_match
    rf_valid_mask = np.array([r["roboflow_split"] == "valid" for r in records], dtype=bool)
    rf_valid_ssd_mask = rf_valid_mask & ssd_has_match

    extra_hold_mask = np.array([e["is_holdout"] for e in extra_dets], dtype=bool)
    extra_rf_mask = np.array([e["roboflow_split"] == "valid" for e in extra_dets], dtype=bool)

    results: Dict[str, object] = {"models": {}}
    cal_params: Dict[str, Tuple[float, float]] = {}

    for name in V1_MODELS:
        # Native threshold for committed v1 models is margin >= 0.0 -> Platt calibrates prob without changing ordering
        a, b = fit_platt_scaling(ssd_logits[name][dev_ssd_mask], y_all[dev_ssd_mask])
        cal_params[name] = (a, b)
        p_at_zero = float(sigmoid_np(np.array([b]))[0])

        # Holdout SSD (native margin >= 0 AND Platt 0.5)
        hold_scores = ssd_logits[name][hold_ssd_mask]
        hold_probs = sigmoid_np(a * hold_scores + b)
        extra_pain_native = int((extra_logits[name][extra_hold_mask] >= 0.0).sum()) if extra_hold_mask.any() else 0
        missed_p = int(((~ssd_has_match) & holdout_mask & (y_all == 1)).sum())
        missed_n = int(((~ssd_has_match) & holdout_mask & (y_all == 0)).sum())

        # Holdout GT
        gt_scores = gt_logits[name][holdout_mask]
        gt_probs = sigmoid_np(a * gt_scores + b)

        # Roboflow valid SSD (note: ~80% in v1 training!)
        rf_scores = ssd_logits[name][rf_valid_ssd_mask]
        rf_probs = sigmoid_np(a * rf_scores + b)
        rf_extra_pain = int((extra_logits[name][extra_rf_mask] >= 0.0).sum()) if extra_rf_mask.any() else 0
        rf_missed_p = int(((~ssd_has_match) & rf_valid_mask & (y_all == 1)).sum())
        rf_missed_n = int(((~ssd_has_match) & rf_valid_mask & (y_all == 0)).sum())

        results["models"][name] = {
            "platt_dev_ssd": {"a": round(a, 5), "b": round(b, 5), "prob_at_margin_0": round(p_at_zero, 5)},
            "holdout_ssd_native_margin0": compute_full_metrics(
                y_all[hold_ssd_mask],
                hold_probs,
                threshold=p_at_zero,
                groups=groups_all[hold_ssd_mask],
                missed_pain=missed_p,
                missed_no_pain=missed_n,
                extra_predicted_pain=extra_pain_native,
            ),
            "holdout_gt_native_margin0": compute_full_metrics(
                y_all[holdout_mask],
                gt_probs,
                threshold=p_at_zero,
                groups=groups_all[holdout_mask],
            ),
            "roboflow_valid_ssd_LEAKY_FOR_V1": compute_full_metrics(
                y_all[rf_valid_ssd_mask],
                rf_probs,
                threshold=p_at_zero,
                groups=groups_all[rf_valid_ssd_mask],
                missed_pain=rf_missed_p,
                missed_no_pain=rf_missed_n,
                extra_predicted_pain=rf_extra_pain,
                n_bootstrap=0,
            ),
        }

    # Equal-weight standardized ensemble of all 3 committed v1 models (calibrated on dev SSD)
    names = list(V1_MODELS.keys())
    dev_mat = np.stack([ssd_logits[k][dev_ssd_mask] for k in names], axis=1)
    means = dev_mat.mean(axis=0)
    stds = np.clip(dev_mat.std(axis=0), 1e-3, None)

    def blend(d: Dict[str, np.ndarray], mask: Optional[np.ndarray] = None) -> np.ndarray:
        cols = [((d[k][mask] if mask is not None else d[k]) - means[i]) / stds[i] for i, k in enumerate(names)]
        return np.mean(cols, axis=0)

    ens_dev = blend(ssd_logits, dev_ssd_mask)
    a_e, b_e = fit_platt_scaling(ens_dev, y_all[dev_ssd_mask])
    # Tune balanced-accuracy threshold on dev SSD
    dev_probs_e = sigmoid_np(a_e * ens_dev + b_e)
    best_th, best_bal = 0.5, -1.0
    for th in np.linspace(0.10, 0.85, 151):
        pred = (dev_probs_e >= th).astype(int)
        r1 = ((y_all[dev_ssd_mask] == 1) & (pred == 1)).sum() / max(1, (y_all[dev_ssd_mask] == 1).sum())
        r0 = ((y_all[dev_ssd_mask] == 0) & (pred == 0)).sum() / max(1, (y_all[dev_ssd_mask] == 0).sum())
        if 0.5 * (r1 + r0) > best_bal:
            best_bal = 0.5 * (r1 + r0)
            best_th = float(th)

    ens_hold_ssd = sigmoid_np(a_e * blend(ssd_logits, hold_ssd_mask) + b_e)
    ens_hold_gt = sigmoid_np(a_e * blend(gt_logits, holdout_mask) + b_e)
    ens_extra_hold = sigmoid_np(a_e * blend(extra_logits, extra_hold_mask) + b_e) if extra_hold_mask.any() else np.array([])
    missed_p = int(((~ssd_has_match) & holdout_mask & (y_all == 1)).sum())
    missed_n = int(((~ssd_has_match) & holdout_mask & (y_all == 0)).sum())

    results["models"]["v1_calibrated_ensemble"] = {
        "platt_dev_ssd": {"a": round(a_e, 5), "b": round(b_e, 5), "dev_bal_th": round(best_th, 4)},
        "holdout_ssd_at_0_5": compute_full_metrics(
            y_all[hold_ssd_mask],
            ens_hold_ssd,
            threshold=0.5,
            groups=groups_all[hold_ssd_mask],
            missed_pain=missed_p,
            missed_no_pain=missed_n,
            extra_predicted_pain=int((ens_extra_hold >= 0.5).sum()),
        ),
        "holdout_ssd_at_dev_bal_th": compute_full_metrics(
            y_all[hold_ssd_mask],
            ens_hold_ssd,
            threshold=best_th,
            groups=groups_all[hold_ssd_mask],
            missed_pain=missed_p,
            missed_no_pain=missed_n,
            extra_predicted_pain=int((ens_extra_hold >= best_th).sum()),
        ),
        "holdout_gt_at_0_5": compute_full_metrics(
            y_all[holdout_mask],
            ens_hold_gt,
            threshold=0.5,
            groups=groups_all[holdout_mask],
        ),
        "holdout_gt_at_dev_bal_th": compute_full_metrics(
            y_all[holdout_mask],
            ens_hold_gt,
            threshold=best_th,
            groups=groups_all[holdout_mask],
        ),
    }
    return results


def evaluate_v3_manifest(
    manifest_path: Path,
    cache: Dict[str, object],
    device: torch.device,
) -> Dict[str, object]:
    """Evaluate an exported pain-v3 manifest.json on holdout (SSD + GT) and Roboflow valid."""
    coco = cache["coco"]
    root: Path = coco["root"]
    records = coco["records"]
    y_all = coco["y"]
    groups_all = coco["groups"]
    holdout_mask = coco["holdout_mask"]
    ssd_has_match = cache["ssd_has_match"]
    ssd_boxes = cache["ssd_matched_boxes"]
    ssd_geom = cache["ssd_geom"]
    gt_geom = cache["gt_geom"]
    extra_dets = cache["extra_ssd_detections"]

    hold_ssd_idx = np.flatnonzero(holdout_mask & ssd_has_match)
    hold_gt_idx = np.flatnonzero(holdout_mask)
    rf_valid_mask = np.array([r["roboflow_split"] == "valid" for r in records], dtype=bool)
    rf_ssd_idx = np.flatnonzero(rf_valid_mask & ssd_has_match)
    rf_gt_idx = np.flatnonzero(rf_valid_mask)

    hold_ssd_items = [(records[i]["rel_path"], ssd_boxes[i].tolist(), ssd_geom[i]) for i in hold_ssd_idx]
    hold_gt_items = [(records[i]["rel_path"], records[i]["gt_box"], gt_geom[i]) for i in hold_gt_idx]
    extra_hold = [e for e in extra_dets if e["is_holdout"]]
    extra_hold_items = [(e["rel_path"], e["box"], np.array(e["geom"], dtype=np.float32)) for e in extra_hold]

    rf_ssd_items = [(records[i]["rel_path"], ssd_boxes[i].tolist(), ssd_geom[i]) for i in rf_ssd_idx]
    rf_gt_items = [(records[i]["rel_path"], records[i]["gt_box"], gt_geom[i]) for i in rf_gt_idx]
    extra_rf = [e for e in extra_dets if e["roboflow_split"] == "valid"]
    extra_rf_items = [(e["rel_path"], e["box"], np.array(e["geom"], dtype=np.float32)) for e in extra_rf]

    out_hold_ssd = run_v3_manifest_predict(manifest_path, root, hold_ssd_items, device)
    out_hold_gt = run_v3_manifest_predict(manifest_path, root, hold_gt_items, device)
    out_extra_hold = run_v3_manifest_predict(manifest_path, root, extra_hold_items, device) if extra_hold_items else None

    out_rf_ssd = run_v3_manifest_predict(manifest_path, root, rf_ssd_items, device)
    out_rf_gt = run_v3_manifest_predict(manifest_path, root, rf_gt_items, device)
    out_extra_rf = run_v3_manifest_predict(manifest_path, root, extra_rf_items, device) if extra_rf_items else None

    th = float(out_hold_ssd["threshold"])
    missed_p = int(((~ssd_has_match) & holdout_mask & (y_all == 1)).sum())
    missed_n = int(((~ssd_has_match) & holdout_mask & (y_all == 0)).sum())
    extra_pain_th = int((out_extra_hold["probs"] >= th).sum()) if out_extra_hold is not None else 0
    extra_pain_05 = int((out_extra_hold["probs"] >= 0.5).sum()) if out_extra_hold is not None else 0

    rf_missed_p = int(((~ssd_has_match) & rf_valid_mask & (y_all == 1)).sum())
    rf_missed_n = int(((~ssd_has_match) & rf_valid_mask & (y_all == 0)).sum())
    rf_extra_pain_th = int((out_extra_rf["probs"] >= th).sum()) if out_extra_rf is not None else 0

    # Also compute per-member holdout SSD metrics
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    per_member = {}
    a = float(manifest["calibration"]["a"])
    b = float(manifest["calibration"]["b"])
    for m_idx, spec in enumerate(manifest["models"]):
        m_probs = sigmoid_np(a * out_hold_ssd["per_model_logits"][m_idx] + b)
        per_member[spec["name"]] = compute_full_metrics(
            y_all[hold_ssd_idx],
            m_probs,
            threshold=th,
            groups=groups_all[hold_ssd_idx],
            missed_pain=missed_p,
            missed_no_pain=missed_n,
            n_bootstrap=500,
        )

    return {
        "manifest_path": str(manifest_path),
        "model_version": manifest.get("model_version"),
        "decision_threshold": th,
        "holdout_ssd_at_decision_th": compute_full_metrics(
            y_all[hold_ssd_idx],
            out_hold_ssd["probs"],
            threshold=th,
            groups=groups_all[hold_ssd_idx],
            missed_pain=missed_p,
            missed_no_pain=missed_n,
            extra_predicted_pain=extra_pain_th,
            abstain_mask=out_hold_ssd["abstain"],
        ),
        "holdout_ssd_at_0_5": compute_full_metrics(
            y_all[hold_ssd_idx],
            out_hold_ssd["probs"],
            threshold=0.5,
            groups=groups_all[hold_ssd_idx],
            missed_pain=missed_p,
            missed_no_pain=missed_n,
            extra_predicted_pain=extra_pain_05,
        ),
        "holdout_gt_at_decision_th": compute_full_metrics(
            y_all[hold_gt_idx],
            out_hold_gt["probs"],
            threshold=th,
            groups=groups_all[hold_gt_idx],
            abstain_mask=out_hold_gt["abstain"],
        ),
        "holdout_gt_at_0_5": compute_full_metrics(
            y_all[hold_gt_idx],
            out_hold_gt["probs"],
            threshold=0.5,
            groups=groups_all[hold_gt_idx],
        ),
        "per_member_holdout_ssd": per_member,
        "roboflow_valid_ssd_NOTE_FAMILY_OVERLAP": compute_full_metrics(
            y_all[rf_ssd_idx],
            out_rf_ssd["probs"],
            threshold=th,
            groups=groups_all[rf_ssd_idx],
            missed_pain=rf_missed_p,
            missed_no_pain=rf_missed_n,
            extra_predicted_pain=rf_extra_pain_th,
            abstain_mask=out_rf_ssd["abstain"],
            n_bootstrap=0,
        ),
        "roboflow_valid_gt_NOTE_FAMILY_OVERLAP": compute_full_metrics(
            y_all[rf_gt_idx],
            out_rf_gt["probs"],
            threshold=th,
            groups=groups_all[rf_gt_idx],
            abstain_mask=out_rf_gt["abstain"],
            n_bootstrap=0,
        ),
    }


def verify_manifest_cpu_and_cuda(manifest_path: Path) -> Dict[str, object]:
    """Smoke-test every TorchScript model in manifest.json on CPU and CUDA (if available)."""
    manifest_path = Path(manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    report = {"models": {}}
    devices = ["cpu"] + (["cuda"] if torch.cuda.is_available() else [])

    for spec in manifest["models"]:
        mpath = (manifest_path.parent / spec["path"]).resolve()
        size_mb = mpath.stat().st_size / (1024 * 1024)
        if size_mb >= 90.0:
            raise RuntimeError(f"Weight file exceeds 90 MB GitHub limit: {mpath} ({size_mb:.2f} MB)")
        sz = int(spec["input_size"])
        uses_geom = bool(spec.get("uses_geom", False))
        x_cpu = torch.randn(2, 3, sz, sz, dtype=torch.float32)
        g_cpu = torch.randn(2, 14, dtype=torch.float32)

        dev_outputs = {}
        dev_times_ms = {}
        for dev in devices:
            t0 = time.perf_counter()
            model = torch.jit.load(str(mpath), map_location=dev).eval()
            with torch.inference_mode():
                x = x_cpu.to(dev)
                g = g_cpu.to(dev)
                out = model(x, g) if uses_geom else model(x)
                if dev == "cuda":
                    torch.cuda.synchronize()
            elapsed = (time.perf_counter() - t0) * 1000.0
            if out.shape != (2, 1) or out.dtype != torch.float32 or not torch.isfinite(out).all():
                raise RuntimeError(
                    f"Contract violation on {dev} for {spec['name']}: shape={tuple(out.shape)} dtype={out.dtype}"
                )
            dev_outputs[dev] = out.detach().cpu().numpy()
            dev_times_ms[dev] = round(elapsed, 2)

        max_diff = 0.0
        if "cuda" in dev_outputs:
            max_diff = float(np.max(np.abs(dev_outputs["cpu"] - dev_outputs["cuda"])))
        report["models"][spec["name"]] = {
            "file": mpath.name,
            "size_mb": round(size_mb, 2),
            "devices_verified": devices,
            "load_and_infer_ms": dev_times_ms,
            "cpu_vs_cuda_max_abs_diff": round(max_diff, 5),
        }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True, help="Extracted cat pain COCO root")
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--force-cache", action="store_true")
    parser.add_argument("--eval-v1", action="store_true")
    parser.add_argument("--manifest", type=Path, help="Path to pain-v3 manifest.json to evaluate")
    parser.add_argument("--verify-runtime", action="store_true")
    parser.add_argument("--device", default="auto")
    parser.add_argument("--out", type=Path, help="Optional JSON output path")
    args = parser.parse_args()

    dev_str = "cuda" if (args.device == "auto" and torch.cuda.is_available()) else ("cpu" if args.device == "auto" else args.device)
    device = torch.device(dev_str)

    cache = build_or_load_cache(args.dataset, cache_dir=args.cache_dir, device=dev_str, force=args.force_cache)
    summary: Dict[str, object] = {
        "device": dev_str,
        "dataset_audit": cache["coco"]["audit"],
        "ssd_match_info": cache["ssd_match_info"],
    }
    if args.eval_v1:
        summary["v1_baselines"] = evaluate_v1_baselines(cache, device, cache_dir=args.cache_dir)
    if args.manifest:
        if args.verify_runtime:
            summary["runtime_verification"] = verify_manifest_cpu_and_cuda(args.manifest)
        summary["v3_evaluation"] = evaluate_v3_manifest(args.manifest, cache, device)

    text = json.dumps(summary, indent=2)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n", encoding="utf-8")
        print(f"Saved evaluation report to {args.out}", flush=True)
    else:
        print(text, flush=True)


if __name__ == "__main__":
    main()
