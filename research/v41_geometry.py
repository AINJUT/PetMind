"""Symmetric V4.1 geometry model for predicted landmarks. Inference requires only NumPy.

Run with python -m research.v41_geometry from the repository root.
The training inputs are the five nested, out-of-group point predictions, labels
and fold assignments. No detector outputs or human points are used.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

MIRROR = np.array([0, 3, 2, 1, 8, 9, 10, 11, 4, 5, 6, 7, 13, 12, 15, 14,
                   16, 17, 20, 21, 18, 19, 31, 30, 29, 28, 27, 26, 25, 24, 23, 22,
                   35, 34, 33, 32, 41, 40, 39, 38, 37, 36, 43, 42, 45, 44, 47, 46])
VERSION = "petmind-geometry-4.1"


def canonical(points):
    p = np.asarray(points, dtype=np.float64)
    if p.shape == (48, 2):
        p = p[None]
    if p.ndim != 3 or p.shape[1:] != (48, 2) or not np.isfinite(p).all():
        raise ValueError("Expected finite (N,48,2) predicted points")
    eye = p[:, 1] - p[:, 3]
    length = np.linalg.norm(eye, axis=1)
    if (length < 1e-6).any():
        raise ValueError("Coincident eye centers")
    eye /= length[:, None]
    q = (p - (p[:, 1:2] + p[:, 3:4]) / 2) / length[:, None, None]
    # Unit interocular scale and horizontal eyes, independent of in-plane roll.
    return np.stack([(q * eye[:, None]).sum(2),
                     q[:, :, 1] * eye[:, 0:1] - q[:, :, 0] * eye[:, 1:2]], axis=2)


def side(q):
    """Apply the same measurement to both halves after mirror canonicalization."""
    x, y = q.transpose(2, 0, 1)

    def d(i, j):
        return np.hypot(x[:, i] - x[:, j], y[:, i] - y[:, j])

    width = d(4, 5).clip(.13, .9)
    dx, dy = (x[:, 5] - x[:, 4]) / width, (y[:, 5] - y[:, 4]) / width

    def normal(i):
        return dx * (y[:, i] - y[:, 4]) - dy * (x[:, i] - x[:, 4])

    aperture = normal(7) - normal(6)
    upper = -normal(6)
    lower = normal(7)
    core = [d(7, 6), d(7, 6) / width, width, aperture, aperture / width,
            upper, upper / width, lower, lower / width, -y[:, 6], y[:, 7],
            d(6, 3), d(7, 3), -y[:, 38], d(38, 3), d(36, 37),
            (d(38, 37) + d(38, 36)) / width,
            -.5 * (y[:, 36] + y[:, 37]), dy, normal(3), d(4, 3), d(5, 3)]
    extent = d(22, 26).clip(.18, 2.5)
    ear_x = (x[:, 22] + x[:, 26]) * .5 - x[:, 24]
    ear_y = (y[:, 22] + y[:, 26]) * .5 - y[:, 24]
    regional = [x[:, 24], y[:, 24], d(24, 3), d(22, 3), d(26, 3), extent,
                ear_x, ear_y, ear_x / extent, ear_y / extent, d(22, 24) / extent,
                d(24, 26) / extent, d(23, 25), y[:, 26] - y[:, 22],
                d(3, 32), d(3, 0), d(21, 0), d(2, 0), d(0, 16), d(4, 0),
                d(20, 21), d(21, 46), d(32, 46), d(14, 15), d(32, 33),
                d(0, 42), d(0, 44), d(42, 46), d(42, 43), d(19, 21),
                d(5, 9), d(26, 27), d(24, 29), np.abs(x[:, 0]), y[:, 0]]
    return np.column_stack(core), np.column_stack(regional)


def features(points, layout):
    p = canonical(points)
    left = side(p)
    right = side(p[:, MIRROR] * [-1., 1.])
    eye, region = [(a + b) / 2 for a, b in zip(left, right)]
    eye_asym = np.abs(left[0] - right[0])
    region_asym = np.abs(left[1] - right[1])
    parts = [eye]
    if layout != "lids":
        parts += [region]
    if layout in ("paired", "angles"):
        parts += [eye_asym, region_asym]
    if layout == "angles":
        # Normalize closure by the opposite side for robustness under yaw.
        parts.extend([eye_asym / (.05 + np.abs(eye)), np.minimum(left[0], right[0]),
                      np.maximum(left[0], right[0])])
    if layout not in ("lids", "symmetric", "paired", "angles"):
        raise ValueError("Unknown geometry layout")
    return np.column_stack(parts)


def normalize(x, pars):
    return ((x - pars["median"]) / pars["scale"]).clip(-3.5, 3.5)


def fit_trees(x, y, method, leaf, positive):
    from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
    cls = ExtraTreesClassifier if method == "extra" else RandomForestClassifier
    model = cls(n_estimators=170, max_depth=9, max_features=.25, min_samples_leaf=int(leaf),
                class_weight={0: 1., 1: positive}, n_jobs=2, random_state=42).fit(x, y)
    starts, child, feature, cut, value = [], [], [], [], []
    start = 0
    for estimator in model.estimators_:
        t = estimator.tree_
        starts.append(start)
        nodes = np.column_stack([t.children_left, t.children_right])
        # A leaf points to itself, so traversal takes a fixed number of steps.
        child.append(np.where(nodes < 0, np.arange(t.node_count)[:, None], nodes) + start)
        feature.append(t.feature.clip(min=0))
        cut.append(t.threshold)
        probs = t.value[:, 0]
        value.append(probs[:, 1] / probs.sum(axis=1))
        start += t.node_count
    state = dict(starts=np.asarray(starts), child=np.concatenate(child).astype(np.int32),
                 feature=np.concatenate(feature).astype(np.int16), cut=np.concatenate(cut),
                 value=np.concatenate(value), depth=max(tree.tree_.max_depth for tree in model.estimators_))
    return state, lambda a: model.predict_proba(a)[:, 1]


def train_one(x, y, recipe):
    """Robust statistics and any imbalance weights are derived inside the fit split."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.svm import SVC
    _, method, strength, positive = recipe
    if method in ("extra", "forest"):
        return fit_trees(x, y, method, strength, positive)
    lo, mid, hi = np.percentile(x, [15, 50, 85], axis=0)
    pars = dict(median=mid, scale=((hi-lo)*.5).clip(min=.012))
    z = normalize(x, pars)
    weights = {0: 1., 1: positive}
    if method == "logistic":
        estimator = LogisticRegression(C=strength, class_weight=weights, max_iter=700, tol=1e-8)
        estimator.fit(z, y)
        pars.update(coef=estimator.coef_[0], bias=estimator.intercept_[0])
    elif method == "rbf":
        gamma = .25 / z.shape[1]
        estimator = SVC(C=strength, class_weight=weights, kernel="rbf", gamma=gamma, tol=1e-5)
        estimator.fit(z, y)
        pars.update(sv=estimator.support_vectors_, coef=estimator.dual_coef_[0],
                    bias=estimator.intercept_[0], gamma=gamma)
    else:
        raise ValueError("Unknown method")
    return pars, lambda a: estimator.decision_function(normalize(a, pars))


