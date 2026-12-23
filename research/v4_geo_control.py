"""V4 train-only geometry controls. Inference uses only NumPy and predicted pixel points."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from .v4_metrics import summary


def features(points, layout):
    p = np.asarray(points, dtype=np.float64)
    if p.ndim == 2:
        p = p[None]
    if p.ndim != 3 or p.shape[1:] != (48, 2) or not np.isfinite(p).all():
        raise ValueError("Expected finite (N,48,2) pixel points")
    v = p[:, 1] - p[:, 3]
    base = np.linalg.norm(v, axis=1)[:, None]
    if np.any(base < 1e-6):
        raise ValueError("Coincident eye centers")
    v /= base
    q = (p - (p[:, 1:2] + p[:, 3:4]) * .5) / base[:, None]
    x = (q * v[:, None]).sum(2)
    y = q[:, :, 1] * v[:, 0:1] - q[:, :, 0] * v[:, 1:2]

    def d(i, j):
        return np.linalg.norm(q[:, i] - q[:, j], axis=-1).clip(min=1e-6)

    out = []

    def both(a, b):
        out.extend([.5 * (a + b), np.abs(a - b)])

    both(d(6, 7), d(10, 11))
    both(d(6, 7) / d(4, 5), d(10, 11) / d(8, 9))
    both(d(4, 5), d(8, 9))
    both(y[:, 7] - y[:, 6], y[:, 11] - y[:, 10])
    both(y[:, 4] - y[:, 5], y[:, 8] - y[:, 9])
    both(y[:, 24], y[:, 29])
    both(-x[:, 24], x[:, 29])
    both(d(24, 3), d(29, 1))
    both(d(22, 26), d(27, 31))
    both(d(22, 3), d(31, 1))
    both(d(24, 22) / d(26, 22), d(29, 31) / d(27, 31))
    both(d(19, 0), d(21, 0))
    both(d(3, 0), d(1, 0))
    both(d(3, 32), d(1, 35))
    both(y[:, 42], y[:, 43])
    out.extend([d(24, 29), d(22, 31), d(26, 27), d(19, 21), d(5, 9), d(0, 2),
                d(42, 43), d(46, 47), d(14, 15), np.abs(x[:, 0]), y[:, 0]])
    if layout == "shape":
        i, j = np.triu_indices(48, 1)
        out.append(d(i, j))
    elif layout != "ratios":
        raise ValueError("Unknown feature layout")
    return np.column_stack(out).astype(np.float32)


def logit(p):
    p = np.asarray(p).clip(1e-8, 1 - 1e-8)
    return np.log(p) - np.log1p(-p)


def _scores(x, m, prefix):
    def get(key):
        return m[prefix + key]

    if prefix + "coef" in m:
        z = ((x - get("center")) / get("scale")).clip(-3, 3)
        return z @ get("coef") + get("bias")
    # Walk all trees simultaneously. Indices are absolute in a concatenated forest.
    children = get("children")
    feat, limit = get("feature"), get("limit")
    pos = np.broadcast_to(get("root"), (len(x), len(get("root"))))
    for _ in range(int(get("depth"))):
        right = x[np.arange(len(x))[:, None], feat[pos]] > limit[pos]
        pos = children[pos, right.astype(int)]
    value = get("value")[pos]
    if prefix + "bias" in m:
        return get("bias") + value.sum(axis=1)
    return logit(value.mean(axis=1))


def predict_logits(points, model, fold="full"):
    """Vector of scores for full-data refit, mean of five fold logits, or one fold."""
    if isinstance(model, (str, Path)):
        with np.load(model, allow_pickle=False) as saved:
            return predict_logits(points, saved, fold)
    if fold not in ("full", "mean", 0, 1, 2, 3, 4):
        raise ValueError("Invalid fold")
    x = features(points, str(model["layout"]))
    keys = range(5) if fold == "mean" else [fold]
    return np.mean([_scores(x, model, f"{k}_") for k in keys], axis=0)


def fit(x, y, config):
    from sklearn.ensemble import ExtraTreesClassifier, GradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression

    method, param, _ = config
    if method == "lr":
        center = x.mean(0, dtype=float)
        scale = x.std(0, dtype=float).clip(min=1e-6)
        z = ((x - center) / scale).clip(-3, 3)
        estimator = LogisticRegression(C=param, max_iter=800, tol=1e-7).fit(z, y)
        state = dict(center=center, scale=scale, coef=estimator.coef_[0], bias=estimator.intercept_[0])
        return state, lambda a: estimator.decision_function(((a - center) / scale).clip(-3, 3))
    if method == "boost":
        estimator = GradientBoostingClassifier(n_estimators=95, learning_rate=.05, max_depth=param,
                                               min_samples_leaf=18, random_state=2412).fit(x, y)
        trees = estimator.estimators_.ravel()
        state = dict(bias=logit(y.mean()))
        native = estimator.decision_function
    elif method == "forest":
        estimator = ExtraTreesClassifier(n_estimators=144, max_depth=9, min_samples_leaf=param,
                                         max_features=.5, random_state=2412, n_jobs=2).fit(x, y)
        trees = estimator.estimators_
        state = {}
        native = lambda a: logit(estimator.predict_proba(a)[:, 1])
    else:
        raise ValueError("Unknown model")
    roots, nodes, values, splits, limits = [], [], [], [], []
    offset = 0
    for tree in trees:
        t = tree.tree_
        roots.append(offset)
        # Self-loop leaves permit a fixed-depth vectorized evaluator.
        child = np.column_stack([t.children_left, t.children_right])
        nodes.append(np.where(child < 0, np.arange(len(child))[:, None], child) + offset)
        splits.append(t.feature.clip(min=0))
        limits.append(t.threshold)
        raw = t.value[:, 0]
        values.append(raw[:, 0] * estimator.learning_rate if method == "boost"
                      else raw[:, 1] / raw.sum(axis=1))
        offset += t.node_count
    state.update(children=np.concatenate(nodes), value=np.concatenate(values),
                 feature=np.concatenate(splits), limit=np.concatenate(limits),
                 root=np.array(roots), depth=max(t.tree_.max_depth for t in trees))
    return state, native


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs(root):
    manifest, split = root / "alignment/train.jsonl", root / "alignment/split.npz"
    data, selection = root / "landmarks/train.npz", root / "landmarks/freeze.json"
    rows = [json.loads(line) for line in manifest.read_text().splitlines()]
    spec = json.loads(selection.read_text())
    if spec["train_sha256"] != sha(manifest) or spec["candidates"][spec["method"]]["predictions_sha256"] != sha(data):
        raise ValueError("Landmark freeze mismatch")
    with np.load(data) as z, np.load(split) as s:
        folds = z["folds"]
        keep = folds >= 0
        if (not all(r["split"] == "train" for r in rows)
                or not np.array_equal(s["keys"], z["keys"])
                or not np.array_equal([r["key"] for r in rows], z["keys"])
                or not np.array_equal(s["labels"], [r["label"] for r in rows])
                or not np.array_equal(s["folds"], folds)
                or not np.array_equal([r["fold"] for r in rows], folds)):
            raise ValueError("Mismatched split")
        for field in ("group", "image_id"):
            seen = {}
            for r in rows:
                if r["fold"] >= 0 and seen.setdefault(r[field], r["fold"]) != r["fold"]:
                    raise ValueError("Group spans folds")
        full, nested, y = z["manual"][keep], z["nested_manual"][:, keep], s["labels"][keep]
    folds = folds[keep]
    if set(folds) != set(range(5)) or not np.array_equal(full, nested[folds, np.arange(len(y))]):
        raise ValueError("OOF point mismatch")
    return y, folds, full, nested, {p.name: sha(p) for p in (manifest, split, data, selection)}


def train(root):
    from threadpoolctl import threadpool_limits

    out = root / "geometry"
    out.mkdir(exist_ok=True)
    y, folds, full, nested, hashes = inputs(root)
    trials, predictions, fitted = {}, {}, {}
    with threadpool_limits(2):
        for cfg in [("lr", .02, "ratios"), ("lr", .2, "ratios"), ("lr", .002, "shape"),
                    ("lr", .01, "shape"), ("boost", 2, "ratios"), ("boost", 3, "ratios"),
                    ("forest", 5, "ratios"), ("forest", 12, "ratios")]:
            name = "_".join(map(str, cfg))
            state = dict(layout=np.array(cfg[2]))
            scores = np.full(len(y), np.nan)
            for k in range(5):
                held = folds == k
                x = features(nested[k], cfg[2])
                params, native = fit(x[~held], y[~held], cfg)
                state.update({f"{k}_{key}": v for key, v in params.items()})
                scores[held] = native(x[held])
                np.testing.assert_allclose(scores[held], predict_logits(nested[k, held], state, k), atol=1e-9, rtol=0)
            predictions[name], fitted[name] = scores, state
            stats = summary(y, scores, folds)
            trials[name] = dict(stats, config=cfg)
            print(name, "rank", round(stats["rank"], 5), "AUC", round(stats["roc_auc"], 4),
                  "AP", round(stats["average_precision"], 4), "primary", stats["results"]["primary"], flush=True)
        best = max(trials, key=lambda k: trials[k]["rank"])
        state, cfg = fitted[best], trials[best]["config"]
        x = features(full, cfg[2])
        params, native = fit(x, y, cfg)
        state.update({f"full_{key}": v for key, v in params.items()})
        np.savez_compressed(out / "model.npz", **state)
        np.save(out / "oof.npy", predictions[best])
        replay = predict_logits(full, out / "model.npz")
        np.testing.assert_allclose(replay, native(x), atol=1e-9, rtol=0)
        np.testing.assert_allclose(predict_logits(full[0], out / "model.npz"), replay[:1], atol=1e-9, rtol=0)
    report = dict(selected=best, samples=len(y), positives=int(y.sum()), trials=trials, input_sha256=hashes,
                  model_sha256=sha(out / "model.npz"), oof_sha256=sha(out / "oof.npy"), code_sha256=sha(Path(__file__)),
                  full_replay_max_delta=float(np.max(np.abs(replay-native(x)))))
    (out / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
    print("selected", best)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, default=Path("artifacts/pain-v4"))
    train(p.parse_args().root)
