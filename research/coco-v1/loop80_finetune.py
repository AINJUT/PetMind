"""Fine-tune the final backbone layers; select epoch and offset on training-side groups."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path

import numpy as np
import torch
from torch import nn
from features import grouped_records
from train_auto import select_crops, encode
from torchvision.models import mobilenet_v3_small, resnet18, resnet50, MobileNet_V3_Small_Weights

out = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('dataset', type=Path)
initializer = parser.add_mutually_exclusive_group()
initializer.add_argument('--fresh-backbone', type=Path)
initializer.add_argument('--resnet18', type=Path)
initializer.add_argument('--dino-last-block', type=Path)
parser.add_argument('--exclude-duplicate-groups', type=Path)
parser.add_argument('--epochs', type=int, choices=range(1, 25))
parser.add_argument('--mixup', action='store_true')
parser.add_argument('--focal', action='store_true')
parser.add_argument('--trainable-blocks', type=int, choices=(2,3,4), default=2)
parser.add_argument('--resnet-stages', type=int, choices=(1, 2), default=1)
parser.add_argument('--seed', type=int, default=2026)
parser.add_argument('--balanced-sampler', action='store_true')
args = parser.parse_args()
torch.manual_seed(args.seed)
if args.exclude_duplicate_groups and not (args.fresh_backbone or args.resnet18 or args.dino_last_block):
    parser.error('Duplicate-group exclusion requires a fresh backbone')
if (args.resnet18 or args.dino_last_block) and args.trainable_blocks != 2:
    parser.error('--trainable-blocks applies only to MobileNet')
if args.resnet_stages != 1 and not args.resnet18:
    parser.error('--resnet-stages requires --resnet18')
root = args.dataset
suffix = '_dedup' if args.exclude_duplicate_groups else ('_fresh' if args.fresh_backbone or args.resnet18 else '')
if args.dino_last_block:
    suffix += '_dino_last_block'
if args.resnet18:
    suffix += '_resnet18'
    if args.resnet_stages != 1:
        suffix += f'_stages{args.resnet_stages}'
torch.set_num_threads(4)
records, _, labels, groups, test = grouped_records(root)
order = np.random.default_rng(19).permutation(np.unique(groups[~test]))
validation = np.isin(groups, order[:round(.2*len(order))])
if args.epochs is not None:
    suffix += f'_epochs{args.epochs}'
if args.mixup:
    suffix += "_mixup"
if args.trainable_blocks != 2:
    suffix += f"_blocks{args.trainable_blocks}"
if args.seed != 2026:
    suffix += f"_seed{args.seed}"
rng = np.random.default_rng(args.seed)
if args.focal:
    suffix += "_focal"
if args.balanced_sampler:
    suffix += "_sampler"
excluded_groups = set()
if args.exclude_duplicate_groups:
    with args.exclude_duplicate_groups.open() as stream:
        excluded_paths = {row['training_image'] for row in csv.DictReader(stream)}
    excluded_groups = {group for record, group in zip(records, groups)
                       if record[0].relative_to(root).as_posix() in excluded_paths}
excluded = np.isin(groups, list(excluded_groups))
validation &= ~excluded
boxes = json.loads((out/'ssd_boxes.json').read_text())
training_crops = select_crops(records, ~(test | validation | excluded), boxes, root)
validation_crops = select_crops(records, validation, boxes, root)
if args.dino_last_block:
    net = resnet50()
    feature_count = net.fc.in_features
    net.fc = nn.Identity()
    net.load_state_dict(torch.load(args.dino_last_block, weights_only=True, map_location='cpu'))
    classifier = net.fc = nn.Linear(feature_count, 1)
    prefix = nn.Sequential(*list(net.children())[:-3], *list(net.layer4.children())[:-1]).eval()
    tail = nn.Sequential(net.layer4[-1], net.avgpool, nn.Flatten(), classifier)
elif args.resnet18:
    net = resnet18()
    net.load_state_dict(torch.load(args.resnet18, weights_only=True, map_location='cpu'))
    classifier = net.fc = nn.Linear(net.fc.in_features, 1)
    layers = list(net.children())
    split = len(layers) - 2 - args.resnet_stages
    prefix = nn.Sequential(*layers[:split]).eval()
    tail = nn.Sequential(nn.Sequential(*layers[split:-2]), net.avgpool, nn.Flatten(), classifier)
else:
    net = mobilenet_v3_small()
    if args.fresh_backbone:
        net.load_state_dict(torch.load(args.fresh_backbone, weights_only=True, map_location='cpu'))
    classifier = net.classifier = nn.Linear(576, 1)
    if not args.fresh_backbone:
        net.load_state_dict(torch.jit.load(str(out/'face_crop_round5.pt')).state_dict())
    prefix = net.features[:-args.trainable_blocks]
    tail = nn.Sequential(net.features[-args.trainable_blocks:], net.avgpool, nn.Flatten(), classifier)
net.eval()
transform = MobileNet_V3_Small_Weights.DEFAULT.transforms()
features, y = encode(training_crops + validation_crops, prefix, transform)
maps = torch.from_numpy(features)
targets = torch.tensor(y, dtype=torch.float32)
train = np.arange(len(training_crops))
val = np.arange(len(y)) >= len(training_crops)
opt = torch.optim.AdamW([{'params':tail[0].parameters(),'lr':.00008},
                         {'params':classifier.parameters(),'lr':.0004}])
positive_weight = float((~y[train]).sum()/y[train].sum())
sampling_weights = None
if args.balanced_sampler:
    group_by_path = {record[0]: group for record, group in zip(records, groups)}
    keys = [(group_by_path[path], label) for path, _, label in training_crops]
    counts = Counter(keys)
    weights = np.array([1 / counts[key] for key in keys])
    training_labels = y[train]
    for mask in (training_labels, ~training_labels):
        weights[mask] /= 2 * weights[mask].sum()
    sampling_weights = torch.from_numpy(weights)
    positive_weight = 1.0
loss = nn.BCEWithLogitsLoss(pos_weight=torch.tensor(positive_weight))

def training_loss(logits, labels):
    if not args.focal:
        return loss(logits, labels)
    positive = -nn.functional.logsigmoid(logits) * torch.sigmoid(-logits).square()
    negative = -nn.functional.logsigmoid(-logits) * torch.sigmoid(logits).square()
    return (positive_weight*labels*positive + (1-labels)*negative).mean()

def scores(mask):
    tail.eval()
    with torch.no_grad():
        return torch.cat([tail(batch).flatten() for batch in maps[mask].split(64)]).numpy()

best = -1
history = []
for epoch in range(1, (args.epochs or 12) + 1):
    tail.train()
    order = (torch.randperm(len(train)) if sampling_weights is None
             else torch.multinomial(sampling_weights, len(train), replacement=True))
    for ix in torch.tensor(train)[order].split(32):
        opt.zero_grad()
        features, labels_batch = maps[ix], targets[ix]
        if args.mixup:
            fraction = float(rng.beta(.3, .3))
            perm = torch.randperm(len(ix))
            features = fraction*features + (1-fraction)*features[perm]
            labels_batch = fraction*labels_batch + (1-fraction)*labels_batch[perm]
        training_loss(tail(features).flatten(), labels_batch).backward()
        opt.step()
    margins = scores(val)
    threshold_grid = np.unique(margins)
    pred = margins[:, None] >= threshold_grid
    recall = (pred & y[val,None]).sum(0) / labels[validation].sum()
    specificity = (~pred & ~y[val,None]).sum(0) / (~labels[validation]).sum()
    balanced = (recall + specificity) / 2
    idx = int(np.argmax(balanced))
    accuracy = (pred[:, idx] == y[val]).sum() / validation.sum()
    row = dict(epoch=epoch, accuracy=float(accuracy), balanced=float(balanced[idx]), recall=float(recall[idx]),
               specificity=float(specificity[idx]), threshold=float(threshold_grid[idx]))
    history.append(row)
    if row['balanced'] > best:
        best = row['balanced']
        with torch.no_grad():
            net.eval()
            original = classifier.bias.clone()
            classifier.bias.sub_(row['threshold'])
            path = out/f'face_crop_loop80_finetuned{suffix}.pt'
            tmp = path.with_suffix('.tmp')
            torch.jit.trace(net,torch.zeros(1,3,224,224)).save(str(tmp))
            torch.jit.load(str(tmp))
            tmp.replace(path)
            classifier.bias.copy_(original)
    (out/f'loop80_finetuned{suffix}_validation.json').write_text(json.dumps(history,indent=2))
    print(row,flush=True)
    if args.epochs is None and best >= .8:
        break