def score(x, pars):
    if "starts" in pars:
        idx = np.broadcast_to(pars["starts"], (len(x), len(pars["starts"])))
        x = x.astype(np.float32)
        rows = np.arange(len(x))[:, None]
        for _ in range(int(pars["depth"])):
            right = x[rows, pars["feature"][idx]] > pars["cut"][idx]
            idx = pars["child"][idx, right.astype(np.int8)]
        return pars["value"][idx].mean(axis=1)
    z = normalize(x, pars)
    if "sv" in pars:
        ref = pars["sv"]
        dist = (z*z).sum(1)[:, None] + (ref*ref).sum(1)[None, :] - 2 * z @ ref.T
        z = np.exp(-float(pars["gamma"]) * np.maximum(dist, 0.))
    return z @ pars["coef"] + pars["bias"]


def predict(points, model_path, *, fold=None):
    """Raw scores, full refit by default, or matching held fold 0..4."""
    if fold is not None and fold not in range(5):
        raise ValueError("Unknown held fold")
    prefix = ("full" if fold is None else str(fold)) + "_"
    with np.load(model_path, allow_pickle=False) as model:
        if str(model["version"]) != VERSION:
            raise ValueError("Unexpected geometry model version")
        pars = {k[len(prefix):]: model[k] for k in model.files if k.startswith(prefix)}
        x = features(points, str(model["layout"]))
    return score(x, pars)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs(root):
    data = root / "landmarks/train.npz"
    split = root / "alignment/split.npz"
    with np.load(data, allow_pickle=False) as points, np.load(split, allow_pickle=False) as s:
        if not all(np.array_equal(points[k], s[k]) for k in ("keys", "folds")):
            raise ValueError("Training points and split do not align")
        keep = s["folds"] >= 0
        folds, y, groups = [s[k][keep] for k in ("folds", "labels", "groups")]
        nested = points["nested_manual"][:, keep]
        keys = s["keys"][keep]
    if set(folds) != set(range(5)) or len(y) != 1643 or y.sum() != 207:
        raise ValueError("Expected V4 deduplicated training rows")
    if nested.shape != (5, len(y), 48, 2) or not np.isfinite(nested).all():
        raise ValueError("Incomplete nested predictions")
    for values in [groups, [key.split("/")[1] for key in keys]]:
        assigned = {}
        for name, f in zip(values, folds):
            if assigned.setdefault(name, f) != f:
                raise ValueError("Cross-fold family or photo")
    return nested, y, folds, dict(split_sha256=sha(split), nested_sha256=sha(data),
                                  keys_sha256=hashlib.sha256("\n".join(keys).encode()).hexdigest())


