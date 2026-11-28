"""Watch the labelled CatFLW manifest and fit grouped-CV research candidates."""
import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import time

import numpy as np

HERE = Path(__file__).resolve().parent


def publish(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(data)
        temp = stream.name
    os.replace(temp, path)


def score_model(train, target, query, width, penalty):
    mean = train.mean(axis=0)
    scale = train.std(axis=0).clip(.001)
    support = (train - mean) / scale

    def kernel(values):
        distance = ((values[:, None] - support) ** 2).mean(axis=2)
        return np.exp(-distance / width)

    intercept = target.mean()
    coef = np.linalg.solve(kernel(support) + penalty * np.eye(len(train)), target - intercept)
    scores = kernel((query - mean) / scale) @ coef + intercept
    return scores, dict(mean=mean, scale=scale, support=support, width=width,
                        coef=coef, intercept=intercept)


def run(root):
    manifest = (HERE / 'samples.csv').read_bytes()
    holdout = (HERE / 'v3_holdout.csv').read_bytes()
    digest = hashlib.sha256(manifest + holdout + Path(__file__).read_bytes())
    held = {r['filename'].rsplit('_', 1)[0] for r in csv.DictReader(io.StringIO(holdout.decode()))}
    examples = {}
    for row in csv.DictReader(io.StringIO(manifest.decode())):
        name, label = row['filename'], row['label']
        if Path(name).name != name or label not in ('pain', 'no_pain') or not row['source'].strip():
            raise ValueError(f'Invalid record: {name}')
        if name in examples and examples[name] != label:
            raise ValueError(f'Conflicting labels: {name}')
        examples[name] = label
    x, y, group = [], [], []
    for name, label in sorted(examples.items()):
        family = name.rsplit('_', 1)[0]
        if family in held:
            continue
        raw = (root / 'labels' / Path(name).with_suffix('.json')).read_bytes()
        digest.update(raw)
        points = np.asarray(json.loads(raw)['labels'], dtype=float)
        if points.shape != (48, 2) or not np.isfinite(points).all():
            raise ValueError(f'Invalid landmarks: {name}')
        points -= points.mean(axis=0)
        norm = np.sqrt((points ** 2).mean())
        if norm == 0:
            raise ValueError(f'Degenerate landmarks: {name}')
        x.append((points / norm).ravel())
        y.append(1 if label == 'pain' else -1)
        group.append(family)
    key = digest.hexdigest()
    report = HERE / 'loop_status.json'
    model_path = HERE / f'candidate_{key[:12]}.npz'
    if report.exists() and model_path.exists() and json.loads(report.read_text()).get('input_sha256') == key:
        return
    x, y, group = map(np.asarray, (x, y, group))
    folds = np.array_split(np.random.default_rng(42).permutation(np.unique(group)), 5)
    best, rounds = None, []
    for width in (1., 2., 4.):
        for penalty in (.1, 1., 10.):
            predictions = np.zeros(len(y), dtype=bool)
            for fold in folds:
                valid = np.isin(group, fold)
                if not valid.any() or len(np.unique(y[~valid])) < 2:
                    raise ValueError('Insufficient training groups or classes')
                scores, _ = score_model(x[~valid], y[~valid], x[valid], width, penalty)
                predictions[valid] = scores >= 0
            sensitivity = float(predictions[y == 1].mean())
            specificity = float((~predictions[y == -1]).mean())
            metric = (sensitivity + specificity) / 2
            rounds.append(dict(width=width, penalty=penalty, sensitivity=sensitivity,
                               specificity=specificity, balanced_accuracy=metric))
            if best is None or metric > best['balanced_accuracy']:
                best = rounds[-1]
    _, model = score_model(x, y, x[:1], best['width'], best['penalty'])
    buf = io.BytesIO()
    np.savez(buf, **model)
    publish(model_path, buf.getvalue())
    result = dict(input_sha256=key, model=model_path.name, training_samples=len(y),
                  holdout_excluded=len(examples)-len(y), grouped_cv=best, candidates=rounds,
                  status='research_candidate', validation_needed='Independent cat identities, expert labels and full image pipeline')
    publish(report, json.dumps(result, indent=2).encode())
    print(json.dumps(best), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', type=Path)
    parser.add_argument('--watch', action='store_true')
    args = parser.parse_args()
    while True:
        try:
            run(args.dataset)
        except Exception as exc:
            if not args.watch:
                raise
            print(f'Training deferred: {exc}', flush=True)
        if not args.watch:
            break
        time.sleep(300)
