"""Audit COCO coverage and flag visually similar images across the historical split."""
import csv
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from features import grouped_records

root, catflw = map(Path, sys.argv[1:])
out = Path(__file__).resolve().parent
records, _, _, _, test = grouped_records(root)
images = {}
source_names = set()
for path, held in zip((r[0] for r in records), test):
    if path in images and images[path] != held:
        raise ValueError(f'Image across splits: {path}')
    images[path] = bool(held)
for manifest in root.glob('*/_annotations.coco.json'):
    source_names.update(r['extra']['name'] for r in json.loads(manifest.read_text())['images'])
unlabelled = sorted(p.name for p in (catflw/'images').glob('*.png') if p.name not in source_names)

def dhash(path):
    with Image.open(path) as image:
        small = np.asarray(ImageOps.grayscale(image).resize((17,16),Image.Resampling.LANCZOS))
    return (small[:,1:] > small[:,:-1]).ravel()

training = [p for p, held in images.items() if not held]
holdout = [p for p, held in images.items() if held]
train_hash = np.stack([dhash(p) for p in training])
pairs = []
for path in holdout:
    differences = np.count_nonzero(train_hash != dhash(path), axis=1)
    for index in np.flatnonzero(differences <= 12):
        pairs.append((str(training[index].relative_to(root)),str(path.relative_to(root)),int(differences[index])))
with (out/'possible_cross_split_duplicates.csv').open('w') as stream:
    writer = csv.writer(stream)
    writer.writerow(['training_image','holdout_image','dhash_distance'])
    writer.writerows(sorted(pairs,key=lambda row:row[2]))
report = dict(coco_images=len(images), train_images=len(training), holdout_images=len(holdout),
              catflw_images_without_coco_match=unlabelled, possible_duplicate_pairs=len(pairs),
              affected_holdout_images=len({p[1] for p in pairs}))
(out/'dataset_audit.json').write_text(json.dumps(report,indent=2))
print({k:len(v) if isinstance(v,list) else v for k,v in report.items()})
