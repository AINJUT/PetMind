"""Local, non-commercial CatFLW landmark training with grouped holdout splits.

The resulting model predicts 48 normalized landmarks from a known face crop.
It does not detect cats, verify landmark quality, or infer pain.
"""

import argparse
import hashlib
import json
import math
import os
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence, Tuple


@dataclass(frozen=True)
class CatFLWRecord:
    image_path: Path
    group: str
    box: Tuple[float, float, float, float]
    pixel_points: Tuple[Tuple[float, float], ...]
    points: Tuple[Tuple[float, float], ...]


def normalize_points(points: Sequence[Sequence[float]], box: Sequence[float]) -> Tuple[Tuple[float, float], ...]:
    if len(points) != 48:
        raise ValueError("CatFLW requires exactly 48 landmarks")
    if len(box) != 4 or not all(math.isfinite(value) for value in box):
        raise ValueError("invalid face box")
    x1, y1, x2, y2 = box
    if x2 <= x1 or y2 <= y1:
        raise ValueError("invalid face box")
    normalized = []
    for point in points:
        if len(point) != 2 or not all(math.isfinite(value) for value in point):
            raise ValueError("invalid landmark")
        x = (point[0] - x1) / (x2 - x1)
        y = (point[1] - y1) / (y2 - y1)
        if not 0 <= x <= 1 or not 0 <= y <= 1:
            raise ValueError("landmark outside face box")
        normalized.append((x, y))
    return tuple(normalized)


def load_records(dataset_root: Path) -> List[CatFLWRecord]:
    dataset_root = Path(dataset_root)
    labels = sorted((dataset_root / "labels").glob("*.json"))
    if not labels:
        raise ValueError("CatFLW labels not found")
    records = []
    for label_path in labels:
        image_path = dataset_root / "images" / (label_path.stem + ".png")
        if not image_path.is_file():
            raise ValueError("missing image for {}".format(label_path.name))
        data = json.loads(label_path.read_text(encoding="utf-8"))
        box = tuple(float(value) for value in data["bounding_boxes"])
        raw_points = tuple(tuple(float(value) for value in point) for point in data["labels"])
        points = normalize_points(raw_points, box)
        records.append(CatFLWRecord(
            image_path=image_path,
            group=label_path.stem.rsplit("_", 1)[0],
            box=box,
            pixel_points=raw_points,
            points=points,
        ))
    return records


def split_records(records: Sequence[CatFLWRecord]) -> Dict[str, List[CatFLWRecord]]:
    """Keep variants with the same filename stem family in one partition."""
    partitions = {"train": [], "val": [], "test": []}
    for record in records:
        digest = hashlib.sha256(("PetMind-CatFLW-v1:" + record.group).encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:8], "big") % 100
        name = "train" if bucket < 70 else "val" if bucket < 85 else "test"
        partitions[name].append(record)
    if any(not items for items in partitions.values()):
        raise ValueError("dataset split requires train, val and test samples")
    return partitions


def crop_target(record):
    """Share the actual integer crop frame across training and baseline metrics."""
    box = (math.floor(record.box[0]), math.floor(record.box[1]),
           math.ceil(record.box[2]), math.ceil(record.box[3]))
    return box, normalize_points(record.pixel_points, box)


def jitter_crop_target(record, image_size, rng, fraction=0.1):
    """Perturb each crop edge, retaining every labelled point and image bounds.

    Recompute targets in the perturbed frame so manual crop variation does not
    teach the model contradictory coordinates. No flips: landmark indices
    have left/right semantics that require an explicit permutation.
    """
    if not math.isfinite(fraction) or not 0 <= fraction <= 0.25:
        raise ValueError("crop jitter must be between 0 and 0.25")
    original, _ = crop_target(record)
    width, height = image_size
    if not (0 <= original[0] < original[2] <= width and
            0 <= original[1] < original[3] <= height):
        raise ValueError("training face box outside image")
    if fraction == 0:
        return crop_target(record)
    x1, y1, x2, y2 = original
    xs, ys = zip(*record.pixel_points)
    dx, dy = (x2 - x1) * fraction, (y2 - y1) * fraction
    box = (
        max(0, math.floor(min(x1 + rng.uniform(-dx, dx), min(xs)))),
        max(0, math.floor(min(y1 + rng.uniform(-dy, dy), min(ys)))),
        min(width, math.ceil(max(x2 + rng.uniform(-dx, dx), max(xs)))),
        min(height, math.ceil(max(y2 + rng.uniform(-dy, dy), max(ys)))),
    )
    return box, normalize_points(record.pixel_points, box)


