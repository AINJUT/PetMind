"""Train a COCO-only face detector, then evaluate a frozen checkpoint.

Use 'fit' to tune on fold 0 of COCO train and refit on all retained train
images. Use 'valid' separately, after freezing. A PIL image can be passed
to CleanSSD(".../selected.pt").detect(image) without the training files.
"""

from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
from pathlib import Path
import random
import time

import numpy as np
from PIL import Image, ImageEnhance, ImageOps
import torch
from torch import nn
from torchvision.models.detection import ssdlite320_mobilenet_v3_large
from torchvision.transforms.functional import to_tensor


PRETRAINED_SHA256 = "a79551df90c79834bcd3bb3845ef9d966b5449a3a9b2833ae8404778ca5d65d2"
ARCHITECTURE = "ssdlite320_mobilenet_v3_large_catface_v1"
DEFAULT_OUT = Path("artifacts/pain-v4/detector")
DEVELOPMENT_FOLD = 0
THRESHOLDS = tuple(i / 100 for i in range(10, 91, 5))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save_json(path, value):
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    tmp.replace(path)


def save_checkpoint(path, model, data):
    tmp = path.with_suffix(".pt.tmp")
    torch.save(dict(data, architecture=ARCHITECTURE,
                    model_state={k: v.detach().cpu() for k, v in model.state_dict().items()}), tmp)
    tmp.replace(path)


