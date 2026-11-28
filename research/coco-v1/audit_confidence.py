"""Audit score calibration on the existing grouped development and historical splits."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
import torch

from crop_preprocessing import crop_transform
from features import grouped_records
from predict_image import PhotoPredictor
from train_auto import select_crops


def collect_scores(root, records, mask, boxes, model):
    transform = crop_transform()
    inputs, labels = [], []
    for path, box, label in select_crops(records, mask, boxes, root):
        if len(boxes[path.relative_to(root).as_posix()]) != 1:
            continue
        with Image.open(path) as image:
            face = ImageOps.exif_transpose(image).convert("RGB").crop(tuple(box))
            if PhotoPredictor.quality_issue(face):
                continue
            inputs.append(transform(face))
            labels.append(label == "pain")
    if len(set(labels)) != 2:
        raise ValueError("Both classes must remain after quality screening")
    with torch.inference_mode():
        scores = [model(torch.stack(inputs[i:i + 32])).flatten()
                  for i in range(0, len(inputs), 32)]
    return torch.cat(scores), torch.tensor(labels, dtype=torch.float32)


def calibrate(scores, labels):
    layer = torch.nn.Linear(1, 1)
    with torch.no_grad():
        layer.weight.zero_()
        layer.bias.zero_()
    optimizer = torch.optim.LBFGS(layer.parameters(), max_iter=80, line_search_fn="strong_wolfe")

    def objective():
        optimizer.zero_grad()
        loss = torch.nn.functional.binary_cross_entropy_with_logits(
            layer(scores[:, None]).flatten(), labels
        )
        loss.backward()
        return loss

    optimizer.step(objective)
    return layer


def abstention_audit(scores, test_scores, test_labels):
    cases = []
    for coverage in (1.0, .95, .9, .8):
        threshold = torch.quantile(scores.abs(), 1 - coverage).item() if coverage < 1 else 0
        accepted = test_scores.abs() >= threshold
        positive = test_scores >= 0
        painful = test_labels.bool()
        cases.append({
            "development_target_coverage": coverage,
            "threshold_absolute_margin": threshold,
            "historical_accepted": int(accepted.sum()),
            "historical_abstained_pain": int((~accepted & painful).sum()),
            "historical_abstained_no_pain": int((~accepted & ~painful).sum()),
            "historical_correct_pain": int((accepted & positive & painful).sum()),
            "historical_false_pain": int((accepted & positive & ~painful).sum()),
        })
    return cases


def uncertain_negative_audit(scores, test_scores, test_labels):
    development_negative = -scores[scores < 0]
    painful = test_labels.bool()
    cases = []
    for fraction in (.05, .10, .20):
        threshold = torch.quantile(development_negative, fraction).item()
        uncertain = (test_scores < 0) & (test_scores >= -threshold)
        cases.append({
            "development_fraction_of_negative_predictions": fraction,
            "negative_margin_threshold": threshold,
            "historical_uncertain_pain": int((uncertain & painful).sum()),
            "historical_uncertain_no_pain": int((uncertain & ~painful).sum()),
            "historical_pain_classified_no_pain": int((~uncertain & painful & (test_scores < 0)).sum()),
            "historical_pain_alerts_preserved": int((painful & (test_scores >= 0)).sum()),
        })
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("--boxes", type=Path, default=Path(__file__).with_name("ssd_boxes.json"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    records, _, _, groups, historical = grouped_records(args.dataset)
    order = np.random.default_rng(19).permutation(np.unique(groups[~historical]))
    development = np.isin(groups, order[:round(.2 * len(order))]) & ~historical
    boxes_bytes = args.boxes.read_bytes()
    boxes = json.loads(boxes_bytes)
    torch.set_num_threads(4)
    model = torch.jit.load(str(args.model), map_location="cpu").eval()
    scores, labels = collect_scores(args.dataset, records, development, boxes, model)
    test_scores, test_labels = collect_scores(args.dataset, records, historical, boxes, model)
    layer = calibrate(scores, labels)

    def brier(probability):
        return float(((probability - test_labels) ** 2).mean())

    with torch.no_grad():
        report = {
            "scope": "matched single-face quality-passing crops; community labels; historical holdout",
            "weights_sha256": hashlib.sha256(args.model.read_bytes()).hexdigest(),
            "boxes_sha256": hashlib.sha256(boxes_bytes).hexdigest(),
            "calibration_count": len(labels),
            "calibration_pain": int(labels.sum()),
            "evaluation_count": len(test_labels),
            "evaluation_pain": int(test_labels.sum()),
            "historical_abstention": abstention_audit(scores, test_scores, test_labels),
            "historical_uncertain_negative": uncertain_negative_audit(scores, test_scores, test_labels),
            "historical_brier": {
                "logistic": brier(layer(test_scores[:, None]).flatten().sigmoid()),
                "validation_prevalence": brier(labels.mean()),
                "raw_sigmoid": brier(test_scores.sigmoid()),
            },
        }
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