def train(dataset_root: Path, output_dir: Path, *, epochs: int = 8, batch_size: int = 32, image_size: int = 160, initial_checkpoint: Path = None, crop_jitter: float = 0.1) -> dict:
    import torch
    from PIL import Image
    from torch import nn
    from torch.utils.data import DataLoader, Dataset
    from torchvision import transforms
    from torchvision.models import MobileNet_V3_Small_Weights
    from petmind.ai.catflw_model import ARCHITECTURE, make_model, set_finetuning_mode

    if epochs < 1 or batch_size < 1 or image_size < 64:
        raise ValueError("invalid training settings")
    if not math.isfinite(crop_jitter) or not 0 <= crop_jitter <= 0.25:
        raise ValueError("crop jitter must be between 0 and 0.25")
    records = load_records(dataset_root)
    partitions = split_records(records)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    torch.manual_seed(42)
    crop_rng = random.Random(42)
    torch.set_num_threads(min(8, os.cpu_count() or 1))
    weights = MobileNet_V3_Small_Weights.DEFAULT
    normalizer = transforms.Normalize(mean=(0.485, 0.456, 0.406), std=(0.229, 0.224, 0.225))

    class FaceCrops(Dataset):
        def __init__(self, items, augment):
            self.items = items
            self.augment = augment
            self.transform = transforms.Compose([
                transforms.Resize((image_size, image_size)),
                transforms.ColorJitter(brightness=0.15, contrast=0.15, saturation=0.1) if augment else transforms.Lambda(lambda image: image),
                transforms.ToTensor(), normalizer,
            ])

        def __len__(self):
            return len(self.items)

        def __getitem__(self, index):
            record = self.items[index]
            with Image.open(record.image_path) as source:
                image = source.convert("RGB")
                crop_box, target = jitter_crop_target(
                    record, image.size, crop_rng, crop_jitter if self.augment else 0)
                crop = image.crop(crop_box)
            return self.transform(crop), torch.tensor(target, dtype=torch.float32).flatten()

    loaders = {
        name: DataLoader(FaceCrops(items, name == "train"), batch_size=batch_size, shuffle=name == "train", num_workers=0)
        for name, items in partitions.items()
    }
    initial_state = None
    if initial_checkpoint is not None:
        initial_state = torch.load(initial_checkpoint, map_location="cpu", weights_only=True)
        if initial_state.get("architecture") != ARCHITECTURE or initial_state.get("image_size") != image_size:
            raise ValueError("initial checkpoint architecture or image size does not match training")
        if Path(initial_checkpoint).resolve() == (output_dir / "catflw_landmarks.pt").resolve():
            raise ValueError("use a new output directory to preserve the initial checkpoint")
    model = make_model(pretrained=initial_state is None)
    if initial_state is not None:
        model.load_state_dict(initial_state["state_dict"])
    set_finetuning_mode(model)
    device = torch.device("mps" if torch.backends.mps.is_available() else "cpu")
    model.to(device)
    optimizer = torch.optim.AdamW([
        {"params": [parameter for parameter in model.features.parameters() if parameter.requires_grad], "lr": 0.0001},
        {"params": model.head.parameters(), "lr": 0.0005},
    ], weight_decay=0.01)
    loss_fn = nn.SmoothL1Loss(beta=0.02)

    def evaluate(loader):
        model.eval()
        loss_sum = error_sum = count = 0
        with torch.no_grad():
            for images, targets in loader:
                images, targets = images.to(device), targets.to(device)
                predicted = torch.sigmoid(model(images))
                loss_sum += loss_fn(predicted, targets).item() * images.shape[0]
                error = torch.linalg.vector_norm((predicted - targets).reshape(-1, 48, 2), dim=2).mean(dim=1)
                error_sum += error.sum().item()
                count += images.shape[0]
        return {"loss": loss_sum / count, "mean_normalized_point_error": error_sum / count}

    best = float("inf")
    history = []
    checkpoint = output_dir / "catflw_landmarks.pt"
    initial_validation = None
    if initial_state is not None:
        initial_validation = evaluate(loaders["val"])
        best = initial_validation["mean_normalized_point_error"]
        history.append({"epoch": 0, "validation": initial_validation})
        torch.save({**initial_state, "epoch": 0, "validation_error": best}, checkpoint)
    for epoch in range(1, epochs + 1):
        set_finetuning_mode(model)
        for images, targets in loaders["train"]:
            images, targets = images.to(device), targets.to(device)
            optimizer.zero_grad(set_to_none=True)
            predicted = torch.sigmoid(model(images))
            loss = loss_fn(predicted, targets)
            loss.backward()
            optimizer.step()
        validation = evaluate(loaders["val"])
        history.append({"epoch": epoch, "validation": validation})
        print("epoch={} val_error={:.5f} val_loss={:.5f}".format(
            epoch, validation["mean_normalized_point_error"], validation["loss"]), flush=True)
        if validation["mean_normalized_point_error"] < best:
            best = validation["mean_normalized_point_error"]
            torch.save({
                "state_dict": model.state_dict(), "image_size": image_size,
                "architecture": ARCHITECTURE, "epoch": epoch,
                "validation_error": best, "training_dataset": "CatFLW CC BY-NC 4.0",
            }, checkpoint)

    best_state = torch.load(checkpoint, map_location=device, weights_only=True)
    model.load_state_dict(best_state["state_dict"])
    test_metrics = evaluate(loaders["test"])
    import numpy as np
    average_face = np.mean([crop_target(record)[1] for record in partitions["train"]], axis=0)
    baseline_error = float(np.mean([
        np.linalg.norm(np.asarray(crop_target(record)[1]) - average_face, axis=1).mean()
        for record in partitions["test"]
    ]))
    report = {
        "dataset": "CatFLW", "dataset_license": "CC BY-NC 4.0",
        "total_samples": len(records),
        "split_samples": {name: len(items) for name, items in partitions.items()},
        "split_groups": {name: len({record.group for record in items}) for name, items in partitions.items()},
        "split_method": "SHA256 filename family, seed PetMind-CatFLW-v1; not verified cat identity",
        "architecture": best_state["architecture"], "pretrained_backbone": str(weights),
        "epochs_requested": epochs, "best_epoch": best_state["epoch"],
        "device": str(device), "validation": next(item["validation"] for item in history if item["epoch"] == best_state["epoch"]),
        "initial_checkpoint_sha256": hashlib.sha256(Path(initial_checkpoint).read_bytes()).hexdigest() if initial_checkpoint else None,
        "initial_validation": initial_validation,
        "frozen_backbone_batchnorm": True,
        "seed": 42,
        "image_size": image_size,
        "batch_size": batch_size,
        "crop_jitter": crop_jitter,
        "holdout_test": test_metrics, "history": history,
        "mean_face_baseline_test_error": baseline_error,
        "beats_mean_face_baseline": test_metrics["mean_normalized_point_error"] < baseline_error,
        "metric_note": "Mean Euclidean error in integer-crop-normalized coordinates, shared with baseline; not the paper's NME or pain accuracy.",
        "evaluation_note": "This repository used the same holdout for iterative model development; treat it as an internal benchmark, not an untouched external test.",
        "capability_note": "Known-face-crop 48-point regression only; no face absence, multi-cat, quality confidence, FGS or pain model.",
    }
    (output_dir / "training_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main():
    parser = argparse.ArgumentParser(description="Train a local CatFLW 48-point landmark model")
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=8)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--image-size", type=int, default=160)
    parser.add_argument("--initial-checkpoint", type=Path, help="Fine-tune existing spatial weights; use a new output directory")
    parser.add_argument("--crop-jitter", type=float, default=0.1, help="Training crop-edge jitter fraction, 0 to 0.25")
    args = parser.parse_args()
    report = train(args.dataset, args.output, epochs=args.epochs, batch_size=args.batch_size, image_size=args.image_size, initial_checkpoint=args.initial_checkpoint, crop_jitter=args.crop_jitter)
    print("test_error={:.5f}".format(report["holdout_test"]["mean_normalized_point_error"]))


if __name__ == "__main__":
    main()
