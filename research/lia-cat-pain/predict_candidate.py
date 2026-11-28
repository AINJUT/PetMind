"""Classify an image and known face box with a local landmark checkpoint and research candidate."""
import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image
from petmind.ai.catflw_inference import CatFLWLandmarks

here = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('image', type=Path)
parser.add_argument('checkpoint', type=Path)
parser.add_argument('--box', type=float, nargs=4, required=True, metavar=('LEFT','TOP','RIGHT','BOTTOM'))
args = parser.parse_args()
box = np.asarray(args.box)
with Image.open(args.image) as image:
    relative = np.asarray(CatFLWLandmarks(args.checkpoint).predict_points(image, box))
points = relative * (box[2:] - box[:2])
points -= points.mean(axis=0)
features = (points / np.sqrt((points ** 2).mean())).ravel()
name = json.loads((here / 'loop_status.json').read_text())['model']
with np.load(here / name) as model:
    z = (features - model['mean']) / model['scale']
    k = np.exp(-((model['support'] - z) ** 2).mean(axis=1) / model['width'])
    margin = float(k @ model['coef'] + model['intercept'])
print(json.dumps(dict(research_only=True, model=name, label='pain' if margin >= 0 else 'no_pain', margin=margin)))
