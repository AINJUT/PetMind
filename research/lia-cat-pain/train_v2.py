"""Grouped cross-validation for an RBF ridge classifier on community-labelled landmarks."""
import csv
import json
from pathlib import Path
import sys

import numpy as np

output = Path(__file__).resolve().parent
root = Path(sys.argv[1])
rows = list(csv.DictReader((output / 'samples.csv').open()))
points = np.array([json.loads((root / 'labels' / Path(row['filename']).with_suffix('.json')).read_text())['labels'] for row in rows])
points -= points.mean(axis=1, keepdims=True)
features = (points / np.sqrt((points ** 2).mean(axis=(1, 2), keepdims=True))).reshape(len(rows), -1)
groups = np.array([row['filename'].rsplit('_', 1)[0] for row in rows])
labels = np.array([1 if row['label'] == 'pain' else -1 for row in rows])
order = np.random.default_rng(42).permutation(np.unique(groups))
test = np.isin(groups, order[:round(len(order) * .2)])
folds = np.array_split(order[round(len(order) * .2):], 5)


def kernel(a, b, width):
    return np.exp(-((a[:, None] - b) ** 2).mean(axis=2) / width)


def fit(mask, width, penalty):
    x = features[mask]
    mean = x.mean(axis=0)
    scale = x.std(axis=0).clip(.001)
    support = (x - mean) / scale
    intercept = labels[mask].mean()
    coef = np.linalg.solve(kernel(support, support, width) + penalty * np.eye(len(x)), labels[mask] - intercept)
    return dict(mean=mean, scale=scale, support=support, coef=coef, width=width, intercept=intercept)


def predict(model, x):
    normalized = (x - model['mean']) / model['scale']
    return kernel(normalized, model['support'], model['width']) @ model['coef'] + model['intercept'] >= 0


def balanced(y, pred):
    return np.mean([np.mean(pred[y == value] == (value == 1)) for value in (-1, 1)])


results = []
for width in (1., 2., 4.):
    for penalty in (.1, 1., 10.):
        predictions = np.zeros(len(rows), dtype=bool)
        for fold in folds:
            valid = np.isin(groups, fold)
            predictions[valid] = predict(fit(~test & ~valid, width, penalty), features[valid])
        results.append((balanced(labels[~test], predictions[~test]), width, penalty))
score, width, penalty = max(results)
model = fit(~test, width, penalty)
np.savez(output / 'model_v2.npz', **model)
pred = predict(np.load(output / 'model_v2.npz'), features[test])
print('CV balanced accuracy, width, penalty:', score, width, penalty)
print('TP FN TN FP:', [int(sum((labels[test] == a) & (pred == b))) for a,b in [(1,True),(1,False),(-1,False),(-1,True)]])
