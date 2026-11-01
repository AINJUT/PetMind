"""CPU-friendly feature extraction, head optimization, and held-out evaluation."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import time

import numpy as np
from PIL import ImageDraw
import torch
from torch import nn
from torch.utils.data import DataLoader, Dataset

from .data import crop_box, normalize_points, normalized_mean_error, read_image, restore_points
from .model import ARCHITECTURE, MULTISCALE_ARCHITECTURE, LandmarkModel, image_tensor, resolve_device


def fit_ridge_head(features, targets, train_indices, val_indices, val_rows,
                   padding=.1, alphas=(10., 100., 1000., 10000., 100000.)):
    """Fit each candidate on training only; select using validation NME only."""
    from sklearn.linear_model import Ridge
    if not train_indices or not val_indices or set(train_indices) & set(val_indices):
        raise ValueError('Training and validation indices must be nonempty and disjoint')
    x = np.asarray(features)
    y = np.asarray(targets).reshape(len(x), 96)
    mean = x[train_indices].mean(0)
    std = np.maximum(x[train_indices].std(0), .05)
    train_x = (x[train_indices]-mean)/std
    val_x = (x[val_indices]-mean)/std
    best, candidates = None, []
    for alpha in alphas:
        if not np.isfinite(alpha) or alpha <= 0:
            raise ValueError('Ridge alpha must be finite and positive')
        regression = Ridge(alpha=alpha, solver='cholesky').fit(train_x, y[train_indices])
        prediction = regression.predict(val_x).reshape(-1,48,2)
        val_error = metrics(prediction, val_rows, padding)['mean_nme']
        candidates.append({'alpha':float(alpha),'val_mean_nme':val_error})
        print(json.dumps(candidates[-1]),flush=True)
        if best is None or val_error < best['val_mean_nme']:
            best = {'alpha':float(alpha),'val_mean_nme':val_error,
                    'weight':regression.coef_.copy(), 'bias':np.asarray(regression.intercept_).copy(),
                    'feature_mean':mean,'feature_std':std}
    best['candidates'] = candidates
    return best


class FaceDataset(Dataset):
    def __init__(self, manifest: dict, image_size: int, padding: float):
        self.rows = manifest['records']
        self.root = Path(manifest['data_root'])
        self.image_size, self.padding = image_size, padding

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        row = self.rows[index]
        path = self.root / row['image']
        if hashlib.sha256(path.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError(f'Dataset changed after audit: {row["image"]}')
        image = read_image(path)
        box = crop_box(row['bbox'], image.size, self.padding)
        return image_tensor(image.crop(box), self.image_size), torch.from_numpy(normalize_points(row['landmarks'], box))


def metrics(predictions: np.ndarray, rows: list[dict], padding: float) -> dict:
    predicted_full = np.stack([restore_points(points, crop_box(row['bbox'], (row['width'], row['height']), padding))
                               for points, row in zip(predictions, rows)])
    scores = normalized_mean_error(predicted_full, np.array([row['landmarks'] for row in rows]),
                                   np.array([row['bbox'] for row in rows]))
    return {'count': len(rows), 'mean_nme': float(scores.mean()), 'median_nme': float(np.median(scores)),
            'p90_nme': float(np.quantile(scores, .9)), 'fraction_nme_above_0_1': float(np.mean(scores > .1))}


def train(manifest_path: str, out: str, epochs: int = 100, device: str = 'auto',
          batch_size: int = 32, image_size: int = 160, lr: float = 0.0002,
          patience: int = 15, threads: int = 4, pretrained: bool = True, solver: str = 'ridge', architecture: str = ARCHITECTURE) -> dict:
    if epochs < 1 or batch_size < 1 or image_size < 64:
        raise ValueError('epochs/batch_size must be positive; image_size must be >=64')
    manifest = json.loads(Path(manifest_path).read_text())
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    seed = manifest['seed']
    torch.set_num_threads(threads)
    torch.manual_seed(seed)
    np.random.seed(seed)
    random.seed(seed)
    selected_device = resolve_device(device)
    started = time.monotonic()
    padding = .1
    model = LandmarkModel(pretrained=pretrained, architecture=architecture).to(selected_device).eval()
    dataset = FaceDataset(manifest, image_size, padding)
    loader = DataLoader(dataset, batch_size=batch_size, shuffle=False, num_workers=0)
    cache_key = hashlib.sha256(f'{manifest["dataset_fingerprint"]}:{architecture}:{image_size}:{padding}:{pretrained}:{seed}'.encode()).hexdigest()
    cache_file = out / 'feature_cache.pt'
    cache = torch.load(cache_file, map_location='cpu', weights_only=True) if cache_file.exists() else {}
    if cache.get('key') == cache_key:
        all_features, all_targets = cache['features'], cache['targets']
        print('Using matching feature cache', flush=True)
    else:
        features, targets = [], []
        with torch.inference_mode():
            for batch_index, (images, target) in enumerate(loader):
                features.append(model.extract_features(images.to(selected_device)).cpu())
                targets.append(target)
                if batch_index % 10 == 0 or batch_index == len(loader) - 1:
                    print(f'Features {min((batch_index + 1) * batch_size, len(dataset))}/{len(dataset)}', flush=True)
        all_features, all_targets = torch.cat(features).clone(), torch.cat(targets).clone()
        torch.save({'key': cache_key, 'features': all_features, 'targets': all_targets}, cache_file)
    indices = {split: [i for i, row in enumerate(manifest['records']) if row['split'] == split]
               for split in ('train', 'val', 'test')}
    if any(not values for values in indices.values()):
        raise ValueError('Manifest must contain non-empty train/val/test splits')
    train_features = all_features[indices['train']]
    train_targets = all_targets[indices['train']]
    mean_shape = train_targets.mean(0)
    model.feature_mean.copy_(train_features.mean(0).to(selected_device))
    model.feature_std.copy_(train_features.std(0).clamp(min=.05).to(selected_device))
    model.head.bias.data.copy_(mean_shape.flatten().to(selected_device))
    optimizer = torch.optim.AdamW(model.head.parameters(), lr=lr, weight_decay=.01)
    loss_fn = nn.SmoothL1Loss(beta=.05)
    rows_by_split = {s: [manifest['records'][i] for i in ids] for s, ids in indices.items()}
    model_version = f'catflw-{datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")}-{manifest["dataset_fingerprint"][:8]}'
    baseline = {s: metrics(np.repeat(mean_shape.numpy()[None], len(rows), axis=0), rows, padding)
                for s, rows in rows_by_split.items() if s != 'train'}
    history, best_val, best_epoch = [], float('inf'), 0
    ridge_selection = None
    if solver == 'ridge':
        ridge_selection = fit_ridge_head(all_features.numpy(), all_targets.numpy(), indices['train'],
                                         indices['val'], rows_by_split['val'], padding)
        for name, value in [('feature_mean',ridge_selection['feature_mean']),('feature_std',ridge_selection['feature_std'])]:
            getattr(model,name).copy_(torch.from_numpy(value).to(selected_device))
        model.head.weight.data.copy_(torch.from_numpy(ridge_selection['weight']).to(selected_device))
        model.head.bias.data.copy_(torch.from_numpy(ridge_selection['bias']).to(selected_device))
        model.eval()
        best_val = ridge_selection['val_mean_nme']
        history = ridge_selection['candidates']
        torch.save({'schema_version':1,'architecture':architecture,'num_landmarks':48,
            'model_state':{k:v.detach().cpu() for k,v in model.state_dict().items()},'model_version':model_version,
            'dataset_fingerprint':manifest['dataset_fingerprint'],'image_size':image_size,'padding':padding,
            'best_epoch':None,'val_mean_nme':best_val,'mean_shape':mean_shape.tolist(),'pretrained':pretrained,
            'training_mode':'frozen_backbone_ridge_regression_head','ridge_alpha':ridge_selection['alpha']},out/'best.pt')
        (out/'history.json').write_text(json.dumps(history,indent=2))
    elif solver != 'adam':
        raise ValueError('solver must be ridge or adam')
    for epoch in range(1, epochs + 1) if solver == 'adam' else []:
        model.head.train()
        model.dropout.train()
        order = torch.randperm(len(train_features))
        running_loss = 0.
        for start in range(0, len(order), batch_size):
            ids = order[start:start + batch_size]
            optimizer.zero_grad(set_to_none=True)
            output = model.predict_features(train_features[ids].to(selected_device))
            loss = loss_fn(output, train_targets[ids].to(selected_device))
            loss.backward()
            optimizer.step()
            running_loss += float(loss.item()) * len(ids)
        model.eval()
        with torch.inference_mode():
            val_predictions = model.predict_features(all_features[indices['val']].to(selected_device)).cpu().numpy()
        val = metrics(val_predictions, rows_by_split['val'], padding)
        history.append({'epoch': epoch, 'train_loss': running_loss / len(order), 'val_mean_nme': val['mean_nme']})
        print(json.dumps(history[-1]), flush=True)
        if val['mean_nme'] < best_val:
            best_val, best_epoch = val['mean_nme'], epoch
            checkpoint = {'schema_version': 1, 'architecture': architecture, 'num_landmarks': 48,
                          'model_state': {k: v.detach().cpu() for k, v in model.state_dict().items()},
                          'model_version': model_version, 'dataset_fingerprint': manifest['dataset_fingerprint'],
                          'image_size': image_size, 'padding': padding, 'best_epoch': best_epoch,
                          'val_mean_nme': best_val, 'mean_shape': mean_shape.tolist(),
                          'pretrained': pretrained, 'training_mode': 'frozen_backbone_trained_regression_head'}
            torch.save(checkpoint, out / 'best.pt')
        (out / 'history.json').write_text(json.dumps(history, indent=2))
        if epoch - best_epoch >= patience:
            print(f'Early stopping; best epoch={best_epoch}', flush=True)
            break
    checkpoint = torch.load(out / 'best.pt', map_location='cpu', weights_only=True)
    model.load_state_dict(checkpoint['model_state'])
    model.eval()
    results = {}
    with torch.inference_mode():
        for split in ('val', 'test'):
            predictions = model.predict_features(all_features[indices[split]].to(selected_device)).cpu().numpy()
            results[split] = metrics(predictions, rows_by_split[split], padding)
            save_examples(predictions, rows_by_split[split], manifest['data_root'], padding, out / f'{split}_examples', limit=8)
    report = {'model_version': model_version, 'architecture': architecture, 'device': str(selected_device),
              'dataset_fingerprint': manifest['dataset_fingerprint'], 'best_epoch': best_epoch,
              'epochs_completed': len(history), 'elapsed_seconds': time.monotonic() - started,
              'training_mode': checkpoint['training_mode'], 'pretrained': pretrained,
              'metric': 'Mean Euclidean landmark error / original ground-truth face-box diagonal (lower is better)',
              'evaluation_box_source': 'ground_truth_annotations', 'metrics': results,
              'mean_shape_baseline': baseline, 'config': {'seed': seed, 'image_size': image_size, 'padding': padding,
                'lr': lr, 'batch_size': batch_size, 'threads': threads, 'patience': patience},
              'limitations': manifest['audit']['limitations'] + ['Evaluation uses annotated face boxes, not detector outputs.',
                  'No clinical pain/FGS labels; this checkpoint must not be used to estimate pain.',
                  'Test labels are excluded from fitting and validation-based hyperparameter selection.',
                  'No breed/short-head subgroup or external clinical validation.']}
    if ridge_selection:
        report['ridge_alpha'] = ridge_selection['alpha']
        report['validation_candidates'] = ridge_selection['candidates']
        report['best_epoch'] = None
        report['epochs_completed'] = 0
        report['config']['solver'] = solver
        report['limitations'].append('Exploratory development: an earlier Adam run was evaluated on this same test partition; this is not a fresh external holdout.')
    (out / 'metrics.json').write_text(json.dumps(report, indent=2, ensure_ascii=False))
    return report


def save_examples(predictions, rows, data_root, padding, out, limit=8):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    # Ordered examples are reproducible and not selected for low error.
    for prediction, row in list(zip(predictions, rows))[:limit]:
        image = read_image(Path(data_root) / row['image'])
        points = restore_points(prediction, crop_box(row['bbox'], image.size, padding))
        draw = ImageDraw.Draw(image)
        radius = max(2, round(max(image.size) / 300))
        for x, y in row['landmarks']:
            draw.ellipse((x-radius, y-radius, x+radius, y+radius), outline='#00ff00', width=2)
        for x, y in points:
            draw.line((x-radius, y-radius, x+radius, y+radius), fill='#ff3366', width=2)
            draw.line((x-radius, y+radius, x+radius, y-radius), fill='#ff3366', width=2)
        draw.rectangle((0, 0, min(image.width, 330), 20), fill='#000000')
        draw.text((3, 3), 'GREEN circles: labels; RED crosses: predictions', fill='white')
        image.thumbnail((1000, 1000))
        image.save(out / f'{row["id"]}.jpg', quality=90)


def evaluate(manifest_path: str, checkpoint_path: str, split: str = 'test', device: str = 'cpu') -> dict:
    from .inference import LandmarkPredictor
    manifest = json.loads(Path(manifest_path).read_text())
    predictor = LandmarkPredictor(checkpoint_path, device)
    if predictor.training_fingerprint != manifest['dataset_fingerprint']:
        raise ValueError('Evaluation manifest fingerprint does not match the training split manifest')
    rows = [r for r in manifest['records'] if r['split'] == split]
    predictions = []
    for row in rows:
        path = Path(manifest['data_root']) / row['image']
        if hashlib.sha256(path.read_bytes()).hexdigest() != row['sha256']:
            raise ValueError(f'Dataset changed after audit: {row["image"]}')
        predictions.append(predictor.predict(read_image(path), row['bbox'])['landmarks'])
    errors = normalized_mean_error(np.array(predictions), np.array([r['landmarks'] for r in rows]), np.array([r['bbox'] for r in rows]))
    return {'split': split, 'count': len(rows), 'mean_nme': float(errors.mean()), 'median_nme': float(np.median(errors)),
            'model_version': predictor.model_version, 'bbox_source': 'ground_truth_annotations'}
