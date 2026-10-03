"""Compare fixed original/jittered crop benchmarks without training on holdouts."""
import argparse
import hashlib
import json
import random
from pathlib import Path

from .catflw_training import crop_target, jitter_crop_target, load_records, split_records


def evaluate_checkpoint(checkpoint, records, *, jitter=0.1):
    import numpy as np
    import torch
    from PIL import Image
    from torchvision import transforms
    from .catflw_inference import CatFLWLandmarks

    torch.set_num_threads(4)
    predictor = CatFLWLandmarks(checkpoint)
    transform = transforms.Compose([
        transforms.Resize((predictor.image_size, predictor.image_size)),
        transforms.ToTensor(),
        transforms.Normalize((0.485, 0.456, 0.406), (0.229, 0.224, 0.225)),
    ])
    result = {}
    for name, fraction in (("original", 0), ("jittered", jitter)):
        rng = random.Random(20261003)
        errors, group_errors = [], {}
        for start in range(0, len(records), 32):
            batch_records = records[start:start + 32]
            images, boxes = [], []
            for record in batch_records:
                with Image.open(record.image_path) as source:
                    box, _ = jitter_crop_target(record, source.size, rng, fraction)
                    images.append(transform(source.convert("RGB").crop(box)))
                    boxes.append(box)
            with torch.inference_mode():
                logits = predictor.model(torch.stack(images))
                if logits.shape != (len(images), 96) or not torch.isfinite(logits).all():
                    raise ValueError("invalid benchmark model output")
                predictions = torch.sigmoid(logits).reshape(-1, 48, 2).numpy()
            for record, box, prediction in zip(batch_records, boxes, predictions):
                # Use the ORIGINAL box as denominator for both input variants:
                # larger input crops must not artificially reduce the metric.
                original, _ = crop_target(record)
                pixels = prediction * (box[2] - box[0], box[3] - box[1]) + box[:2]
                delta = (pixels - np.asarray(record.pixel_points)) / (
                    original[2] - original[0], original[3] - original[1])
                error = float(np.linalg.norm(delta, axis=1).mean())
                errors.append(error)
                group_errors.setdefault(record.group, []).append(error)

        result[name] = {
            "samples": len(errors),
            "mean_normalized_point_error": float(np.mean(errors)),
            "p90_normalized_point_error": float(np.percentile(errors, 90)),
            "mean_filename_family_error": float(np.mean([np.mean(v) for v in group_errors.values()])),
        }
    return {"checkpoint_sha256": hashlib.sha256(Path(checkpoint).read_bytes()).hexdigest(), **result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--candidate", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--split", choices=("val", "test"), default="val")
    args = parser.parse_args()
    records = split_records(load_records(args.dataset))[args.split]
    baseline = evaluate_checkpoint(args.baseline, records)
    candidate = evaluate_checkpoint(args.candidate, records)
    report = {
        "split": args.split, "jitter_fraction": 0.1, "jitter_seed": 20261003,
        "baseline": baseline, "candidate": candidate,
        "improves_both_means": all(candidate[name]["mean_normalized_point_error"] <
                                    baseline[name]["mean_normalized_point_error"]
                                    for name in ("original", "jittered")),
        "metric_note": "Euclidean point error normalized by original integer face box, identical denominator for original and jittered crops.",
        "boundary": "Internal filename-family split; not verified independent cats, detection accuracy, FGS accuracy or clinical validation.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
