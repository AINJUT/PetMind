"""Read-only comparison of frozen classifiers on the historical holdout."""
import csv
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from petmind.ai.catflw_inference import CatFLWLandmarks

root, checkpoint = map(Path, sys.argv[1:])
here = Path(__file__).resolve().parent
torch.set_num_threads(2)
predictor = CatFLWLandmarks(checkpoint)
rows = list(csv.DictReader((here / 'samples.csv').open()))
held = {r['filename'] for r in csv.DictReader((here / 'v3_holdout.csv').open())}
test = [r for r in rows if r['filename'] in held]
train = [r for r in rows if r['filename'] not in held]
assert len(test) == len(held) == 21
assert len({r['filename'] for r in rows}) == len(rows)
def groups(part):
    return {r['filename'].rsplit('_', 1)[0] for r in part}
def hashes(part):
    return {hashlib.sha256((root/'images'/r['filename']).read_bytes()).digest() for r in part}
print('group overlap, exact image overlap:', len(groups(train)&groups(test)), len(hashes(train)&hashes(test)))
features = {'manual': [], 'predicted': []}
for r in test:
    name = Path(r['filename'])
    ann = json.loads((root/'labels'/name.with_suffix('.json')).read_text())
    with Image.open(root/'images'/name) as im:
        b = np.asarray(ann['bounding_boxes']).clip(0,[im.width, im.height]*2)
        pred = np.asarray(predictor.predict_points(im,b))*(b[2:]-b[:2])
    for key, points in [('manual', np.asarray(ann['labels'])), ('predicted', pred)]:
        centered = points - points.mean(axis=0)
        features[key].append((centered/np.sqrt((centered**2).mean())).ravel())
labels = np.asarray([r['label']=='pain' for r in test])
output = [dict(filename=r['filename'], community_label=r['label']) for r in test]
for name in ['model_v2.npz',json.loads((here/'loop_status.json').read_text())['model']]:
    with np.load(here/name) as model:
        for key, x in features.items():
            z = (np.array(x)-model['mean'])/model['scale']
            distance = ((z[:,None]-model['support'])**2).mean(axis=2)
            predictions = np.exp(-distance/model['width'])@model['coef']+model['intercept'] >= 0
            print(name,key,'TP FN TN FP',*[int(np.sum((labels==a)&(predictions==b))) for a,b in [(1,1),(1,0),(0,0),(0,1)]])
            for row, value in zip(output,predictions):
                row[name+'_'+key]='pain' if value else 'no_pain'
with (here/'quality_holdout.csv').open('w') as f:
    w=csv.DictWriter(f,fieldnames=list(output[0]))
    w.writeheader()
    w.writerows(output)
