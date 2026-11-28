"""Build a self-contained, blinded local review page from the training queue."""
import argparse
import ast
import base64
import csv
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image
from features import grouped_records

HERE = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('dataset', type=Path)
args = parser.parse_args()
with (HERE/'label_review_queue.csv').open() as stream:
    queue = list(csv.DictReader(stream))
with (HERE/'holdout.csv').open() as stream:
    held = {row['image'] for row in csv.DictReader(stream)}
records, _, _, groups, test = grouped_records(args.dataset)
order = np.random.default_rng(19).permutation(np.unique(groups[~test]))
validation = np.isin(groups, order[:round(.2*len(order))])
training = {record[0].relative_to(args.dataset).as_posix()
            for record, selected in zip(records, ~(test | validation)) if selected}
rows = []
for row in queue:
    name = row['image']
    if name in held:
        raise ValueError(f'Holdout image in review queue: {name}')
    if name not in training:
        continue
    box = ast.literal_eval(row['box'])
    with Image.open(args.dataset/name) as image:
        preview = image.convert('RGB')
        preview.thumbnail((760, 620))
        crop = image.convert('RGB').crop(box)
        crop.thumbnail((420, 380))
    assets = []
    for item in (preview, crop):
        buf = io.BytesIO()
        item.save(buf, 'JPEG', quality=85)
        assets.append('data:image/jpeg;base64,'+base64.b64encode(buf.getvalue()).decode())
    rows.append(dict(image=name, box=list(box), photo=assets[0], crop=assets[1]))
page = (HERE/'review_page.html').read_text()
data = json.dumps(rows).replace('<', r'\u003c')
destination = HERE/'label_review.html'
destination.write_text(page.replace('__REVIEW_ROWS__',data))
print(f'Wrote {len(rows)} blinded review items to {destination}')
