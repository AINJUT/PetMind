"""Training-only operating points. Higher scores indicate stronger pain cues."""
import numpy as np


def check(y, s):
    y = np.asarray(y)
    s = np.asarray(s, dtype=float)
    if y.ndim != 1 or s.shape != y.shape or set(y.tolist()) != {0, 1} or not np.isfinite(s).all():
        raise ValueError("Expected aligned binary labels of both classes and finite scores")
    return y.astype(int), s


def curve(y, s):
    y, s = check(y, s)
    values = np.unique(s)
    cut = np.r_[values[0], values[:-1] / 2 + values[1:] / 2, np.nextafter(values[-1], np.inf)]
    # Exact scores tie. Use the right value when a representable midpoint does not exist.
    cut[1:-1] = np.where(cut[1:-1] <= values[:-1], values[1:], cut[1:-1])
    tp = y.sum() - np.searchsorted(np.sort(s[y == 1]), cut)
    tn = np.searchsorted(np.sort(s[y == 0]), cut)
    return cut, tp, tn, tp / y.sum(), tn / (len(y) - y.sum())


def thresholds(y, s):
    cut, tp, tn, rec, spec = curve(y, s)
    acc = (tp + tn) / len(y)
    ba = (rec + spec) * .5
    utility = .6 * ba + .4 * acc
    smooth = np.convolve(np.pad(utility, 6, mode="edge"), np.ones(13) / 13, mode="valid")
    result = {"accuracy": float(cut[acc.argmax()]), "balanced": float(cut[ba.argmax()])}
    for mode, floor in (("primary", .75), ("recall70", .70), ("recall80", .80)):
        result[mode] = float(cut[np.where(rec >= floor, smooth, -np.inf).argmax()])
    return result


def metrics(y, s, threshold):
    y, s = check(y, s)
    if not np.isscalar(threshold) or not np.isfinite(threshold):
        raise ValueError("Expected a finite scalar threshold")
    pred = s >= threshold
    tp, tn = int(y[pred].sum()), int((1 - y[~pred]).sum())
    fp, fn = int(pred.sum()) - tp, int(y.sum()) - tp
    recall, spec = tp / (tp + fn), tn / (tn + fp)
    return dict(accuracy=(tp + tn) / len(y), balanced_accuracy=(recall + spec) / 2,
                recall=recall, specificity=spec, precision=tp / max(tp + fp, 1),
                tp=tp, tn=tn, fp=fp, fn=fn)


def summary(y, s, folds):
    y, s = check(y, s)
    cut, tp, tn, rec, spec = curve(y, s)
    auc = float((np.diff(spec) * (rec[1:] + rec[:-1]) * .5).sum())
    precision = tp / np.maximum(tp + len(y) - y.sum() - tn, 1)
    ap = float((-np.diff(rec) * precision[:-1]).sum())
    ts = thresholds(y, s)
    results = {k: metrics(y, s, t) for k, t in ts.items()}
    parts = [metrics(y[folds == k], s[folds == k], ts["primary"]) for k in range(5)]
    p = results["primary"]
    # Limited ranking influence from a single lucky operating point.
    spread = float(np.std([r["balanced_accuracy"] for r in parts]))
    rank = .45 * auc + .2 * ap + .35 * (.6 * p["balanced_accuracy"] + .4 * p["accuracy"]) - .15 * spread
    return dict(roc_auc=auc, average_precision=ap, rank=rank, thresholds=ts, results=results,
                fold_primary=parts, fold_balanced_std=spread)
