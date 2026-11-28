"""Evaluate whole-image detection and pain classification against the frozen COCO holdout."""
import argparse
import ast
import csv
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from crop_preprocessing import crop_transform
from expansion import fingerprint

HERE = Path(__file__).resolve().parent
IOU_THRESHOLD = 0.5


def iou(first, second):
    left, top = max(first[0], second[0]), max(first[1], second[1])
    right, bottom = min(first[2], second[2]), min(first[3], second[3])
    intersection = max(0, right - left) * max(0, bottom - top)
    area = sum((box[2] - box[0]) * (box[3] - box[1]) for box in (first, second))
    return intersection / (area - intersection)


def match_boxes(ground_truth, detections):
    # Greedy by descending IoU, using stable source order to break ties.
    edges = sorted((-iou(gt, det), i, j) for i, gt in enumerate(ground_truth)
                   for j, det in enumerate(detections))
    matched_gt, matched_det = set(), {}
    for negative_iou, gt_index, det_index in edges:
        if -negative_iou < IOU_THRESHOLD:
            break
        if gt_index not in matched_gt and det_index not in matched_det:
            matched_gt.add(gt_index)
            matched_det[det_index] = gt_index
    return matched_gt, matched_det


def confusion(rows):
    counts = dict.fromkeys(('tp', 'tn', 'fp', 'fn'), 0)
    for truth, prediction in rows:
        key = {('pain', True): 'tp', ('pain', False): 'fn',
               ('no_pain', True): 'fp', ('no_pain', False): 'tn'}[truth, prediction]
        counts[key] += 1
    return counts


def check_external_overlap(root, image_names, development_root):
    development = {
        manifest.parent / row['file_name']
        for manifest in development_root.glob('*/_annotations.coco.json')
        for row in json.loads(manifest.read_text())['images']
    }
    if not development:
        raise ValueError('No development images found for overlap check')
    hashes = {hashlib.sha256(path.read_bytes()).digest() for path in development}
    signatures = np.stack([fingerprint(path) for path in development])
    for name in image_names:
        path = root / name
        if hashlib.sha256(path.read_bytes()).digest() in hashes:
            raise ValueError(f'Image overlaps the development dataset: {name}')
        for mirrored in (False, True):
            distance = np.count_nonzero(signatures != fingerprint(path, mirrored=mirrored), axis=1)
            if np.any(distance <= 12):
                raise ValueError(f'Image is a potential near duplicate of the development dataset: {name}')


