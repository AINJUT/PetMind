"""Train on predicted landmarks inside CatFLW reference boxes. Pass dataset and checkpoint paths."""
import csv
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from petmind.ai.catflw_inference import CatFLWLandmarks

root, checkpoint = map(Path, sys.argv[1:])
out = Path(__file__).resolve().parent
torch.set_num_threads(2)
predictor = CatFLWLandmarks(checkpoint)
with (out / 'samples.csv').open() as stream:
    rows = list(csv.DictReader(stream))
points = []
for row in rows:
    name = Path(row['filename'])
    annotation = json.loads((root / 'labels' / name.with_suffix('.json')).read_text())
    with Image.open(root / 'images' / name) as image:
        box = np.array(annotation['bounding_boxes']).clip(0, [image.width, image.height] * 2)
        relative = np.asarray(predictor.predict_points(image, box))
        points.append(box[:2] + relative * (box[2:] - box[:2]))

x = np.array(points)
x -= x.mean(axis=1, keepdims=True)
x = (x / np.sqrt((x ** 2).mean(axis=(1, 2), keepdims=True))).reshape(len(rows), -1)
y = np.array([1 if r['label'] == 'pain' else -1 for r in rows])
groups = np.array([r['filename'].rsplit('_', 1)[0] for r in rows])
order = np.random.default_rng(42).permutation(np.unique(groups))
test = np.isin(groups, order[:round(len(order) * .2)])
mean = x[~test].mean(axis=0)
scale = x[~test].std(axis=0).clip(.001)
z = (x - mean) / scale
target = y[~test]
# Fixed ridge penalty matches v1, isolating the effect of training on predicted points.
weights = np.linalg.solve(z[~test].T @ z[~test] + 100 * np.eye(96), z[~test].T @ (target - target.mean()))
np.savez(out / 'model_v3.npz', weights=weights, intercept=target.mean(), mean=mean, scale=scale,
         landmark_checkpoint_sha256=hashlib.sha256(checkpoint.read_bytes()).hexdigest())
results = {}
for version in (1, 2, 3):
    path = out / ('model.npz' if version == 1 else f'model_v{version}.npz')
    with np.load(path) as model:
        normalized = (x[test] - model['mean']) / model['scale']
        if version == 2:
            distance = ((normalized[:, None] - model['support']) ** 2).mean(axis=2)
            scores = np.exp(-distance / model['width']) @ model['coef']
        else:
            scores = normalized @ model['weights']
        results[f'v{version}'] = scores + model['intercept'] >= 0
with (out / 'v3_holdout.csv').open('w') as stream:
    writer = csv.writer(stream)
    writer.writerow(['filename', 'community_label', *results])
    for index, row_index in enumerate(np.flatnonzero(test)):
        row = rows[row_index]
        writer.writerow([row['filename'], row['label'], *['pain' if pred[index] else 'no_pain' for pred in results.values()]])
for version, pred in results.items():
    print(version, 'TP FN TN FP:', [int(sum((y[test] == a) & (pred == b))) for a,b in [(1,True),(1,False),(-1,False),(-1,True)]])
