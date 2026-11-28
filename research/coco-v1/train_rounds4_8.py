"""Fine-tune the last MobileNet blocks; select epoch and offset on training-side groups."""
import gc
import csv
import json
import sys
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from torch import nn
from features import prepare

torch.manual_seed(20261119)
out = Path(__file__).resolve().parent
root, backbone = map(Path, sys.argv[1:])
net, transform, records, _, maps, y, groups, test = prepare(root, backbone, frozen_blocks=-2)
maps = torch.from_numpy(maps)
targets = torch.tensor(y, dtype=torch.float32)
order = np.random.default_rng(19).permutation(np.unique(groups[~test]))
val = np.isin(groups, order[:round(.2*len(order))])
train = np.flatnonzero(~(test|val))
net.classifier = nn.Linear(576,1)
net.load_state_dict(torch.jit.load(str(out/"face_crop_round3.pt")).state_dict())
tail = nn.Sequential(net.features[-2:], net.avgpool, nn.Flatten(), net.classifier)
opt = torch.optim.AdamW([{'params':tail[0].parameters(),'lr':.00005},
                         {'params':net.classifier.parameters(),'lr':.0002}])
loss = nn.BCEWithLogitsLoss(pos_weight=torch.tensor((~y[train]).sum()/y[train].sum()))
def scores(mask):
    tail.eval()
    with torch.no_grad():
        return torch.cat([tail(batch).flatten() for batch in maps[mask].split(64)]).numpy()

# The round-3 artifact embeds a decision offset. Restore its raw logit for training.
previous = json.loads((out/'results_round3.json').read_text())
with torch.no_grad():
    net.classifier.bias.add_(previous['threshold'])
history = []
for number in range(4, 9):
    tail.train()
    for ix in torch.tensor(train)[torch.randperm(len(train))].split(32):
        opt.zero_grad()
        loss(tail(maps[ix]).flatten(), targets[ix]).backward()
        opt.step()
    validation = scores(val)
    choices = []
    for threshold in np.unique(validation):
        positive = validation >= threshold
        tp = int(sum(positive & y[val]))
        recall = tp / int(y[val].sum())
        if recall >= .65:
            choices.append((tp/int(positive.sum()), recall, float(threshold)))
    precision, recall, threshold = max(choices)
    net.eval()
    with torch.no_grad():
        original = net.classifier.bias.clone()
        net.classifier.bias.sub_(threshold)
        artifact = torch.jit.trace(net,torch.zeros(1,3,224,224))
        artifact.save(str(out/f'face_crop_round{number}.pt'))
        net.classifier.bias.copy_(original)
    history.append(dict(round=number,threshold=threshold,val_precision=precision,val_recall=recall))
    print('saved',history[-1],flush=True)
selection = max(history,key=lambda r:(r['val_precision'],r['val_recall']))['round']
rows = list(csv.DictReader((out/'holdout_round3.csv').open()))
ids = np.flatnonzero(test)
assert len(rows)==len(ids)
for row,i in zip(rows,ids):
    path,_,box,label=records[i]
    assert (row['image'],row['box'],row['label'])==(str(path.relative_to(root)),str(box),label)
# Evaluate saved artifacts on the actual image crops after all training is complete.
models = [torch.jit.load(str(out/f"face_crop_round{r['round']}.pt")).eval() for r in history]
margins = [[] for _ in models]
with torch.inference_mode():
    for start in range(0,len(ids),24):
        batch=[]
        for i in ids[start:start+24]:
            path,_,box,_=records[i]
            with Image.open(path) as im:
                batch.append(transform(im.convert('RGB').crop(box)))
        images=torch.stack(batch)
        for model,values in zip(models,margins):
            values.extend(model(images).flatten().tolist())
for run,values in zip(history,margins):
    pred=np.array(values)>=0
    t=y[test]
    run.update(tp=int(sum(t&pred)),fp=int(sum(~t&pred)),tn=int(sum(~t&~pred)),fn=int(sum(t&~pred)))
    for row,value in zip(rows,values):
        row[f"round{run['round']}_margin"]=value
with (out/'holdout_rounds4_8.csv').open('w') as f:
    writer=csv.DictWriter(f,fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
report=dict(selected_by_validation=selection,training_boxes=len(train),validation_boxes=int(val.sum()),
            holdout_boxes=len(ids),rounds=history)
(out/'results_rounds4_8.json').write_text(json.dumps(report,indent=2))
print(json.dumps(report),flush=True)
