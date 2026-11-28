"""Tune ridge regularization and decision threshold with grouped out-of-fold predictions."""
import csv
import json
import sys
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from features import prepare

out = Path(__file__).resolve().parent
root, backbone = map(Path, sys.argv[1:])
net, transform, records, _, x, y, groups, test = prepare(root, backbone)


def fit(mask, strength):
    values, target = x[mask], np.where(y[mask], 1., -1.)
    mean = values.mean(0)
    scale = values.std(0).clip(.01)
    design = np.column_stack([(values-mean)/scale, np.ones(len(values))])
    weights = np.where(target == 1, .5/(target == 1).mean(), .5/(target == -1).mean())
    penalty = strength*np.eye(design.shape[1])
    penalty[-1,-1] = 0
    coef = np.linalg.solve(design.T@(weights[:,None]*design)+penalty, design.T@(weights*target))
    return coef[:-1]/scale, coef[-1]-np.sum(coef[:-1]*mean/scale)


def metrics(actual, pred):
    tp, fp, tn, fn = [int(np.sum((actual==a)&(pred==b))) for a,b in [(1,1),(0,1),(0,0),(1,0)]]
    return dict(tp=tp, fp=fp, tn=tn, fn=fn, recall=tp/(tp+fn), precision=tp/max(1,tp+fp))


with (out/'holdout.csv').open() as f:
    previous = list(csv.DictReader(f))
keys = [(str(path.relative_to(root)),str(box),label) for i,(path,_,box,label) in enumerate(records) if test[i]]
assert keys == [(r['image'],r['box'],r['label']) for r in previous]
folds = np.array_split(np.random.default_rng(73).permutation(np.unique(groups[~test])),5)
choices = []
for strength in [100, 500, 2000, 8000]:
    oof = np.full(len(x), np.nan)
    for fold in folds:
        valid = np.isin(groups,fold)
        w,b = fit(~(test|valid),strength)
        oof[valid] = x[valid]@w+b
    for threshold in np.arange(-.6,.41,.025):
        m = metrics(y[~test],oof[~test]>=threshold)
        if m['recall'] >= .65:
            choices.append((m['precision'],m['recall'],strength,float(threshold)))
precision, recall, strength, threshold = max(choices)
w,b = fit(~test,strength)
b -= threshold
scores = x[test]@w+b
net.classifier = torch.nn.Linear(len(w),1)
with torch.no_grad():
    net.classifier.weight.copy_(torch.from_numpy(w[None]))
    net.classifier.bias.fill_(b)
model_path = out/'face_crop_round2.pt'
torch.jit.trace(net.eval(),torch.zeros(1,3,224,224)).save(str(model_path))
model = torch.jit.load(str(model_path)).eval()
i = np.flatnonzero(test)[0]
path,_,box,_ = records[i]
with Image.open(path) as im, torch.inference_mode():
    actual = model(transform(im.convert('RGB').crop(box))[None]).item()
np.testing.assert_allclose(actual,scores[0],atol=1e-4)
with (out/'holdout_round2.csv').open('w') as f:
    writer=csv.DictWriter(f,fieldnames=[*previous[0],'round2_margin'])
    writer.writeheader()
    for row, score in zip(previous,scores):
        writer.writerow(dict(row,round2_margin=float(score)))
report=dict(strength=strength,threshold=threshold,cv_precision=precision,cv_recall=recall,
            training_boxes=int((~test).sum()),holdout_boxes=int(test.sum()),holdout=metrics(y[test],scores>=0))
(out/'results_round2.json').write_text(json.dumps(report,indent=2))
print(report)