def build_model(pretrained=None):
    model = ssdlite320_mobilenet_v3_large(
        weights=None, weights_backbone=None, num_classes=91 if pretrained else 2,
        score_thresh=0.03, nms_thresh=0.45, detections_per_img=20, topk_candidates=100,
    )
    if pretrained:
        if sha(pretrained) != PRETRAINED_SHA256:
            raise ValueError("Expected the official torchvision SSDLite320 COCO initializer")
        model.load_state_dict(torch.load(pretrained, map_location="cpu", weights_only=True))
        # Keep COCO background and cat outputs per anchor before learning face boxes.
        head = model.head.classification_head
        for block in head.module_list:
            base = block[-1]
            indices = [anchor * 91 + c for anchor in range(base.out_channels // 91) for c in (0, 17)]
            new = nn.Conv2d(base.in_channels, len(indices), base.kernel_size,
                            stride=base.stride, padding=base.padding)
            with torch.no_grad():
                new.weight.copy_(base.weight[indices])
                new.bias.copy_(base.bias[indices])
            block[-1] = new
        head.num_columns = 2
    return model


def filtered(prediction, size, threshold):
    w, h = size
    result = []
    for box, score, label in zip(prediction["boxes"], prediction["scores"], prediction["labels"]):
        if label != 1 or not math.isfinite(score) or score < threshold:
            continue
        clipped = np.clip(box, 0, [w, h, w, h])
        if (np.isfinite(clipped).all() and clipped[2] - clipped[0] >= 8
                and clipped[3] - clipped[1] >= 8):
            result.append(np.rint(clipped).astype(int).tolist())
    return result


class CleanSSD:
    def __init__(self, path=DEFAULT_OUT / "selected.pt", device="cpu"):
        self.path = Path(path)
        checkpoint = torch.load(path, weights_only=True, map_location="cpu")
        if (checkpoint["architecture"] != ARCHITECTURE
                or checkpoint.get("pretrained_sha256") != PRETRAINED_SHA256
                or not 0 < checkpoint["threshold"] < 1):
            raise ValueError("Unexpected V4 detector or threshold")
        self.threshold = checkpoint["threshold"]
        self.model_version = checkpoint["model_version"]
        self.training_fingerprint = checkpoint["dataset_fingerprint"]
        self.device = device
        self.model = build_model()
        self.model.load_state_dict(checkpoint["model_state"])
        self.model.to(device).eval()

    @torch.inference_mode()
    def detect(self, image):
        image = ImageOps.exif_transpose(image).convert("RGB")
        raw = self.model([to_tensor(image).to(self.device)])[0]
        return filtered({k: v.cpu().numpy() for k, v in raw.items()}, image.size, self.threshold)


def group_faces(rows, split):
    """Keep every face in an image together and ignore all landmarks, pain labels and legacy SSD boxes."""
    if split not in ("train", "valid"):
        raise ValueError("Unknown split")
    images, groups, folds = {}, {}, {}
    for r in rows:
        path, fold = Path(r["image_path"]), r["fold"]
        if r["split"] != split or path.parent.name != split:
            raise ValueError("Input is outside its split")
        if split == "train":
            if fold not in (-1, 0, 1, 2, 3, 4):
                raise ValueError("Unexpected train fold")
            if folds.setdefault(path.name, fold) != fold:
                raise ValueError("Faces in one image span folds")
            if fold == -1:
                continue
            if groups.setdefault(r["group"], fold) != fold:
                raise ValueError("Group appears in multiple train folds")
        elif fold != -1:
            raise ValueError("Valid image has a train fold")
        size = (r["width"], r["height"])
        photo = images.setdefault(path.name, dict(path=path, size=size, fold=fold, boxes=[]))
        if photo["size"] != size or photo["path"] != path:
            raise ValueError("Inconsistent image information")
        x, y, w, h = r["bbox"]
        if not (0 <= x < w <= size[0] and 0 <= y < h <= size[1]):
            raise ValueError("Out-of-bounds face annotation")
        photo["boxes"].append(r["bbox"])
    return list(images.values())


def read_split(root, split):
    manifest = root / f"{split}.jsonl"
    expected = json.loads((root / "audit.json").read_text())[split]
    if sha(manifest) != expected["manifest_sha256"]:
        raise ValueError("Manifest changed after audit")
    rows = [json.loads(line) for line in manifest.read_text().splitlines()]
    paths = list(dict.fromkeys(Path(r["image_path"]) for r in rows))
    if any(p.parent.name != split for p in paths):
        raise ValueError("Invalid split location")
    fingerprint = hashlib.sha256("".join(map(sha, paths)).encode()).hexdigest()
    if fingerprint != expected["cohort_sha256"]:
        raise ValueError("Image bytes changed after audit")
    photos = group_faces(rows, split)
    if sum(len(p["boxes"]) for p in photos) != expected["kept_boxes"]:
        raise ValueError("Kept box count changed")
    return photos, expected["manifest_sha256"]


def load_image(photo):
    with Image.open(photo["path"]) as src:
        rgb = ImageOps.exif_transpose(src).convert("RGB")
    if rgb.size != photo["size"]:
        raise ValueError(f"Image size mismatch: {photo['path']}")
    return rgb


def cache_image(photo):
    return load_image(photo).resize((320, 320), Image.Resampling.BILINEAR)


def prepare_boxes(photo, flip):
    w, h = photo["size"]
    boxes = np.asarray(photo["boxes"], dtype=np.float32) * np.array([320 / w, 320 / h] * 2, dtype=np.float32)
    if flip:
        boxes[:, [0, 2]] = 320 - boxes[:, [2, 0]]
    return torch.from_numpy(boxes)


def augment(photo, rng):
    image = photo["resized"]
    flip = rng.random() < 0.5
    if flip:
        image = ImageOps.mirror(image)
    image = ImageEnhance.Brightness(image).enhance(rng.uniform(0.75, 1.25))
    image = ImageEnhance.Contrast(image).enhance(rng.uniform(0.8, 1.2))
    boxes = prepare_boxes(photo, flip)
    return to_tensor(image), {"boxes": boxes, "labels": torch.ones(len(boxes), dtype=torch.long)}


def batches(photos, size):
    if len(photos) < 2 or size < 2:
        raise ValueError("BatchNorm requires at least two images")
    for i in range(0, len(photos), size):
        remaining = len(photos) - i
        if remaining == size + 1:
            yield photos[i:]
            return
        yield photos[i:i + size]


def iou(a, b):
    x, y, r, s = a
    l, t, u, v = b
    overlap = max(0, min(r, u) - max(x, l)) * max(0, min(s, v) - max(y, t))
    return overlap / max(1e-6, (r - x) * (s - y) + (u - l) * (v - t) - overlap)


def score(photos, boxes):
    """Apply service's single-face rule, matching at most one target per image."""
    counts = Counter()
    total_iou = 0.0
    for p in photos:
        detections = boxes[p["path"].name]
        if len(detections) != 1:
            counts["no_face" if not detections else "multiple_faces"] += 1
            continue
        overlap = max(iou(detections[0], b) for b in p["boxes"])
        counts["matched" if overlap >= 0.5 else "wrong_single"] += 1
        total_iou += overlap
    n = sum(len(p["boxes"]) for p in photos)
    return {k: counts[k] for k in ("matched", "no_face", "multiple_faces", "wrong_single")} | {
        "images": len(photos), "targets": n, "coverage": counts["matched"] / n,
        "mean_single_iou_per_photo": total_iou / len(photos),
    }


def selection_key(trial):
    return (trial["matched"], -trial["wrong_single"], trial["mean_single_iou_per_photo"],
            -abs(trial["threshold"] - 0.5))


@torch.inference_mode()
def development(model, photos, device, batch_size):
    model.eval()
    predictions = []
    for chunk in batches(photos, batch_size):
        raw = model([to_tensor(load_image(p)).to(device) for p in chunk])
        predictions.extend({k: v.cpu().numpy() for k, v in pred.items()} for pred in raw)
    trials, boxes = [], {}
    for threshold in THRESHOLDS:
        boxes[threshold] = {p["path"].name: filtered(pred, p["size"], threshold)
                            for p, pred in zip(photos, predictions)}
        trials.append(dict(threshold=threshold, **score(photos, boxes[threshold])))
    selected = max(trials, key=selection_key)
    return selected, trials, boxes[selected["threshold"]]


def train_stage(args, train, dev, fingerprint, frozen=None):
    refit = frozen is not None
    stage = "refit" if refit else "development"
    if (not refit and any(p["fold"] == DEVELOPMENT_FOLD for p in train)) or any(p["fold"] < 0 for p in train):
        raise ValueError("Disallowed train fold")
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    rng = random.Random(args.seed)
    start = time.monotonic()
    model = build_model(args.pretrained).to(args.device)
    optimizer = torch.optim.AdamW([{"params": model.backbone.parameters(), "lr": 0.0001},
                                   {"params": model.head.parameters(), "lr": 0.0005}], weight_decay=0.0001)
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs, eta_min=1e-5)
    rounds = frozen["epoch"] if refit else args.epochs
    best, history = None, []
    metadata = dict(dataset_fingerprint=fingerprint, pretrained_sha256=PRETRAINED_SHA256,
                    model_version=f"catface-v4-{fingerprint[:10]}-{stage}", fit_split="train",
                    training_count=len(train), training_boxes=sum(len(p["boxes"]) for p in train),
                    seed=args.seed, selection_split="COCO train fold 0",
                    validation_count=frozen["images"] if refit else len(dev),
                    test_used_for_selection=False, batch_size=args.batch_size, schedule_epochs=args.epochs)
    save_json(args.out / f"{stage}_images.json", [p["path"].name for p in train])
    print(stage, metadata, flush=True)
    for epoch in range(1, rounds + 1):
        model.train()
        order = train.copy()
        rng.shuffle(order)
        losses = []
        for step, chunk in enumerate(batches(order, args.batch_size), 1):
            image_targets = [augment(p, rng) for p in chunk]
            images = [im.to(args.device) for im, _ in image_targets]
            targets = [{k: v.to(args.device) for k, v in tar.items()} for _, tar in image_targets]
            optimizer.zero_grad(set_to_none=True)
            loss = sum(model(images, targets).values())
            scalar = float(loss.detach().cpu())
            if not math.isfinite(scalar):
                raise ValueError("Nonfinite detection loss")
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 10)
            optimizer.step()
            losses.append(scalar)
            if step == 1 or step % 40 == 0:
                print(stage, epoch, step, round(scalar, 4), flush=True)
        scheduler.step()
        entry = dict(epoch=epoch, loss=sum(losses) / len(losses))
        if not refit:
            trial, trials, boxes = development(model, dev, args.device, args.batch_size)
            entry.update(trial)
            if best is None or selection_key(entry) > selection_key(best):
                best = entry.copy()
                path = args.out / "development.pt"
                save_checkpoint(path, model, dict(metadata, threshold=trial["threshold"],
                                                  best_epoch=epoch, validation=best))
                save_json(args.out / "fold0_ssd.json", dict(sha256=sha(path), version=metadata["model_version"],
                                                             boxes=boxes))
                save_json(args.out / "threshold_trials.json", trials)
        entry["elapsed_seconds"] = time.monotonic() - start
        history.append(entry)
        save_json(args.out / f"{stage}_history.json", history)
        print(json.dumps(entry), flush=True)
        if not refit and epoch - best["epoch"] >= args.patience:
            break
    if refit:
        save_checkpoint(args.out / "selected.pt", model, dict(metadata, threshold=frozen["threshold"],
                                                             best_epoch=rounds, validation=frozen))
    return best


