"""Ensemble calibration, evaluation, and pure-image inference for Cat Pain v2 models.

All ensemble weights and decision thresholds are calibrated strictly on the
internal calibration/OOF split (never fitted on the official validation set).
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

import numpy as np
from PIL import Image, ImageOps
import torch
from torchvision import transforms

from .coco_pain_training import (
    CatPainMultiTaskNet,
    IMAGENET_MEAN,
    IMAGENET_STD,
    ImageByteCache,
    compute_binary_metrics,
    compute_crop_box,
    find_best_threshold,
    load_catflw_index,
    load_coco_samples,
    predict_probs_tta,
    resolve_device,
    stratified_image_folds,
)


def load_v2_checkpoint(ckpt_path: Path, device: torch.device) -> Tuple[CatPainMultiTaskNet, Dict]:
    state = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    model = CatPainMultiTaskNet(
        backbone_name=state["backbone"],
        pretrained=False,
        dropout=float(state.get("dropout", 0.35)),
    )
    model.load_state_dict(state["state_dict"])
    model.to(device).eval()
    return model, state


def optimize_blend_weights(cal_probs_list: Sequence[np.ndarray], y_cal: np.ndarray) -> List[float]:
    """Grid-search simplex weights strictly on internal calibration split by ROC-AUC + PR-AUC."""
    n = len(cal_probs_list)
    if n == 1:
        return [1.0]
    best_w = [1.0 / n] * n
    best_score = -1.0

    def search(depth: int, remaining: int, current: List[int]):
        nonlocal best_w, best_score
        if depth == n - 1:
            ws = [c / 20.0 for c in current] + [remaining / 20.0]
            blended = sum(w * p for w, p in zip(ws, cal_probs_list))
            m = compute_binary_metrics(y_cal, blended, threshold=0.5)
            score = 0.55 * (m["roc_auc"] or 0.0) + 0.45 * (m["pr_auc"] or 0.0)
            if score > best_score:
                best_score = score
                best_w = ws
            return
        for step in range(remaining + 1):
            search(depth + 1, remaining - step, current + [step])

    search(0, 20, [])
    return best_w


@torch.inference_mode()
def predict_single_face(
    image_path: Path,
    bbox: Tuple[float, float, float, float],
    checkpoints: Sequence[Path],
    weights: Optional[Sequence[float]] = None,
    threshold: float = 0.5,
    device: Optional[torch.device] = None,
    use_tta: bool = True,
) -> Dict[str, object]:
    device = device or resolve_device("auto")
    if weights is None:
        weights = [1.0 / len(checkpoints)] * len(checkpoints)
    total_w = sum(weights)
    norm_w = [w / total_w for w in weights]

    with Image.open(image_path) as raw_img:
        img = ImageOps.exif_transpose(raw_img).convert("RGB")
    iw, ih = img.size
    norm = transforms.Normalize(IMAGENET_MEAN, IMAGENET_STD)
    to_t = transforms.ToTensor()

    model_probs = []
    landmarks_orig_px = None
    for idx, ckpt_path in enumerate(checkpoints):
        model, meta = load_v2_checkpoint(Path(ckpt_path), device)
        sz = int(meta["image_size"])
        pad = float(meta["padding"])
        paddings = [pad, max(0.06, pad - 0.06), pad + 0.08] if use_tta else [pad]
        flips = [False, True] if use_tta else [False]
        p_sum = 0.0
        views = 0
        for p_cur in paddings:
            cx1, cy1, cx2, cy2 = compute_crop_box(bbox, iw, ih, padding=p_cur)
            ix1, iy1, ix2, iy2 = int(math.floor(cx1)), int(math.floor(cy1)), int(math.ceil(cx2)), int(math.ceil(cy2))
            base_crop = img.crop((ix1, iy1, ix2, iy2)).resize((sz, sz), Image.Resampling.BICUBIC)
            for do_flip in flips:
                crop = ImageOps.mirror(base_crop) if do_flip else base_crop
                x = norm(to_t(crop)).unsqueeze(0).to(device)
                logit, lm = model(x)
                p_sum += float(torch.sigmoid(logit).item())
                views += 1
                if idx == 0 and p_cur == pad and not do_flip:
                    pts = lm.cpu().numpy().reshape(48, 2)
                    cw, ch = max(1.0, float(ix2 - ix1)), max(1.0, float(iy2 - iy1))
                    landmarks_orig_px = [[round(float(ix1 + px * cw), 2), round(float(iy1 + py * ch), 2)] for px, py in pts]
        model_probs.append(p_sum / max(1, views))

    prob = float(sum(w * p for w, p in zip(norm_w, model_probs)))
    return {
        "predicted_label": "pain" if prob >= threshold else "no_pain",
        "pain_probability": round(prob, 5),
        "threshold": round(float(threshold), 4),
        "per_model_probabilities": [round(p, 5) for p in model_probs],
        "weights": [round(w, 4) for w in norm_w],
        "landmarks_48": landmarks_orig_px,
        "clinical_validation": False,
        "note": "Research binary pain model trained on cat pain COCO + CatFLW; not a veterinary diagnosis.",
    }


def main():
    parser = argparse.ArgumentParser(description="Calibrate and evaluate Cat Pain v2 ensemble")
    parser.add_argument("--coco", required=True)
    parser.add_argument("--catflw", default="")
    parser.add_argument("--checkpoints", nargs="+", required=True)
    parser.add_argument("--out", default="artifacts/pain-coco-v2/ensemble_report.json")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--device", default="auto")
    args = parser.parse_args()

    device = resolve_device(args.device)
    catflw_idx = load_catflw_index(Path(args.catflw) if args.catflw else None)
    train_s = load_coco_samples(Path(args.coco), "train", catflw_idx)
    valid_s = load_coco_samples(Path(args.coco), "valid", catflw_idx)
    cache = ImageByteCache(train_s + valid_s)
    _, cal_sub = stratified_image_folds(train_s, n_folds=6, seed=args.seed)[0]
    y_cal = np.array([s.label for s in cal_sub], dtype=int)
    y_valid = np.array([s.label for s in valid_s], dtype=int)

    cal_list, valid_list, names = [], [], []
    per_model = {}
    for ckpt_str in args.checkpoints:
        ckpt_path = Path(ckpt_str)
        model, meta = load_v2_checkpoint(ckpt_path, device)
        name = f"{meta['backbone']}_{ckpt_path.stem}"
        names.append(name)
        sz, pad = int(meta["image_size"]), float(meta["padding"])
        cal_p, cal_lm = predict_probs_tta(model, cal_sub, cache, device, sz, pad, batch_size=32, use_tta=True)
        val_p, val_lm = predict_probs_tta(model, valid_s, cache, device, sz, pad, batch_size=32, use_tta=True)
        cal_list.append(cal_p)
        valid_list.append(val_p)
        th_m = find_best_threshold(y_cal, cal_p, metric="accuracy")
        per_model[name] = {
            "cal_threshold": th_m,
            "valid_at_0_5": compute_binary_metrics(y_valid, val_p, 0.5),
            "valid_at_cal_th": compute_binary_metrics(y_valid, val_p, th_m),
            "valid_landmark_error": round(val_lm, 5),
        }
        print(
            f"[{name}] valid acc@0.5={per_model[name]['valid_at_0_5']['accuracy']*100:.2f}% "
            f"| acc@cal={per_model[name]['valid_at_cal_th']['accuracy']*100:.2f}% "
            f"| auc={per_model[name]['valid_at_0_5']['roc_auc']:.4f} "
            f"| pr_auc={per_model[name]['valid_at_0_5']['pr_auc']:.4f} "
            f"| lm={val_lm:.4f}",
            flush=True,
        )

    weights = optimize_blend_weights(cal_list, y_cal)
    ens_cal = sum(w * p for w, p in zip(weights, cal_list))
    ens_val = sum(w * p for w, p in zip(weights, valid_list))
    th_acc = find_best_threshold(y_cal, ens_cal, metric="accuracy")
    th_f1 = find_best_threshold(y_cal, ens_cal, metric="macro_f1")

    # Equal-weight comparison too
    eq_cal = np.mean(cal_list, axis=0)
    eq_val = np.mean(valid_list, axis=0)
    th_eq = find_best_threshold(y_cal, eq_cal, metric="accuracy")

    report = {
        "checkpoints": args.checkpoints,
        "models": names,
        "calibrated_weights": dict(zip(names, [round(w, 4) for w in weights])),
        "cal_threshold_accuracy": th_acc,
        "cal_threshold_macro_f1": th_f1,
        "per_model": per_model,
        "ensemble_cal_metrics": compute_binary_metrics(y_cal, ens_cal, th_acc),
        "ensemble_valid_at_0_5": compute_binary_metrics(y_valid, ens_val, 0.5),
        "ensemble_valid_at_cal_acc_th": compute_binary_metrics(y_valid, ens_val, th_acc),
        "ensemble_valid_at_cal_f1_th": compute_binary_metrics(y_valid, ens_val, th_f1),
        "equal_weight_valid_at_cal_acc_th": compute_binary_metrics(y_valid, eq_val, th_eq),
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print("\n=== ENSEMBLE REPORT ===", flush=True)
    print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
