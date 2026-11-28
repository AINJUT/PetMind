"""Evaluate the complete MVP flow on an independent, single-cat photo cohort."""
import argparse
import ast
from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageOps
import torch

from evaluate_auto import check_external_overlap, iou
from predict_image import PhotoPredictor


def evaluate(root, manifest, development_root, predictor):
    with manifest.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    names = [row["image"] for row in rows]
    if {row["label"] for row in rows} != {"pain", "no_pain"}:
        raise ValueError("The independent manifest must contain both pain labels")
    if len(set(names)) != len(names) or any(not row["cat_id"].strip() for row in rows):
        raise ValueError("Use one target per photo and supply an anonymous cat_id")
    for name in names:
        if Path(name).is_absolute() or not (root / name).resolve().is_relative_to(root.resolve()):
            raise ValueError(f"Photo path must be inside the dataset: {name}")
    check_external_overlap(root, names, development_root)

    outcomes = defaultdict(Counter)
    cats = defaultdict(lambda: defaultdict(Counter))
    for row in rows:
        with Image.open(root / row["image"]) as original:
            image = ImageOps.exif_transpose(original)
            box = ast.literal_eval(row["box"])
            if len(box) != 4 or not (0 <= box[0] < box[2] <= image.width
                                     and 0 <= box[1] < box[3] <= image.height):
                raise ValueError(f"Invalid cat-face box: {row['image']}")
            result = predictor.predict(image, quality_gate=True)
        faces = result["faces"]
        outcome = result["status"]
        if outcome == "classified":
            outcome = faces[0]["label"] if iou(box, faces[0]["box"]) >= .5 else "wrong_face"
        elif outcome == "poor_quality":
            outcome = faces[0]["issue"]
        outcomes[row["label"]][outcome] += 1
        cats[row["cat_id"]][row["label"]][outcome] += 1

    recall = {label: counts[label] / sum(counts.values()) for label, counts in outcomes.items()}
    cat_recall = {}
    for label in ("pain", "no_pain"):
        rates = [counts[label][label] / sum(counts[label].values())
                 for counts in cats.values() if label in counts]
        cat_recall[label] = sum(rates) / len(rates)
    return {
        "scope": "independent single-cat photos with matched face localization and MVP quality gate",
        "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
        "photos": len(rows),
        "cats": len(cats),
        "cats_per_label": {label: sum(label in counts for counts in cats.values())
                           for label in ("pain", "no_pain")},
        "by_reference_label": {label: dict(counts) for label, counts in outcomes.items()},
        "recall_including_unable": recall,
        "balanced_accuracy_including_unable": sum(recall.values()) / 2,
        "cat_macro_recall_including_unable": cat_recall,
        "cat_macro_balanced_accuracy_including_unable": sum(cat_recall.values()) / 2,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("dataset", "manifest", "development", "model", "detector", "landmarks", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    torch.set_num_threads(4)
    predictor = PhotoPredictor(args.model, args.detector, args.landmarks)
    report = evaluate(args.dataset, args.manifest, args.development, predictor)
    report["weights_sha256"] = {
        name: hashlib.sha256(getattr(args, name).read_bytes()).hexdigest()
        for name in ("model", "detector", "landmarks")
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