def fit(args):
    source_sha256 = sha(__file__)
    if args.epochs < 1 or args.patience < 1 or args.batch_size < 2 or not args.pretrained:
        raise ValueError("Check training options and provide --pretrained")
    if (args.out / "frozen.json").exists():
        raise ValueError("Output is frozen. Use a different directory for a new experiment.")
    if sha(args.pretrained) != PRETRAINED_SHA256:
        raise ValueError("Only the official COCO initializer is accepted")
    photos, fingerprint = read_split(args.alignment, "train")
    dev = [p for p in photos if p["fold"] == DEVELOPMENT_FOLD]
    train = [p for p in photos if p["fold"] != DEVELOPMENT_FOLD]
    if not train or not dev:
        raise ValueError("Missing fold 0 development images or training images")
    with ThreadPoolExecutor(max_workers=3) as pool:
        for photo, resized in zip(photos, pool.map(cache_image, photos)):
            photo["resized"] = resized
    best = train_stage(args, train, dev, fingerprint)
    save_json(args.out / "selection.json", best)
    if args.device == "mps":
        torch.mps.empty_cache()
    train_stage(args, photos, [], fingerprint, frozen=best)
    path = args.out / "selected.pt"
    detector = CleanSSD(path, device="cpu")
    frozen = dict(sha256=sha(path), version=detector.model_version, threshold=detector.threshold,
                  detector_source_sha256=source_sha256, dataset_fingerprint=fingerprint,
                  pretrained_sha256=PRETRAINED_SHA256, selection=best,
                  train_photos=len(photos), train_boxes=sum(len(p["boxes"]) for p in photos),
                  device=args.device, seed=args.seed, schedule_epochs=args.epochs, batch_size=args.batch_size,
                  test_used_for_selection=False)
    save_json(args.out / "frozen.json", frozen)
    print("frozen", json.dumps(frozen), flush=True)


