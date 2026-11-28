"""Fit a research-only ridge classifier on CatFLW landmarks and Roboflow community labels."""
import csv
import json
from pathlib import Path
import sys

import numpy as np

out = Path(__file__).resolve().parent
root = Path(sys.argv[1])
rows = list(csv.DictReader((out / 'samples.csv').open()))
features = []
for row in rows:
    filename = row['filename']
    assert (root / 'images' / filename).is_file()
    data = json.loads((root / 'labels' / Path(filename).with_suffix('.json')).read_text())
    points = np.asarray(data['labels'], dtype=float)
    assert points.shape == (48, 2)
    centered = points - points.mean(axis=0)
    features.append((centered / np.sqrt(np.mean(centered ** 2))).ravel())
x = np.array(features)
y = np.array([r['label'] == 'pain' for r in rows], dtype=int)
groups = np.array([r['filename'].rsplit('_', 1)[0] for r in rows])
order = np.random.default_rng(42).permutation(np.unique(groups))
test = np.isin(groups, order[:round(len(order) * .2)])
mean = x[~test].mean(axis=0)
scale = x[~test].std(axis=0).clip(.001)
z = (x - mean) / scale
target = y[~test] * 2 - 1
weights = np.linalg.solve(z[~test].T @ z[~test] + 100 * np.eye(96), z[~test].T @ (target - target.mean()))
pred = (z[test] @ weights + target.mean()) >= 0
np.savez(out / 'model.npz', weights=weights, intercept=target.mean(), mean=mean, scale=scale)
print('train/test', sum(~test), sum(test), 'TP FN TN FP', *[int(sum((y[test]==a)&(pred==b))) for a,b in [(1,1),(1,0),(0,0),(0,1)]])