def at_recall(y, s, floor):
    """Highest score cutoff meeting the recall constraint, including all ties."""
    y, s = np.asarray(y), np.asarray(s)
    if (not 0 < floor <= 1 or y.ndim != 1 or s.shape != y.shape
            or not np.isfinite(s).all() or set(y.tolist()) != {0, 1}):
        raise ValueError("Expected binary labels, finite scores and a positive recall floor")
    positive = np.sort(s[y == 1])
    # Midway between adjacent score values so rounding cannot flip a boundary.
    boundary = float(positive[-int(np.ceil(len(positive) * floor - 1e-12))])
    nearest = np.max(s[s < boundary], initial=-np.inf)
    threshold = float((nearest + boundary)/2) if np.isfinite(nearest) else boundary
    if threshold <= nearest:
        threshold = boundary
    tp, fp = [int((s[y == label] >= threshold).sum()) for label in (1, 0)]
    fn, tn = int(y.sum()) - tp, len(y) - int(y.sum()) - fp
    r, t = tp / (tp + fn), tn / (tn + fp)
    return dict(threshold=threshold, tp=tp, fp=fp, tn=tn, fn=fn, recall=r, specificity=t,
                precision=tp/(tp+fp), accuracy=(tp+tn)/len(y), balanced_accuracy=(r+t)/2)


def evaluate(y, s):
    from sklearn.metrics import average_precision_score, roc_auc_score
    if not np.isfinite(s).all():
        raise ValueError("Incomplete OOF scores")
    points = {str(r): at_recall(y, s, r/100) for r in range(78, 93)}
    # Smooth rank across adjacent cutoffs to avoid relying on one borderline cat.
    cost = sum(w * np.mean([points[str(r+j)]["fp"] for j in range(-2, 3)])
               for r, w in [(80, .6), (85, .25), (90, .15)])
    cost = .7 * points["80"]["fp"] + .3 * cost
    return dict(cost=float(cost), operating={k: points[k] for k in ("80", "85", "90")},
                auc=float(roc_auc_score(y, s)), ap=float(average_precision_score(y, s)))


def train(root, out):
    from threadpoolctl import threadpool_limits
    out.mkdir(parents=True, exist_ok=True)
    nested, y, folds, hashes = inputs(root)
    full = nested[folds, np.arange(len(y))]
    trials = []
    best = None
    with threadpool_limits(2):
        for layout in ("lids", "symmetric", "paired", "angles"):
            x = [features(points, layout) for points in nested]
            recipes = [("logistic", .005, 1.), ("logistic", .025, 1.),
                       ("logistic", .025, 3.), ("logistic", .1, 3.),
                       ("rbf", 1., 2.), ("rbf", 4., 4.)]
            if layout in ("symmetric", "paired"):
                recipes.extend((method, leaf, weight) for method in ("extra", "forest")
                               for leaf in (3, 9) for weight in (1., 4.))
            for method, c, positive in recipes:
                recipe = [layout, method, c, positive]
                fitted, oof = {}, np.full(len(y), np.nan)
                for f in range(5):
                    held = folds == f
                    pars, native = train_one(x[f][~held], y[~held], recipe)
                    oof[held] = native(x[f][held])
                    np.testing.assert_allclose(oof[held], score(x[f][held], pars), atol=1e-9, rtol=0)
                    fitted.update({f"{f}_{k}": v for k, v in pars.items()})
                trial = dict(recipe=recipe, **evaluate(y, oof))
                trials.append(trial)
                rank = trial["cost"], -trial["auc"]
                if best is None or rank < best[0]:
                    best = rank, trial, fitted, oof
                print(recipe, round(trial["cost"], 2), [v["fp"] for v in trial["operating"].values()],
                      round(trial["auc"], 4), flush=True)
        _, winner, state, oof = best
        recipe = winner["recipe"]
        # Every row uses predictions from the landmark network that excluded its group.
        x = features(full, recipe[0])
        params, native = train_one(x, y, recipe)
        state.update({f"full_{k}": v for k, v in params.items()})
        path = out / "model.npz"
        np.savez_compressed(path, version=VERSION, layout=recipe[0], **state)
        replay = np.empty_like(oof)
        for f in range(5):
            replay[folds == f] = predict(full[folds == f], path, fold=f)
        np.testing.assert_allclose(replay, oof, atol=1e-9, rtol=0)
        single = predict(full[0], path)
        np.testing.assert_allclose(single, native(x[:1]), atol=1e-9, rtol=0)
        np.testing.assert_allclose(predict(full, path), native(x), atol=1e-9, rtol=0)
        np.save(out / "oof.npy", replay)
    results = dict(selected=winner["recipe"], samples=len(y), positives=int(y.sum()),
                   selection="70% FP at 80% recall + 30% smoothed FP at 80/85/90% recall (60/25/15, +/-2pp)",
                   warning="Training OOF used for model selection and thresholds. Not independent performance.",
                   source=hashes, model_sha256=sha(path), code_sha256=sha(Path(__file__)),
                   oof_sha256=sha(out/"oof.npy"), max_replay_error=float(abs(oof-replay).max()),
                   metrics=evaluate(y, replay), trials=trials)
    (out / "report.json").write_text(json.dumps(results, indent=2, allow_nan=False)+"\n")
    print("selected", winner, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("artifacts/pain-v4"))
    parser.add_argument("--out", type=Path, default=Path("artifacts/pain-v4-1/geometry"))
    train(**vars(parser.parse_args()))
