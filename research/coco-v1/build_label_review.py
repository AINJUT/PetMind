"""Rank shared label disagreements from two training-only OOF streams."""
import csv
from pathlib import Path

import numpy as np

here = Path(__file__).resolve().parent
columns = ('image','box','community_label')

def load(name):
    with (here/name).open() as stream:
        rows = list(csv.DictReader(stream))
    result = {tuple(row[col] for col in columns): float(row['margin']) for row in rows}
    if len(result) != len(rows) or not np.isfinite(list(result.values())).all():
        raise ValueError(f'Invalid OOF scores: {name}')
    return result

a = load('loop80_cv_oof.csv')
b = load('loop80_cv_efficientnet_oof.csv')
if a.keys() != b.keys():
    raise ValueError('OOF manifests must contain the same training crops')
scale_a = np.std(list(a.values()))
scale_b = np.std(list(b.values()))
review = []
for key, margin_a in a.items():
    vote = key[-1] == 'pain'
    margin_b = b[key]
    if (margin_a >= 0) != vote and (margin_b >= 0) != vote:
        priority = min(abs(margin_a)/scale_a, abs(margin_b)/scale_b)
        review.append((priority,key,margin_a,margin_b))
review.sort(reverse=True)
with (here/'label_review_queue.csv').open('w',newline='') as stream:
    writer = csv.writer(stream)
    writer.writerow([*columns,'priority','mobilenet_margin','efficientnet_margin','reviewed_label','review_notes'])
    for priority,key,margin_a,margin_b in review:
        writer.writerow([*key,priority,margin_a,margin_b,'',''])
print(f'{len(review)} common disagreements across {len(a)} training-side crops')
