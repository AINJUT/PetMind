"""Cross-fitted 48-point landmarks for V4. Only COCO training-box crops are fitted.

The frozen feature extractor is an ImageNet checkpoint, *not* the older PetMind
landmark or detector checkpoints. SSD boxes are optional inference-only inputs.
For an outer fold i the training row from j uses a model excluding both i and j.
The assessment rows from i use a model excluding i. An excluded row is all NaN.
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import math
import shutil
from pathlib import Path
import time

import numpy as np
from PIL import Image
import torch
from torch.nn import functional as F
from torchvision.models import mobilenet_v3_small


VERSION = 'petmind-v4-mobile48-v1'
CHECKSUM = '047dcff4addef86ea5bc2eff13c9614dc11f47ab1160d0a71a25e7db994f4e1f'
VIEWS = ('manual', 'ssd')
FOLDS = tuple(range(5))
SIDE = 224
PADDING = .12
MIRROR = [0, 3, 2, 1, 8, 9, 10, 11, 4, 5, 6, 7, 13, 12, 15, 14,
          16, 17, 20, 21, 18, 19, 31, 30, 29, 28, 27, 26, 25, 24, 23, 22,
          35, 34, 33, 32, 41, 40, 39, 38, 37, 36, 43, 42, 45, 44, 47, 46]


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_rows(path, split):
    rows = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    if not rows or any(row['split'] != split for row in rows):
        raise ValueError(f'Expected only {split} rows')
    if len({row['key'] for row in rows}) != len(rows):
        raise ValueError('Duplicate row keys')
    folds = {row['fold'] for row in rows}
    if split == 'train':
        if folds - {-1} != set(FOLDS):
            raise ValueError('Expected five folds, with -1 for excluded rows')
        for field in ('group', 'image_path'):
            assigned = {}
            for row in rows:
                k = row['fold']
                if k >= 0 and assigned.setdefault(row[field], k) != k:
                    raise ValueError(f'{field} spans multiple folds')
    elif split != 'valid' or folds != {-1}:
        raise ValueError('Validation rows must have fold = -1')
    return rows


def crop_bounds(bbox, size):
    box = np.asarray(bbox, dtype=float)
    if box.shape != (4,) or not np.isfinite(box).all():
        raise ValueError('Need finite xyxy box')
    x, y, r, b = box
    w, h = size
    if not (0 <= x < r <= w + 1e-4 and 0 <= y < b <= h + 1e-4):
        raise ValueError(f'Box outside image: {bbox} vs {size}')
    px, py = (r-x)*PADDING, (b-y)*PADDING
    return (max(0, math.floor(x-px)), max(0, math.floor(y-py)),
            min(w, math.ceil(r+px)), min(h, math.ceil(b+py)))


def mirrored(points):
    """Horizontal flip of normalized coordinates, preserving anatomical indices."""
    result = points[..., MIRROR, :].clone()
    result[..., 0] = 1 - result[..., 0]
    return result


def backbone(weights=None):
    net = mobilenet_v3_small(weights=None)
    if weights is not None:
        if sha256(weights) != CHECKSUM:
            raise ValueError('Unexpected MobileNet checkpoint. Use the exact ImageNet weights.')
        net.load_state_dict(torch.load(weights, map_location='cpu', weights_only=True))
    return net.features[:12].eval().requires_grad_(False).to(memory_format=torch.channels_last)


def crop_pixels(image, bounds):
    return np.asarray(image.crop(bounds).convert('RGB').resize((SIDE, SIDE), Image.Resampling.BILINEAR))


@torch.inference_mode()
def features(net, pixels):
    x = torch.from_numpy(np.stack(pixels)).float() / 255.
    x = (x - torch.tensor([.485, .456, .406])) / torch.tensor([.229, .224, .225])
    x = torch.cat((x, x.flip(2))).permute(0, 3, 1, 2)
    parts = []
    for i, layer in enumerate(net):
        x = layer(x)
        if i in (3, 8, 11):
            parts.append(F.adaptive_avg_pool2d(x, 7).flatten(1))
    return torch.stack(torch.cat(parts, 1).chunk(2), 1)


def extract(net, rows, batch_size):
    """Create manual and optional detector feature/pixel transform buffers."""
    n = len(rows)
    bounds = torch.full((n, 2, 4), torch.nan)
    # 24 + 48 + 96 channels in a 7x7 spatial grid.
    values = torch.full((n, 2, 2, 168*49), torch.nan)
    pixels, indices = [], []

    def flush():
        if pixels:
            indices_tensor = torch.tensor(indices)
            values[indices_tensor[:, 0], indices_tensor[:, 1]] = features(net, pixels)
            pixels.clear()
            indices.clear()

    for i, row in enumerate(rows):
        if row['split'] == 'train' and row['fold'] < 0:
            continue
        with Image.open(row['image_path']) as im:
            if im.size != (row['width'], row['height']):
                raise ValueError(f"Image dimensions changed for {row['key']}")
            for v, key in enumerate(('bbox', 'ssd_bbox')):
                if row[key] is None:
                    if v == 0:
                        raise ValueError('Missing manual box')
                    continue
                box = crop_bounds(row[key], im.size)
                bounds[i, v] = torch.tensor(box)
                pixels.append(crop_pixels(im, box))
                indices.append((i, v))
                if len(pixels) == batch_size:
                    flush()
        if i % 100 == 99:
            print(f"Encoded {i+1}/{n}", flush=True)
    flush()
    return values, bounds


def targets(rows, bounds):
    result = torch.full((len(rows), 48, 2), torch.nan)
    for i, row in enumerate(rows):
        if row['split'] != 'train':
            raise ValueError('Validation landmarks cannot be used for training')
        if row['landmarks'] is None or row['fold'] < 0:
            continue
        pts = torch.as_tensor(row['landmarks'], dtype=torch.float32)
        if pts.shape != (48, 2) or not torch.isfinite(pts).all():
            raise ValueError('Malformed landmark target')
        box = bounds[i, 0]
        result[i] = (pts-box[:2]) / (box[2:]-box[:2])
    return torch.stack([result, mirrored(result)], 1)


def ridge(x, y):
    """Primal readout via a regularized dual solve, all statistics fit locally."""
    x = x.flatten(0, 1)
    y = y.flatten(0, 1).reshape(len(x), 96)
    if not len(x) or not torch.isfinite(x).all() or not torch.isfinite(y).all():
        raise ValueError('Empty or non-finite training rows')
    sd, mu = torch.std_mean(x, dim=0, correction=0)
    sd = sd.clamp_min(.05)
    z = (x-mu)/sd
    intercept = y.mean(0)
    gram = z @ z.T
    # Unit regularization after feature normalization by sqrt(number of features).
    gram.diagonal().add_(z.shape[1])
    dual = torch.cholesky_solve(y-intercept, torch.linalg.cholesky(gram))
    weight = (z.T @ dual) / sd[:, None]
    return {'weight': weight, 'bias': intercept - mu @ weight}


def predict(head, x, bounds):
    """Return original-pixel coordinates. Non-detections propagate as NaNs."""
    points = (x @ head['weight'] + head['bias']).unflatten(-1, (48, 2))
    avg = .5 * (points[..., 0, :, :] + mirrored(points[..., 1, :, :]))
    return avg * (bounds[..., None, 2:] - bounds[..., None, :2]) + bounds[..., None, :2]


def cross_fit(values, bounds, target, folds):
    """Compute 5 OOF models + 10 unordered exclusion pairs + final refit."""
    folds = torch.as_tensor(folds)
    known = target.isfinite().flatten(1).all(1) & (folds >= 0)
    pred = torch.full((len(folds), 2, 48, 2), torch.nan)
    nested = torch.full((5, *pred.shape), torch.nan)
    audit = []
    for length in (1, 2, 0):
        for excluded in itertools.combinations(FOLDS, length):
            held = torch.zeros_like(known)
            for k in excluded:
                held |= (folds == k)
            fit = known & ~held
            head = ridge(values[fit, 0], target[fit])
            audit.append({'excluded_folds': list(excluded), 'fit_count': int(fit.sum()),
                          'fit_indices_sha256': hashlib.sha256(np.flatnonzero(fit.numpy()).astype('<i8').tobytes()).hexdigest()})
            if length:
                p = predict(head, values[held], bounds[held])
                if length == 1:
                    pred[held] = p
                    nested[excluded[0], held] = p
                else:
                    i, j = excluded
                    held_folds = folds[held]
                    nested[i, folds == j] = p[held_folds == j]
                    nested[j, folds == i] = p[held_folds == i]
            print(f"Excluded {excluded}, fitted {int(fit.sum())} manual faces", flush=True)
    return pred, nested, head, audit


def metrics(rows, predictions, views=VIEWS):
    """Evaluation only. Normalize both protocols by the manual COCO diagonal."""
    out = {}
    for view_id, name in enumerate(views):
        p = np.asarray(predictions[:, view_id])
        mask = np.isfinite(p).all((1, 2)) & np.array([r['landmarks'] is not None for r in rows])
        ix = np.flatnonzero(mask)
        if not len(ix):
            out[name] = {'count': 0}
            continue
        gt = np.asarray([rows[i]['landmarks'] for i in ix])
        box = np.asarray([rows[i]['bbox'] for i in ix])
        diagonal = np.linalg.norm(box[:, 2:] - box[:, :2], axis=1)
        per_point = np.linalg.norm(p[ix] - gt, axis=-1) / diagonal[:, None]
        nme = per_point.mean(axis=1)
        out[name] = {'count': len(ix), 'mean_nme': float(nme.mean()),
                     'median_nme': float(np.median(nme)), 'p90_nme': float(np.quantile(nme, .90)),
                     'pck_005': float((per_point <= .05).mean()),
                     'eye_nme': float(per_point[:, [1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 36, 37, 38, 39, 40, 41]].mean()),
                     'ear_nme': float(per_point[:, 22:32].mean())}
    return out


def save_predictions(dest, rows, pred, nested=None, views=VIEWS):
    fields = {'keys': np.asarray([row['key'] for row in rows])}
    folds = np.asarray([row['fold'] for row in rows])
    if nested is not None:
        fields['folds'] = folds
    for v, name in enumerate(views):
        key = 'bbox' if name == 'manual' else name + '_bbox'
        expected = np.array([row.get(key) is not None or name == 'manual' for row in rows])
        if nested is not None:
            expected &= folds >= 0
            fields['nested_'+name] = np.asarray(nested[:, :, v])
        fields[name] = np.asarray(pred[:, v])
        for a in (fields[name], fields.get('nested_'+name)):
            if a is not None and not (np.isfinite(a[..., expected, :, :]).all() and np.isnan(a[..., ~expected, :, :]).all()):
                raise ValueError(f'Unexpected missing/invalid {name} prediction')
    tmp = dest.with_suffix('.tmp.npz')
    np.savez(tmp, **fields)
    tmp.replace(dest)



DINO_VERSION = 'petmind-v4-dino48-v1'
DINO_SOURCE = '029d9f7a4ebe6652816dc388f7d56a37420affd819ac28d74327f97d2eb213cb'


def read_maps(feature_dir, rows, mode):
    """Verify each cache key, encoder, crop and mode. Stop on stale data."""
    source = feature_dir / f"{rows[0]['split']}_{mode}.npz"
    with np.load(source, allow_pickle=False) as z:
        meta = json.loads(z['meta'].item())
        if (meta['source'], meta['mode'], meta['size'], meta['pad']) != (DINO_SOURCE, mode, SIDE, PADDING):
            raise ValueError(f'Wrong feature encoder or crop mode: {source}')
        if not np.array_equal(z['keys'], [r['key'] for r in rows]):
            raise ValueError('Feature and landmark row order differ')
        box_key = 'bbox' if mode == 'manual' else mode + '_bbox'
        boxes = np.array([crop_bounds(r[box_key], (r['width'], r['height'])) if r[box_key] is not None
                          else (0, 0, 0, 0) for r in rows])
        if not np.array_equal(boxes, z['crops']):
            raise ValueError('Crop transforms disagree')
        arr = z['maps']
        if arr.shape != (len(rows), 384, 16, 16) or not np.isfinite(arr).all():
            raise ValueError('Invalid patch grid')
        return torch.from_numpy(arr), torch.from_numpy(boxes).float()


class SpatialHead(torch.nn.Module):
    """Patch-to-heatmap decoder. Coarse spatial priors use in-fold points only."""
    def __init__(self):
        super().__init__()
        nn = torch.nn
        self.project = nn.Sequential(nn.Conv2d(384, 96, 1, bias=False), nn.BatchNorm2d(96), nn.SiLU())
        self.decode = nn.Sequential(nn.Conv2d(100, 64, 3, padding=1, bias=False), nn.BatchNorm2d(64),
                                    nn.SiLU(), nn.Conv2d(64, 48, 1))
        axis = (torch.arange(16, dtype=torch.float32) + .5) / 16
        grid = torch.stack(torch.meshgrid(axis, axis, indexing='xy'), -1)
        xy = (grid.permute(2, 0, 1) - .5) * 4
        self.register_buffer('grid', grid.reshape(256, 2))
        self.register_buffer('coord', torch.cat([xy, xy.square()], 0).unsqueeze(0))
        self.register_buffer('prior', torch.zeros((1, 48, 256)))

    def set_prior(self, target):
        if target.ndim != 3 or target.shape[1:] != (48, 2) or not torch.isfinite(target).all():
            raise ValueError('In-fold targets must be finite')
        sd, mu = torch.std_mean(torch.cat([target, mirrored(target)]), dim=0, correction=0)
        residual = self.grid[None] - mu[:, None]
        self.prior[0] = -.5 * (residual / (sd * 2).clamp_min(.09)[:, None]).square().sum(-1)

    def forward(self, x):
        z = torch.cat([self.project(x), self.coord.expand(len(x), -1, -1, -1)], 1)
        return self.decode(z).flatten(2) + self.prior

    def loss(self, logits, y):
        # Smooth targets at sub-patch precision, plus explicit orbital and ear vectors.
        residual = (self.grid[None, None] - y[:, :, None]) * 16
        target = F.softmax(-residual.square().sum(-1) / (2*.70**2), dim=-1)
        ce = -(target * F.log_softmax(logits, dim=-1)).sum(-1).mean()
        delta = (F.softmax(logits, dim=-1) @ self.grid - y) * 16
        point = F.smooth_l1_loss(delta, torch.zeros_like(delta), beta=.25)
        pair = delta[:, [6, 10, 4, 8, 24, 29, 19]] - delta[:, [7, 11, 5, 9, 22, 31, 21]]
        relation = F.smooth_l1_loss(pair, torch.zeros_like(pair), beta=.15)
        return ce + .55*point + .25*relation


def fit_spatial(x, y, seed, device, epochs, batch=48):
    """Input arrays are already filtered to the fitting fold. No early stopping."""
    rng = np.random.default_rng(seed)
    torch.manual_seed(seed)
    model = SpatialHead()
    model.set_prior(y)
    model.to(device, memory_format=torch.channels_last)
    opt = torch.optim.AdamW(model.parameters(), lr=.002, weight_decay=.02)
    schedule = torch.optim.lr_scheduler.OneCycleLR(
        opt, max_lr=.003, total_steps=epochs*math.ceil(len(x)/batch), pct_start=.15,
        div_factor=6, final_div_factor=20)
    x = x.to(device=device, dtype=torch.float32, memory_format=torch.channels_last)
    y = y.to(device)
    for _ in range(epochs):
        order = rng.permutation(len(x))
        for j in range(0, len(x), batch):
            ix = torch.tensor(order[j:j+batch], device=device)
            maps = torch.index_select(x, 0, ix)
            gt = torch.index_select(y, 0, ix)
            if rng.random() < .5:
                maps, gt = maps.flip(-1), mirrored(gt)
            if rng.random() < .4:
                dx, dy = rng.integers(-1, 2, size=2).tolist()
                maps = maps.roll((dy, dx), (-2, -1))
                gt = gt + gt.new_tensor([dx/16, dy/16])
            opt.zero_grad(set_to_none=True)
            loss = model.loss(model(maps), gt)
            loss.backward()
            opt.step()
            schedule.step()
    if not torch.isfinite(loss).item():
        raise ValueError('Non-finite localization loss')
    return model.eval().requires_grad_(False)


@torch.inference_mode()
def predict_maps(model, maps, boxes, batch=64):
    """Maps shape [N,384,16,16], padded crop bounds [N,4], output in pixels."""
    result = torch.full((len(maps), 48, 2), torch.nan)
    present = torch.nonzero((boxes[:, 2:] > boxes[:, :2]).all(1)).flatten()
    for ix in present.split(batch):
        if not len(ix):
            continue
        x = maps[ix].to(device=model.grid.device, dtype=torch.float32, memory_format=torch.channels_last)
        logits = model(torch.cat([x, x.flip(-1)]))
        points = F.softmax(logits, dim=-1) @ model.grid
        raw, flip = points.cpu().chunk(2)
        xy = .5 * (raw + mirrored(flip))
        b = boxes[ix]
        result[ix] = xy * (b[:, None, 2:] - b[:, None, :2]) + b[:, None, :2]
    return result


def spatial_train(rows_path, out, feature_dir, device, epochs):
    rows = load_rows(rows_path, 'train')
    folds = torch.tensor([r['fold'] for r in rows])
    x, bounds = read_maps(feature_dir, rows, 'manual')
    # No boxes from any detector enter fit_spatial or the spatial prior.
    xs, bssd = read_maps(feature_dir, rows, 'ssd')
    y = targets(rows, bounds[:, None])[:, 0]
    known = y.isfinite().flatten(1).all(1) & (folds >= 0)
    pred = torch.full((len(rows), 2, 48, 2), torch.nan)
    nested = torch.full((5, *pred.shape), torch.nan)
    runs = []
    signature = dict(version=DINO_VERSION, init_sha256=DINO_SOURCE, train_sha256=sha256(rows_path),
                     feature_sha256=sha256(feature_dir / 'train_manual.npz'), epochs=epochs)
    for length in (1, 2, 0):
        for excluded in itertools.combinations(FOLDS, length):
            start = time.monotonic()
            held = torch.zeros_like(known)
            for k in excluded:
                held |= (folds == k)
            fit = known & ~held
            seed = 20261221 + sum(1 << k for k in excluded)
            info = dict(excluded_folds=list(excluded), fit_count=int(fit.sum()), seed=seed,
                        fit_indices_sha256=hashlib.sha256(np.flatnonzero(fit.numpy()).astype('<i8').tobytes()).hexdigest())
            dest = out / ('excluded_' + '_'.join(map(str, excluded)) + '.pt' if length else 'model.pt')
            if dest.exists():
                saved = torch.load(dest, map_location='cpu', weights_only=True)
                if saved['training'] != info or any(saved[key] != val for key, val in signature.items()):
                    raise ValueError('Stale spatial checkpoint: use a fresh output directory')
                net = SpatialHead()
                net.load_state_dict(saved['head'])
                net.to(device, memory_format=torch.channels_last).eval().requires_grad_(False)
            else:
                net = fit_spatial(x[fit], y[fit], seed, device, epochs)
                state = dict(signature, training=info, head={k:v.cpu() for k,v in net.state_dict().items()})
                torch.save(state, dest.with_suffix('.tmp'))
                dest.with_suffix('.tmp').replace(dest)
            runs.append(dict(info, checkpoint_sha256=sha256(dest)))
            if length:
                p = torch.stack([predict_maps(net, x[held], bounds[held]),
                                 predict_maps(net, xs[held], bssd[held])], 1)
                if length == 1:
                    pred[held] = p
                    nested[excluded[0], held] = p
                else:
                    i, j = excluded
                    held_folds = folds[held]
                    nested[i, folds == j] = p[held_folds == j]
                    nested[j, folds == i] = p[held_folds == i]
            print('excluded', excluded, 'train', int(fit.sum()), 'seconds', round(time.monotonic()-start, 2), flush=True)
            if length == 1 and excluded == (4,):
                print('manual OOF landmark metrics', metrics(rows, pred)['manual'], flush=True)
    save_predictions(out / 'train.npz', rows, pred, nested)
    return dict(signature, checkpoint_sha256=sha256(out / 'model.pt'), fit=runs, oof=metrics(rows, pred))


def validate(rows_path, out, feature_dir, method, batch, stage):
    model = out / 'model.pt'
    trained = json.loads((out / 'train.json').read_text())
    if trained['checkpoint_sha256'] != sha256(model):
        raise ValueError('Model does not match training record')
    predictor = LandmarkPredictor(model)
    rows = load_rows(rows_path, 'valid')
    views = ('clean',) if stage == 'valid_clean' else VIEWS
    if method == 'dino' and predictor.version == DINO_VERSION:
        p = torch.stack([predict_maps(predictor.net, *read_maps(feature_dir, rows, view))
                         for view in views], dim=1)
    elif method == 'mobile' and predictor.version == VERSION:
        inputs = rows if views == VIEWS else [dict(r, ssd_bbox=r['clean_bbox']) for r in rows]
        x, b = extract(predictor.net, inputs, batch)
        p = predict(predictor.head, x, b)
        if views != VIEWS:
            p = p[:, 1:]
    else:
        raise ValueError('Selected method differs from the frozen checkpoint')
    save_predictions(out / (stage+'.npz'), rows, p, views=views)
    return {'version': predictor.version, 'checkpoint_sha256': sha256(model),
            'valid_sha256': sha256(rows_path), 'validation': metrics(rows, p, views)}


class LandmarkPredictor:
    """Load one offline checkpoint. Call with a PIL image and an xyxy pixel box."""
    def __init__(self, path, vision=None):
        state = torch.load(path, map_location='cpu', weights_only=True)
        self.version = state['version']
        if self.version == DINO_VERSION and state['init_sha256'] == DINO_SOURCE:
            self.net = SpatialHead()
            self.net.load_state_dict(state['head'])
            self.net.eval().requires_grad_(False)
            self.vision = vision
            return
        if state['version'] != VERSION or state['init_sha256'] != CHECKSUM:
            raise ValueError('Unsupported landmark checkpoint')
        self.net = backbone()
        self.net.load_state_dict(state['encoder'])
        self.head = state['head']

    def from_map(self, fmap, crop):
        if self.version != DINO_VERSION:
            raise ValueError('DINO map requires the DINO landmark head')
        if np.shape(fmap) != (384, 16, 16) or np.shape(crop) != (4,):
            raise ValueError('Expected one feature grid and one crop')
        return predict_maps(self.net, torch.as_tensor(fmap)[None], torch.as_tensor(crop)[None])[0].numpy()

    def __call__(self, image, bbox):
        if self.version == DINO_VERSION:
            if self.vision is None:
                raise ValueError('Supply vision=Vision(dinov2_path) or use from_map(fmap, crop)')
            maps, _, crops = self.vision.encode([image], [bbox])
            return self.from_map(maps[0], crops[0])
        bounds = crop_bounds(bbox, image.size)
        x = features(self.net, [crop_pixels(image, bounds)])
        return predict(self.head, x, torch.tensor([bounds]))[0].numpy()


def train(rows_path, out, weights, batch):
    rows = load_rows(rows_path, 'train')
    net = backbone(weights)
    x, b = extract(net, rows, batch)
    y = targets(rows, b)
    p, nested, head, audit = cross_fit(x, b, y, [r['fold'] for r in rows])
    model = out / 'model.pt'
    tmp = model.with_suffix('.tmp')
    torch.save({'version': VERSION, 'init_sha256': CHECKSUM, 'encoder': net.state_dict(),
                'head': head, 'train_sha256': sha256(rows_path)}, tmp)
    tmp.replace(model)
    save_predictions(out / 'train.npz', rows, p, nested)
    return {'version': VERSION, 'checkpoint_sha256': sha256(model), 'train_sha256': sha256(rows_path),
            'fit': audit, 'oof': metrics(rows, p)}



def freeze(rows_path, out):
    """Promote only the lowest manual-box OOF mean NME, before validation."""
    rows = load_rows(rows_path, 'train')
    manifest = sha256(rows_path)
    keys = np.array([r['key'] for r in rows])
    folds = np.array([r['fold'] for r in rows])
    eligible = folds >= 0
    sites = eligible & np.array([r['landmarks'] is not None for r in rows])
    results = {}
    for method, version in (('mobile', VERSION), ('dino', DINO_VERSION)):
        src = out / method
        record = json.loads((src / 'train.json').read_text())
        if (record['version'] != version or record['train_sha256'] != manifest
                or record['checkpoint_sha256'] != sha256(src / 'model.pt')):
            raise ValueError('Mismatched model or training manifest')
        expected_exclusions = {x for n in (1, 2, 0) for x in itertools.combinations(FOLDS, n)}
        if len(record['fit']) != len(expected_exclusions):
            raise ValueError('Incorrect number of fits')
        for fit in record['fit']:
            excluded = tuple(fit['excluded_folds'])
            if excluded not in expected_exclusions:
                raise ValueError('Missing or repeated fold model')
            expected_exclusions.remove(excluded)
            ix = np.flatnonzero(sites & ~np.isin(folds, excluded))
            digest = hashlib.sha256(ix.astype('<i8').tobytes()).hexdigest()
            if len(ix) != fit['fit_count'] or digest != fit['fit_indices_sha256']:
                raise ValueError('Fitted rows do not match expected training folds')
        with np.load(src / 'train.npz', allow_pickle=False) as data:
            if not np.array_equal(data['keys'], keys) or not np.array_equal(data['folds'], folds):
                raise ValueError('Candidate predictions use different folds')
            p = data['manual']
            nested = data['nested_manual']
            if not (np.isfinite(p[eligible]).all() and np.isfinite(nested[:, eligible]).all()
                    and np.isnan(p[~eligible]).all() and np.isnan(nested[:, ~eligible]).all()
                    and np.array_equal(p[eligible], nested[folds[eligible], np.flatnonzero(eligible)])):
                raise ValueError('Incomplete or non-cross-fitted landmark predictions')
            score = metrics(rows, p[:, None], ('manual',))['manual']
            if score != record['oof']['manual'] or score['count'] != int(sites.sum()):
                raise ValueError('Candidate manual NME could not be reproduced')
        results[method] = {'manual': score, 'checkpoint_sha256': record['checkpoint_sha256'],
                           'predictions_sha256': sha256(src / 'train.npz')}
    method = min(results, key=lambda key: results[key]['manual']['mean_nme'])
    for name in ('train.json', 'model.pt', 'train.npz'):
        dest = out / name
        source = out / method / name
        if dest.exists() and sha256(dest) != sha256(source):
            raise ValueError('Use a new destination to avoid replacing frozen weights')
    for name in ('train.json', 'model.pt', 'train.npz'):
        shutil.copyfile(out / method / name, out / name)
    return {'selection': 'lowest manual OOF mean NME', 'train_sha256': manifest,
            'method': method, 'candidates': results, 'checkpoint_sha256': results[method]['checkpoint_sha256']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage', choices=('train', 'freeze', 'valid', 'valid_clean'))
    parser.add_argument('--alignment', type=Path, default=Path('artifacts/pain-v4/alignment'))
    parser.add_argument('--out', type=Path, default=Path('artifacts/pain-v4/landmarks'))
    parser.add_argument('--weights', type=Path, default=Path('backend/data/torch-cache/hub/checkpoints/mobilenet_v3_small-047dcff4.pth'))
    parser.add_argument('--method', choices=('mobile', 'dino'), default='mobile')
    parser.add_argument('--features', type=Path, default=Path('artifacts/pain-v4/features'))
    parser.add_argument('--epochs', type=int, default=24)
    parser.add_argument('--device', default='cpu')
    parser.add_argument('--threads', type=int, default=3)
    parser.add_argument('--batch', type=int, default=16)
    args = parser.parse_args()
    if args.threads < 1 or args.batch < 1 or args.epochs < 1:
        parser.error('positive threads, epochs and batch required')
    torch.set_num_threads(args.threads)
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.alignment / (args.stage + '.jsonl')
    start = time.monotonic()
    if args.stage == 'freeze':
        report = freeze(args.alignment / 'train.jsonl', args.out)
    elif args.stage != 'train':
        report = validate(path, args.out, args.features, args.method, args.batch, args.stage)
    elif args.method == 'dino':
        report = spatial_train(path, args.out, args.features, args.device, args.epochs)
    else:
        report = train(path, args.out, args.weights, args.batch)
    report['seconds'] = round(time.monotonic()-start, 2)
    (args.out / (args.stage + '.json')).write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
