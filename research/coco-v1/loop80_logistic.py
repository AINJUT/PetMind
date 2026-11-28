"""Train class-weighted logistic heads over SSD cat-face embeddings."""
import json
import sys
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torchvision.models import mobilenet_v3_small, MobileNet_V3_Small_Weights

from features import grouped_records
from train_auto import encode, select_crops

here = Path(__file__).resolve().parent
root = Path(sys.argv[1])
torch.set_num_threads(4)
records, _, labels, groups, test = grouped_records(root)
order = np.random.default_rng(19).permutation(np.unique(groups[~test]))
validation = np.isin(groups, order[:round(.2*len(order))])
boxes = json.loads((here/'ssd_boxes.json').read_text())
net = mobilenet_v3_small()
net.classifier = nn.Linear(576, 1)
net.load_state_dict(torch.jit.load(str(here/'face_crop_round5.pt')).state_dict())
net.classifier = nn.Identity()
net.eval()
transform = MobileNet_V3_Small_Weights.DEFAULT.transforms()
x, y = encode(select_crops(records, ~(test|validation), boxes, root), net, transform)
v, t = encode(select_crops(records, validation, boxes, root), net, transform)
mean, scale = x.mean(0), x.std(0).clip(.01)
train = torch.tensor((x-mean)/scale)
target = torch.tensor(y, dtype=torch.float32)
best = None
history = []
for penalty in (.0001, .001, .01, .1, 1.):
    for ratio in (1., 3., 7.):
        head = nn.Linear(train.shape[1], 1)
        with torch.no_grad():
            head.weight.zero_()
            head.bias.zero_()
        optimizer = torch.optim.LBFGS(head.parameters(), max_iter=60, line_search_fn='strong_wolfe')

        def loss():
            optimizer.zero_grad()
            logits = head(train).flatten()
            objective = nn.functional.binary_cross_entropy_with_logits(
                logits, target, pos_weight=torch.tensor(ratio)
            ) + penalty * head.weight.square().sum()
            objective.backward()
            return objective

        optimizer.step(loss)
        w = head.weight.detach().numpy().ravel()/scale
        b = head.bias.item()-mean@w
        score = v@w+b
        thresholds = np.unique(score)
        pred = score[:,None] >= thresholds
        recall = (pred & t[:,None]).sum(0)/labels[validation].sum()
        specificity = (~pred & ~t[:,None]).sum(0)/(~labels[validation]).sum()
        metric = (recall+specificity)/2
        idx = int(metric.argmax())
        row = dict(penalty=penalty, class_weight=ratio, balanced=float(metric[idx]),
                   recall=float(recall[idx]), specificity=float(specificity[idx]))
        history.append(row)
        if best is None or row['balanced'] > best['balanced']:
            best = row
            parameters = w, float(b-thresholds[idx])
w,b = parameters
net.classifier = nn.Linear(len(w),1)
with torch.no_grad():
    net.classifier.weight.copy_(torch.from_numpy(w[None]))
    net.classifier.bias.fill_(b)
torch.jit.trace(net.eval(),torch.zeros(1,3,224,224)).save(str(here/'face_crop_loop80_logistic.pt'))
(here/'loop80_logistic_validation.json').write_text(json.dumps(dict(best=best,rounds=history),indent=2))
print(best,flush=True)
