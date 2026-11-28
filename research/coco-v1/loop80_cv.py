"""Select a weighted ridge head using out-of-fold automatic crop predictions."""
import argparse
import csv
import json
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torchvision.models import efficientnet_b0, mobilenet_v3_small, MobileNet_V3_Small_Weights
from features import grouped_records
from train_auto import encode, select_crops

here = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('dataset', type=Path)
parser.add_argument('backbone', type=Path)
parser.add_argument('--efficientnet', action='store_true')
parser.add_argument('--supervised-weight', action='store_true')
args = parser.parse_args()
root, backbone = args.dataset, args.backbone
suffix = ('_efficientnet' if args.efficientnet else '') + ('_weighted' if args.supervised_weight else '')
torch.set_num_threads(4)
records, _, labels, groups, test = grouped_records(root)
boxes = json.loads((here/'ssd_boxes.json').read_text())
crops = select_crops(records, ~test, boxes, root)
group_by_path = {record[0]: group for record,group in zip(records,groups)}
crop_groups = np.array([group_by_path[path] for path,_,_ in crops])
net = efficientnet_b0() if args.efficientnet else mobilenet_v3_small()
net.load_state_dict(torch.load(backbone, weights_only=True))
net.classifier = nn.Identity()
net.eval()
x,y = encode(crops,net,MobileNet_V3_Small_Weights.DEFAULT.transforms())


def fit(mask, strength):
    values = x[mask]
    target = y[mask]
    mean = values.mean(axis=0)
    scale = values.std(axis=0).clip(.01)
    normalized = (values-mean)/scale
    if args.supervised_weight:
        difference = np.abs(normalized[target].mean(0)-normalized[~target].mean(0))
        variance = (normalized[target].var(0)+normalized[~target].var(0))/2
        relevance = (.05+difference/np.sqrt(variance.clip(.001)))**2
        relevance /= np.sqrt(np.mean(relevance**2))
        scale = scale / relevance
    z = np.column_stack(((values-mean)/scale,np.ones(len(values))))
    weights = np.where(target,.5/target.mean(),.5/(~target).mean())
    regularizer = strength*np.eye(z.shape[1])
    regularizer[-1,-1] = 0
    coef = np.linalg.solve(z.T@(weights[:,None]*z)+regularizer,z.T@(weights*(2*target.astype(float)-1)))
    w = coef[:-1]/scale
    return w, float(coef[-1]-mean@w)


folds = np.array_split(np.random.default_rng(19).permutation(np.unique(crop_groups)),5)
history = []
oof_by_strength = {}
for strength in (10,100,500,2000,8000):
    scores = np.full(len(x),np.nan)
    for fold in folds:
        valid = np.isin(crop_groups,fold)
        w,b = fit(~valid,strength)
        scores[valid] = x[valid]@w+b
    if not np.isfinite(scores).all():
        raise ValueError('Incomplete out-of-fold scores')
    oof_by_strength[strength] = scores
    grid = np.unique(scores)
    pred = scores[:,None]>=grid
    recall = (pred&y[:,None]).sum(0)/labels[~test].sum()
    specificity = (~pred&~y[:,None]).sum(0)/(~labels[~test]).sum()
    metric = (recall+specificity)/2
    idx = int(metric.argmax())
    history.append(dict(strength=strength, threshold=float(grid[idx]),balanced=float(metric[idx]),
                        recall=float(recall[idx]),specificity=float(specificity[idx])))
best = max(history,key=lambda row:row['balanced'])
w,b = fit(np.ones(len(x),dtype=bool), best['strength'])
net.classifier = nn.Linear(len(w),1)
with torch.no_grad():
    net.classifier.weight.copy_(torch.tensor(w[None]))
    net.classifier.bias.fill_(b-best['threshold'])
torch.jit.trace(net.eval(),torch.zeros(1,3,224,224)).save(str(here/f'face_crop_loop80_cv{suffix}.pt'))
(here/f'loop80_cv{suffix}_validation.json').write_text(json.dumps(dict(best=best,rounds=history),indent=2))
print(best,flush=True)

with (here/f'loop80_cv{suffix}_oof.csv').open('w', newline='') as stream:
    writer = csv.writer(stream)
    writer.writerow(['image','box','community_label','margin'])
    for (path, box, label), score in zip(crops, oof_by_strength[best['strength']]):
        writer.writerow([path.relative_to(root), box, label, float(score-best['threshold'])])
