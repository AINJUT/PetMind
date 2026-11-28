"""Fine-tune the last MobileNet blocks; select epoch and offset on training-side groups."""
import copy
import csv
import json
import sys
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from torch import nn
from features import prepare

torch.manual_seed(2026)
out = Path(__file__).resolve().parent
root, backbone = map(Path, sys.argv[1:])
net, transform, records, _, maps, y, groups, test = prepare(root, backbone, frozen_blocks=-2)
maps = torch.from_numpy(maps)
targets = torch.tensor(y, dtype=torch.float32)
order = np.random.default_rng(19).permutation(np.unique(groups[~test]))
val = np.isin(groups, order[:round(.2*len(order))])
train = np.flatnonzero(~(test|val))
net.classifier = nn.Linear(576,1)
tail = nn.Sequential(net.features[-2:], net.avgpool, nn.Flatten(), net.classifier)
opt = torch.optim.AdamW([{'params':tail[0].parameters(),'lr':.0002},
                         {'params':net.classifier.parameters(),'lr':.001}])
loss = nn.BCEWithLogitsLoss(pos_weight=torch.tensor((~y[train]).sum()/y[train].sum()))
def scores(mask):
    tail.eval()
    with torch.no_grad():
        return torch.cat([tail(batch).flatten() for batch in maps[mask].split(64)]).numpy()

best = None
for epoch in range(1,9):
    tail.train()
    for ix in torch.tensor(train)[torch.randperm(len(train))].split(32):
        opt.zero_grad()
        loss(tail(maps[ix]).flatten(), targets[ix]).backward()
        opt.step()
    s = scores(val)
    for threshold in np.unique(s):
        p = s >= threshold
        recall = (p & y[val]).sum()/y[val].sum()
        precision = (p & y[val]).sum()/p.sum()
        if recall >= .65 and (best is None or (precision,recall)>best[:2]):
            best = (precision,recall,epoch,float(threshold),copy.deepcopy(tail.state_dict()))
    print('epoch',epoch,'best validation precision',round(best[0],3),flush=True)
precision,recall,epoch,threshold,state=best
tail.load_state_dict(state)
with torch.no_grad():
    net.classifier.bias.sub_(threshold)
s = scores(test)
rows=list(csv.DictReader((out/'holdout_round2.csv').open()))
indices=np.flatnonzero(test)
assert len(rows)==len(indices)
for row,i,score in zip(rows,indices,s):
    path,_,box,label=records[i]
    assert (row['image'],row['box'],row['label'])==(str(path.relative_to(root)),str(box),label)
    row['round3_margin']=float(score)
net.eval()
artifact=out/'face_crop_round3.pt'
torch.jit.trace(net,torch.zeros(1,3,224,224)).save(str(artifact))
path,_,box,_=records[indices[0]]
with Image.open(path) as im, torch.no_grad():
    actual=torch.jit.load(str(artifact)).eval()(transform(im.convert('RGB').crop(box))[None]).item()
np.testing.assert_allclose(actual,s[0],atol=.0001)
with (out/'holdout_round3.csv').open('w') as stream:
    writer=csv.DictWriter(stream,fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
p=s>=0
t=y[test]
report=dict(fit=len(train),validation=int(val.sum()),holdout=len(s),selected_epoch=epoch,
            threshold=threshold,val_precision=precision,val_recall=recall,
            tp=int(sum(t&p)),fp=int(sum(~t&p)),tn=int(sum(~t&~p)),fn=int(sum(t&~p)))
(out/'results_round3.json').write_text(json.dumps(report,indent=2))
print(report)