def valid(args):
    frozen = json.loads((args.out / "frozen.json").read_text())
    path = args.out / "selected.pt"
    if frozen["sha256"] != sha(path) or frozen["detector_source_sha256"] != sha(__file__):
        raise ValueError("Detector or source changed after freeze")
    detector = CleanSSD(path, device=args.device)
    if detector.threshold != frozen["threshold"] or detector.training_fingerprint != frozen["dataset_fingerprint"]:
        raise ValueError("Mismatched frozen configuration")
    photos, fingerprint = read_split(args.alignment, "valid")
    boxes = {}
    for index, p in enumerate(photos, 1):
        boxes[p["path"].name] = detector.detect(load_image(p))
        if index % 100 == 0:
            print("valid", index, flush=True)
    save_json(args.out / "valid_ssd.json", dict(sha256=frozen["sha256"], version=detector.model_version,
                                                boxes=boxes))
    result = dict(**score(photos, boxes), valid_fingerprint=fingerprint, device=args.device,
                  threshold=detector.threshold, detector_sha256=frozen["sha256"],
                  valid_boxes_sha256=sha(args.out / "valid_ssd.json"))
    save_json(args.out / "valid_metrics.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["fit", "valid"])
    parser.add_argument("--pretrained", type=Path)
    parser.add_argument("--alignment", type=Path, default=Path("artifacts/pain-v4/alignment"))
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--device", choices=["cpu", "mps", "cuda"], default="cpu")
    parser.add_argument("--seed", type=int, default=20261221)
    parser.add_argument("--epochs", type=int, default=16)
    parser.add_argument("--patience", type=int, default=6)
    parser.add_argument("--batch-size", type=int, default=16)
    args = parser.parse_args()
    torch.set_num_threads(3)
    args.out.mkdir(parents=True, exist_ok=True)
    (fit if args.stage == "fit" else valid)(args)
