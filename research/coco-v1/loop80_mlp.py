"""Train regularized nonlinear heads over SSD cat-face embeddings."""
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
torch.manual_seed(77)
valid = torch.tensor((v-mean)/scale)
best = None
history = []
for hidden in (16, 48, 96):
    for dropout in (.2, .5):
        head = nn.Sequential(nn.Linear(train.shape[1],hidden),nn.GELU(),
                             nn.Dropout(dropout),nn.Linear(hidden,1))
        optimizer = torch.optim.AdamW(head.parameters(),lr=.001,weight_decay=.05)
        loss = nn.BCEWithLogitsLoss(pos_weight=torch.tensor(float((~y).sum()/y.sum())))
        for epoch in range(1,16):
            head.train()
            for batch in torch.randperm(len(y)).split(64):
                optimizer.zero_grad()
                loss(head(train[batch]).flatten(),target[batch]).backward()
                optimizer.step()
            head.eval()
            with torch.no_grad():
                scores = head(valid).flatten().numpy()
            grid = np.unique(scores)
            pred = scores[:,None]>=grid
            recall = (pred & t[:,None]).sum(0)/labels[validation].sum()
            specificity = (~pred & ~t[:,None]).sum(0)/(~labels[validation]).sum()
            metric = (recall+specificity)/2
            idx = int(metric.argmax())
            row = dict(hidden=hidden,dropout=dropout,epoch=epoch,balanced=float(metric[idx]),
                       recall=float(recall[idx]),specificity=float(specificity[idx]))
            history.append(row)
            if best is None or row['balanced'] > best['balanced']:
                best = row
                weights = {name: param.clone() for name,param in head.state_dict().items()}
                threshold = float(grid[idx])
print(best,flush=True)
head = nn.Sequential(nn.Linear(train.shape[1],best['hidden']),nn.GELU(),
                     nn.Dropout(best['dropout']),nn.Linear(best['hidden'],1))
head.load_state_dict(weights)
with torch.no_grad():
    normalized_weight = head[0].weight / torch.tensor(scale)
    head[0].bias.sub_(normalized_weight @ torch.tensor(mean))
    head[0].weight.copy_(normalized_weight)
    head[-1].bias.sub_(threshold)
net.classifier = head
torch.jit.trace(net.eval(),torch.zeros(1,3,224,224)).save(str(here/'face_crop_loop80_mlp.pt'))
(here/'loop80_mlp_validation.json').write_text(json.dumps(dict(best=best,rounds=history),indent=2))
