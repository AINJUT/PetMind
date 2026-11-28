"""Train a binary classifier on annotated cat face crops. Run with DATASET BACKBONE."""
import csv
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image
import torch
from features import prepare

out = Path(__file__).resolve().parent
root, backbone = map(Path, sys.argv[1:])

net, transform, records, counts, x, y, groups, test = prepare(root, backbone)
mean = x[~test].mean(0)
scale = x[~test].std(0).clip(.01)
z = (x-mean)/scale
target = np.where(y[~test],1.,-1.)
weight = np.where(target==1,.5/(target==1).mean(),.5/(target==-1).mean())
design = np.column_stack([z,np.ones(len(z))])
a = design[~test]
penalty = 100*np.eye(a.shape[1])
penalty[-1,-1] = 0
coef = np.linalg.solve(a.T@(weight[:,None]*a)+penalty,a.T@(weight*target))
net.classifier = torch.nn.Linear(len(mean), 1)
with torch.no_grad():
    net.classifier.weight.copy_(torch.tensor(coef[:-1]/scale).reshape(1,-1))
    net.classifier.bias.fill_(coef[-1]-np.sum(coef[:-1]*mean/scale))
model = torch.jit.trace(net.eval(),torch.zeros(1,3,224,224))
model.save(str(out/'face_crop_classifier.pt'))
score = design @ coef
first = int(np.flatnonzero(test)[0])
path,_,box,_ = records[first]
with Image.open(path) as im, torch.inference_mode():
    actual = torch.jit.load(str(out/'face_crop_classifier.pt'))(transform(im.convert('RGB').crop(box))[None]).item()
np.testing.assert_allclose(actual,score[first],atol=1e-4)
pred = score[test]>=0
t = y[test]
with (out/'holdout.csv').open('w') as f:
    writer=csv.writer(f)
    writer.writerow(['image','family','box','label','margin'])
    for i in np.flatnonzero(test):
        path,g,box,label=records[i]
        writer.writerow([path.relative_to(root),g,box,label,score[i]])
report=dict(train_boxes=int(sum(~test)),test_boxes=int(sum(test)),train_groups=len(set(groups[~test])),test_groups=len(set(groups[test])),train_pain=int(y[~test].sum()),tp=int(sum(t&pred)),fp=int(sum(~t&pred)),tn=int(sum(~t&~pred)),fn=int(sum(t&~pred)),excluded=dict(counts))
(out/'results.json').write_text(json.dumps(report,indent=2))
print(report)
