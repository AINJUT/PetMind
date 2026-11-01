"""Read-only CatFLW audit, reproducible grouped splits, and crop geometry."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import random
from typing import Any

import numpy as np
from PIL import Image

NUM_POINTS = 48
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.bmp', '.webp'}


def validate_annotation(annotation: dict, size: tuple[int, int]) -> tuple[np.ndarray, list[float]]:
    points = np.asarray(annotation.get('labels', []), dtype=np.float32)
    box = np.asarray(annotation.get('bounding_boxes', []), dtype=np.float32)
    if points.shape != (NUM_POINTS, 2) or not np.isfinite(points).all():
        raise ValueError('labels must contain 48 finite [x,y] coordinates')
    if box.shape != (4,) or not np.isfinite(box).all():
        raise ValueError('bounding_boxes must be finite [x1,y1,x2,y2]')
    width, height = size
    if not (0 <= box[0] < box[2] <= width and 0 <= box[1] < box[3] <= height):
        raise ValueError('bounding box is degenerate or outside the image')
    if (points < 0).any() or (points[:, 0] > width).any() or (points[:, 1] > height).any():
        raise ValueError('landmark outside image')
    return points, box.tolist()


def crop_box(bbox: list[float], size: tuple[int, int], padding: float = 0.1) -> list[int]:
    box = np.asarray(bbox, dtype=float)
    if box.shape != (4,) or not np.isfinite(box).all():
        raise ValueError('bbox must contain four finite pixel coordinates')
    x1, y1, x2, y2 = box
    width, height = size
    if not (0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height):
        raise ValueError('bbox must be inside image with positive width and height')
    dx, dy = (x2 - x1) * padding, (y2 - y1) * padding
    return [max(0, math.floor(x1 - dx)), max(0, math.floor(y1 - dy)),
            min(width, math.ceil(x2 + dx)), min(height, math.ceil(y2 + dy))]


def normalize_points(points: np.ndarray, bbox: list[float]) -> np.ndarray:
    box = np.asarray(bbox, dtype=np.float32)
    return (np.asarray(points, dtype=np.float32) - box[:2]) / (box[2:] - box[:2])


def restore_points(points: np.ndarray, bbox: list[float]) -> np.ndarray:
    box = np.asarray(bbox, dtype=np.float32)
    return np.asarray(points, dtype=np.float32) * (box[2:] - box[:2]) + box[:2]


def normalized_mean_error(predicted: np.ndarray, target: np.ndarray, boxes: np.ndarray) -> np.ndarray:
    """Per-image mean Euclidean error divided by original face-box diagonal."""
    distances = np.linalg.norm(np.asarray(predicted) - np.asarray(target), axis=-1).mean(axis=-1)
    diagonals = np.linalg.norm(np.asarray(boxes)[:, 2:] - np.asarray(boxes)[:, :2], axis=-1)
    if (diagonals <= 0).any():
        raise ValueError('normalization boxes must have positive diagonals')
    return distances / diagonals


def difference_hash(image: Image.Image) -> int:
    values = np.asarray(image.convert('L').resize((9, 8), getattr(Image, 'Resampling', Image).LANCZOS))
    result = 0
    for bit in (values[:, 1:] > values[:, :-1]).flat:
        result = (result << 1) | int(bit)
    return result


def similarity_groups(hashes: list[int], threshold: int = 4) -> list[int]:
    """Group visually similar frames; this is NOT a cat-identity annotation."""
    parents = list(range(len(hashes)))

    def find(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for i, left in enumerate(hashes):
        for j in range(i):
            if bin(left ^ hashes[j]).count('1') <= threshold:
                a, b = find(i), find(j)
                parents[max(a, b)] = min(a, b)
    return [find(i) for i in range(len(hashes))]


def read_image(path: Path | str) -> Image.Image:
    with Image.open(path) as source:
        # CatFLW labels refer to stored pixel coordinates. Do not rotate EXIF here.
        source.load()
        return source.convert('RGB')


def audit_dataset(data: Path | str, out: Path | str, seed: int = 42) -> dict[str, Any]:
    data, out = Path(data).resolve(), Path(out)
    records, excluded, seen = [], [], {}
    image_files = sorted(p for p in (data / 'images').iterdir() if p.suffix.lower() in IMAGE_EXTENSIONS)
    if not image_files:
        raise ValueError('No images found; expected data/images and data/labels')
    for image_path in image_files:
        label_path = data / 'labels' / (image_path.stem + '.json')
        try:
            raw = image_path.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            image = read_image(image_path)
            label_bytes = label_path.read_bytes()
            points, box = validate_annotation(json.loads(label_bytes), image.size)
            if digest in seen:
                excluded.append({'image': image_path.name, 'reason': 'exact_duplicate', 'duplicate_of': seen[digest]})
                continue
            seen[digest] = image_path.name
            records.append({'id': image_path.stem, 'image': str(image_path.relative_to(data)),
                            'label': str(label_path.relative_to(data)), 'sha256': digest,
                            'label_sha256': hashlib.sha256(label_bytes).hexdigest(),
                            'width': image.width, 'height': image.height, 'bbox': box,
                            'landmarks': points.tolist(), 'dhash': f'{difference_hash(image):016x}'})
        except (ValueError, OSError, TypeError, KeyError) as exc:
            excluded.append({'image': image_path.name, 'reason': 'invalid', 'detail': str(exc)})
    if len(records) < 10:
        raise ValueError('At least 10 valid unique images required for train/val/test')
    groups = similarity_groups([int(row['dhash'], 16) for row in records])
    group_ids = sorted(set(groups))
    if len(group_ids) < 3:
        raise ValueError('At least three independent similarity groups required')
    random.Random(seed).shuffle(group_ids)
    n_test = max(1, round(len(group_ids) * .15))
    n_val = max(1, round(len(group_ids) * .15))
    partitions = {g: ('test' if n < n_test else 'val' if n < n_test + n_val else 'train')
                  for n, g in enumerate(group_ids)}
    for row, group in zip(records, groups):
        row.update(group=f'similarity-{group:05d}', split=partitions[group])
    fingerprint_payload = [{k: r[k] for k in ('id', 'sha256', 'label_sha256', 'group', 'split')} for r in records]
    fingerprint = hashlib.sha256(json.dumps(fingerprint_payload, sort_keys=True).encode()).hexdigest()
    audit = {'image_files': len(image_files), 'valid_unique': len(records),
             'exact_duplicates': sum(r['reason'] == 'exact_duplicate' for r in excluded),
             'invalid': sum(r['reason'] == 'invalid' for r in excluded),
             'similarity_groups': len(group_ids),
             'split_counts': {s: sum(r['split'] == s for r in records) for s in ('train', 'val', 'test')},
             'identity_verified': False, 'excluded': excluded,
             'limitations': ['No cat identity metadata: similarity grouping reduces but cannot eliminate identity leakage.',
                             'No FGS, clinical pain, or breed labels are present.',
                             'dHash distance <=4 groups similar images; human near-duplicate review remains necessary.']}
    manifest = {'schema_version': 1, 'data_root': str(data), 'seed': seed,
                'dataset_fingerprint': fingerprint, 'audit': audit, 'records': records}
    out.mkdir(parents=True, exist_ok=True)
    (out / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    (out / 'audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2))
    return manifest
