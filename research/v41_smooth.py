"""Smooth V4.1 geometry using only predicted points at inference.

Distillation uses out-of-group predictions of a teacher on manually annotated
training points. The outer held fold never enters teacher fitting, input
scaling, calibration or loss computation.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from .v41_geometry import canonical, features, inputs, sha

VERSION = "petmind-4.1-geometry-smooth"


def design(points, layout):
    """Left-right invariant descriptors of eye aperture, ears, muzzle and pose."""
    p = canonical(points)

    def d(i, j):
        return np.linalg.norm(p[:, i] - p[:, j], axis=-1).clip(min=.01)

    def two(a, b):
        return (a+b)*.5, np.abs(a-b)

    h = np.column_stack([d(6, 7), d(10, 11)])
    width = np.column_stack([d(4, 5), d(8, 9)])
    ratio = h / width.clip(.12, .85)
    eye = [*two(*h.T), *two(*width.T), *two(*ratio.T),
           *two(d(6, 3), d(10, 1)), *two(d(7, 3), d(11, 1)),
           *two(d(38, 3), d(39, 1)), *two(d(36, 37), d(40, 41)),
           (h.sum(1) / width.sum(1)), h.max(1), h.min(1), ratio.max(1), ratio.min(1)]
    ears = [d(24, 29), d(26, 27), d(22, 31), *two(d(3, 24), d(1, 29)),
            *two(d(3, 22), d(1, 31)), *two(d(22, 26), d(27, 31)),
            *two(p[:, 24, 1], p[:, 29, 1]), d(24, 29) / d(22, 31),
            *two(d(26, 3), d(27, 1))]
    lower = [d(19, 21), d(32, 35), d(42, 43), d(46, 47), d(14, 15), d(0, 2),
             p[:, 0, 1], np.abs(p[:, 0, 0]), *two(d(3, 0), d(1, 0)), *two(d(21, 0), d(19, 0)),
             *two(d(3, 32), d(1, 35)), *two(d(46, 21), d(47, 19))]
    if layout == "shape":
        return np.column_stack(eye + ears + lower)
    if layout == "joint":
        return np.column_stack([*eye, features(points, "paired")])
    if layout == "simple":
        return np.column_stack([*eye[:10], *ears[:9], *lower[:12]])
    raise ValueError("Unknown feature layout")


def scale_fit(x):
    # Winsorization prevents a poorly localized eye center from setting the scale.
    lo, hi = np.quantile(x, [.025, .975], axis=0)
    v = x.clip(lo, hi)
    return dict(center=v.mean(0), scale=v.std(0).clip(min=.008))


def scale_apply(x, pars):
    z = (x - pars["center"]) / pars["scale"]
    return 3 * np.tanh(z / 3)


def teacher(x, y, groups, known, fit):
    """Return soft targets for fit only. Unannotated secondary faces keep their labels."""
    from sklearn.linear_model import LogisticRegression

    scores = y[fit].astype(float)
    for j in np.unique(groups[fit]):
        subset = fit[(groups[fit] != j) & known[fit]]
        dest = np.flatnonzero((groups[fit] == j) & known[fit])
        if not len(dest):
            continue
        pars = scale_fit(x[subset])
        lm = LogisticRegression(C=.02, max_iter=500, tol=1e-7)
        lm.fit(scale_apply(x[subset], pars), y[subset])
        scores[dest] = lm.predict_proba(scale_apply(x[fit[dest]], pars))[:, 1]
    return scores


def data(root):
    nested, y, folds, hashes = inputs(root)
    manifest = root / "alignment/train.jsonl"
    records = [json.loads(line) for line in manifest.read_text().splitlines()]
    if not all(r["split"] == "train" for r in records):
        raise ValueError("Training manifest contains non-training rows")
    rows = [r for r in records if r["fold"] >= 0]
    keys = hashlib.sha256("\n".join(r["key"] for r in rows).encode()).hexdigest()
    if (keys != hashes["keys_sha256"] or not np.array_equal(y, [r["label"] for r in rows])
            or not np.array_equal(folds, [r["fold"] for r in rows])):
        raise ValueError("Manifest split mismatch")
    known = np.array([r["landmarks"] is not None for r in rows])
    human = np.asarray([rows[i]["landmarks"] for i in np.flatnonzero(known)])
    target = np.full((len(y), design(human[:1], "shape").shape[1]), np.nan)
    target[known] = design(human, "shape")
    hashes["train_sha256"] = sha(manifest)
    return nested, y, folds, known, target, hashes


def operating(y, scores, need):
    pos = np.sort(scores[y == 1])
    boundary = float(pos[-need])
    other = float(np.max(scores[scores < boundary], initial=-np.inf))
    t = .5*(other+boundary) if np.isfinite(other) else boundary
    t = t if t > other else boundary
    high = scores >= t
    tp = int(y[high].sum())
    fp = int(high.sum()-tp)
    return dict(tp=tp, fp=fp, threshold=t, recall=tp/int(y.sum()), precision=tp/(tp+fp))


def evaluate(y, folds, s):
    from sklearn.metrics import average_precision_score, roc_auc_score

    if not np.isfinite(s).all():
        raise ValueError("Nonfinite training predictions")
    points = {n: operating(y, s, n) for n in range(154, 173)}
    t = points[166]["threshold"]
    recalls, fprs = [], []
    for k in range(5):
        recalls.append(float(np.mean(s[(folds == k) & (y == 1)] >= t)))
        fprs.append(float(np.mean(s[(folds == k) & (y == 0)] >= t)))
    variability = float(np.std(recalls) + np.std(fprs))
    cost = sum(w * np.mean([points[n+j]["fp"] for j in range(-2, 3)])
               for n, w in [(156, .2), (166, .6), (170, .2)])
    cost = .75*cost + .25*points[166]["fp"] + 100*variability
    return dict(cost=float(cost), auc=float(roc_auc_score(y, s)), ap=float(average_precision_score(y, s)),
                fold_recall=recalls, fold_fpr=fprs, points={str(n): points[n] for n in (156, 166, 170)})


def fit_mlp(x, y, soft, cfg, seed):
    """Fit six independently initialized two-layer heads in one CPU batch."""
    import torch
    from torch import nn
    from torch.nn import functional as F

    torch.manual_seed(seed)
    pars = scale_fit(x)
    z = torch.from_numpy(scale_apply(x, pars)).float()
    _, alpha, positive, epochs, noise = cfg
    target = torch.as_tensor((1-alpha)*y + alpha*soft, dtype=torch.float32)
    heads, width = 6, 32
    w = nn.Parameter(torch.randn(heads, x.shape[1], width) / np.sqrt(x.shape[1]))
    b = nn.Parameter(torch.zeros(heads, 1, width))
    out = nn.Parameter(torch.randn(heads, width, 1) / width**.5)
    bias = nn.Parameter(torch.full((heads, 1, 1), -1.))
    optim = torch.optim.AdamW([w, b, out, bias], lr=.011, weight_decay=.04)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(optim, epochs, eta_min=.0005)
    pos = torch.tensor(positive)
    for _ in range(epochs):
        for ix in torch.randperm(len(y)).split(128):
            v = z[ix].expand(heads, -1, -1)
            v = v + noise * torch.randn_like(v)
            h = torch.tanh(torch.bmm(F.dropout(v, p=.15), w) + b)
            pred = (torch.bmm(F.dropout(h, p=.2), out) + bias).squeeze(2)
            loss = F.binary_cross_entropy_with_logits(pred, target[ix].expand_as(pred), pos_weight=pos)
            optim.zero_grad(set_to_none=True)
            loss.backward()
            optim.step()
        sched.step()
    with torch.no_grad():
        replay = (torch.matmul(torch.tanh(torch.matmul(z, w)+b), out)+bias).mean(0).squeeze(1)
    pars.update({k: t.detach().numpy() for k, t in zip(("w", "b", "out", "bias"), (w, b, out, bias))})
    np.testing.assert_allclose(forward(x, pars), replay.numpy(), atol=3e-6, rtol=1e-6)
    return pars


def forward(x, pars):
    z = scale_apply(x, pars)
    a = np.tanh(z @ pars["w"] + pars["b"])
    return (a @ pars["out"] + pars["bias"]).mean(0).ravel()


def predict(points, model_path, *, fold=None):
    """Scores for a batch of predicted pixel landmarks. Higher is more pain-like."""
    if fold is not None and fold not in range(5):
        raise ValueError("Invalid fold")
    prefix = ("full" if fold is None else str(fold)) + "_"
    with np.load(model_path, allow_pickle=False) as z:
        if str(z["version"]) != VERSION:
            raise ValueError("Unexpected geometry version")
        x = design(points, str(z["layout"]))
        state = {k[len(prefix):]: z[k] for k in z.files if k.startswith(prefix)}
    return forward(x, state)


def search(root):
    import torch
    torch.set_num_threads(2)
    nested, y, folds, known, human, hashes = data(root)
    fit_sets = [np.flatnonzero(folds != k) for k in range(5)]
    teachers = [teacher(human, y, folds, known, fit) for fit in fit_sets]
    stats = []
    best = None
    for layout in ("simple", "shape", "joint"):
        blocks = [design(p, layout) for p in nested]
        for settings in [(0., 2., 20, .05), (.45, 2., 20, .05), (.8, 2., 20, .05),
                         (.45, 4., 32, .12), (.8, 4., 32, .12)]:
            cfg = [layout, *settings]
            scores, models = np.full(len(y), np.nan), {}
            for k, fit in enumerate(fit_sets):
                held = folds == k
                params = fit_mlp(blocks[k][fit], y[fit], teachers[k], cfg, 4100+k)
                scores[held] = forward(blocks[k][held], params)
                models.update({f"{k}_{name}": arr for name, arr in params.items()})
            s = evaluate(y, folds, scores)
            stats.append(dict(cfg=cfg, **s))
            print(cfg, round(s["cost"], 3), [i["fp"] for i in s["points"].values()], round(s["auc"], 4), flush=True)
            if best is None or s["cost"] < best[0]:
                best = s["cost"], cfg, models, scores
    _, cfg, state, oof = best
    full = nested[folds, np.arange(len(y))]
    soft = teacher(human, y, folds, known, np.arange(len(y)))
    model = fit_mlp(design(full, cfg[0]), y, soft, cfg, 4105)
    state.update({f"full_{name}": arr for name, arr in model.items()})
    return dict(cfg=cfg, hashes=hashes, stats=stats, best=evaluate(y, folds, oof)), state, oof, full, folds


def train(root, out):
    from threadpoolctl import threadpool_limits
    out.mkdir(parents=True, exist_ok=True)
    with threadpool_limits(2):
        result, state, oof, points, folds = search(root)
    model = out / "model.npz"
    np.savez_compressed(model, version=VERSION, layout=result["cfg"][0], **state)
    replay = np.empty_like(oof)
    for k in range(5):
        replay[folds == k] = predict(points[folds == k], model, fold=k)
    np.testing.assert_allclose(oof, replay, atol=1e-10, rtol=0.)
    np.testing.assert_allclose(predict(points[0], model), predict(points, model)[:1], atol=1e-10)
    np.save(out / "oof.npy", replay)
    report = dict(selected=result["cfg"], source=result["hashes"], samples=len(oof),
                  max_delta=float(np.abs(oof-replay).max()), code_sha256=sha(Path(__file__)),
                  model_sha256=sha(model), oof_sha256=sha(out/"oof.npy"),
                  metrics=result["best"], trials=result["stats"])
    (out/"report.json").write_text(json.dumps(report, indent=2, allow_nan=False)+"\n")
    print("winner", result["cfg"], result["best"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("artifacts/pain-v4"))
    parser.add_argument("--out", type=Path, default=Path("artifacts/pain-v4-1/smooth"))
    train(**vars(parser.parse_args()))