def main(root, boxes_path, output, candidate, holdout=None, development_root=None, bootstrap=False, stretch=False, letterbox=False):
    torch.set_num_threads(4)
    transform = crop_transform()
    candidate_transform = crop_transform(stretch, letterbox)
    custom_crop = stretch or letterbox
    models = {name: torch.jit.load(str(HERE / name), map_location='cpu').eval()
              for name in ('face_crop_round5.pt', candidate)}
    independent = holdout is not None
    holdout = holdout or HERE / 'holdout_rounds4_8.csv'
    images = defaultdict(list)
    with holdout.open() as stream:
        for row in csv.DictReader(stream):
            images[row['image']].append(row)
    if not images:
        raise ValueError('Evaluation manifest is empty')
    gt_count = sum(map(len, images.values()))
    if {row['label'] for rows in images.values() for row in rows} != {'pain', 'no_pain'}:
        raise ValueError('Evaluation requires both labels')
    if independent:
        if not development_root:
            raise ValueError('--development-dataset is required with --holdout')
        if any(not row.get('cat_id', '').strip() for rows in images.values() for row in rows):
            raise ValueError('Independent manifest requires cat_id for every row')
        check_external_overlap(root, images, development_root)
    all_boxes = json.loads(boxes_path.read_text())
    missing = set(images) - set(all_boxes)
    if missing:
        raise ValueError(f'Detection manifest lacks {len(missing)} holdout images')
    truths, tensors, reference = [], [], []
    stretched = []
    missed = Counter()
    detection_groups = []
    group_totals = Counter()
    no_detection = 0
    predictions = {name: [] for name in models}

    def flush():
        if not tensors:
            return
        batch = torch.stack(tensors)
        with torch.inference_mode():
            for name, model in models.items():
                inputs = torch.stack(stretched) if custom_crop and name == candidate else batch
                scores = model(inputs).reshape(-1)
                if len(scores) != len(batch) or not torch.isfinite(scores).all():
                    raise ValueError(f'Invalid model output from {name}')
                predictions[name].extend((scores >= 0).tolist())
        tensors.clear()
        stretched.clear()

    for image_name, rows in images.items():
        boxes = all_boxes[image_name]
        gt = [ast.literal_eval(row['box']) for row in rows]
        labels = [row['label'] for row in rows]
        group_key = 'cat_id' if independent else 'family'
        if bootstrap:
            for row in rows:
                group_totals[row[group_key], row['label']] += 1
        if not independent:
            reference.extend((row['label'], float(row['round5_margin']) >= 0) for row in rows)
        if not boxes:
            no_detection += 1
        with Image.open(root / image_name) as image:
            image = image.convert('RGB')
            for box in boxes:
                l, t, r, b = box
                if not (0 <= l < r <= image.width and 0 <= t < b <= image.height):
                    raise ValueError(f'Out-of-bounds detection: {image_name}: {box}')
            matched_gt, mapping = match_boxes(gt, boxes)
            missed.update(label for i, label in enumerate(labels) if i not in matched_gt)
            for index, box in enumerate(boxes):
                truths.append(labels[mapping[index]] if index in mapping else None)
                if bootstrap:
                    detection_groups.append(rows[mapping[index]][group_key] if index in mapping else None)
                crop = image.crop(tuple(box))
                tensors.append(transform(crop))
                if custom_crop:
                    stretched.append(candidate_transform(crop))
                if len(tensors) == 32:
                    flush()
    flush()
    result = {
        'holdout_sha256': hashlib.sha256(holdout.read_bytes()).hexdigest(),
        'boxes_sha256': hashlib.sha256(boxes_path.read_bytes()).hexdigest(),
        'images': len(images), 'ground_truth_boxes': gt_count,
        'images_without_detection': no_detection,
        'matching': 'One-to-one descending IoU >= 0.5; source-order ties',
        'matched': sum(label is not None for label in truths), 'extra_detections': truths.count(None),
        'unmatched_gt': {k: missed[k] for k in ('pain', 'no_pain')},
        'reference_round5_on_manual_boxes': None if independent else confusion(reference),
        'external_manifest': independent,
        'external_cat_count': len({row['cat_id'] for rows in images.values() for row in rows}) if independent else None, 'models': {}
    }
    for name, flags in predictions.items():
        m = confusion((truth, flag) for truth, flag in zip(truths, flags) if truth is not None)
        extra_pain = sum(flag for truth, flag in zip(truths, flags) if truth is None)
        total_pain = m['tp'] + m['fn'] + missed['pain']
        n_predicted_pain = m['tp'] + m['fp'] + extra_pain
        total_no_pain = m['tn'] + m['fp'] + missed['no_pain']
        recall = m['tp'] / total_pain if total_pain else None
        specificity = m['tn'] / total_no_pain if total_no_pain else None
        result['models'][name] = {
            'weights_sha256': hashlib.sha256((HERE / name).read_bytes()).hexdigest(),
            'matched_confusion': m, 'extra_predicted_pain': extra_pain,
            'all_gt_accuracy': (m['tp'] + m['tn']) / (total_pain + total_no_pain),
            'all_gt_pain_recall': recall,
            'all_gt_no_pain_recall': specificity,
            'all_gt_balanced_accuracy': (recall + specificity) / 2 if recall is not None and specificity is not None else None,
            'all_detection_pain_precision': m['tp'] / n_predicted_pain if n_predicted_pain else None,
            'missed_pain_including_localization': missed['pain'] + m['fn']
        }
    if bootstrap:
        groups = sorted({group for group, _ in group_totals})
        target = np.array([[group_totals[group, label] for label in ('pain', 'no_pain')]
                           for group in groups])
        draws = np.random.default_rng(42).integers(len(groups), size=(4000, len(groups)))
        totals = target[draws].sum(axis=1)
        valid = (totals > 0).all(axis=1)
        for name, flags in predictions.items():
            correct = Counter((group, truth) for group, truth, flag in zip(detection_groups, truths, flags)
                              if truth is not None and flag == (truth == 'pain'))
            values = np.array([[correct[group, label] for label in ('pain', 'no_pain')] for group in groups])
            estimates = (values[draws[valid]].sum(axis=1)/totals[valid]).mean(axis=1)
            result['models'][name]['balanced_accuracy_ci95'] = np.quantile(estimates, [.025, .975]).tolist()
        result['bootstrap'] = dict(groups=len(groups), draws=int(valid.sum()),
                                   unit='cat_id' if independent else 'filename family')
    output.write_text(json.dumps(result, indent=2) + '\n')
    print(output, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', type=Path)
    parser.add_argument('--boxes', type=Path, default=HERE / 'auto_boxes.json')
    parser.add_argument('--output', type=Path, default=HERE / 'results_auto.json')
    parser.add_argument('--candidate', default='face_crop_auto.pt')
    parser.add_argument('--holdout', type=Path, help='External CSV with image, box, label, cat_id')
    parser.add_argument('--development-dataset', type=Path)
    parser.add_argument('--bootstrap', action='store_true')
    shape = parser.add_mutually_exclusive_group()
    shape.add_argument('--stretch', action='store_true')
    shape.add_argument('--letterbox', action='store_true')
    args = parser.parse_args()
    main(args.dataset, args.boxes, args.output, args.candidate, args.holdout, args.development_dataset, args.bootstrap, args.stretch, args.letterbox)
