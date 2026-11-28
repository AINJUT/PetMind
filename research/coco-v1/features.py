"""Shared COCO feature extraction and frozen group split."""
import hashlib
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image
import torch
from torchvision.models import mobilenet_v3_small, MobileNet_V3_Small_Weights


def grouped_records(root):
    representatives = {}
    parent = {}


    def group_id(key):
        parent.setdefault(key, key)
        while parent[key] != key:
            key = parent[key]
        return key


    records = []
    counts = defaultdict(int)
    for file in sorted(root.glob('*/_annotations.coco.json')):
        data = json.loads(file.read_text())
        categories = {r['id']: r['name'] for r in data['categories']}
        images = {r['id']: r for r in data['images']}
        for row in images.values():
            path = file.parent / row['file_name']
            family = Path(row['extra']['name']).stem.rsplit('_', 1)[0]
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            parent[group_id(family)] = group_id(representatives.setdefault(digest, family))
        for ann in data['annotations']:
            row = images[ann['image_id']]
            path = file.parent / row['file_name']
            group = Path(row['extra']['name']).stem.rsplit('_', 1)[0]
            x,y,w,h = ann['bbox']
            box = (max(0,int(x)), max(0,int(y)), min(row['width'],int(np.ceil(x+w))), min(row['height'],int(np.ceil(y+h))))
            if box[2] <= box[0] or box[3] <= box[1]:
                counts['invalid'] += 1
                continue
            label = categories[ann['category_id']]
            if label not in ('pain','no_pain'):
                raise ValueError(label)
            records.append((path,group,box,label))
    y = np.array([r[3]=='pain' for r in records])
    groups = np.array([group_id(r[1]) for r in records])
    order = np.random.default_rng(42).permutation(np.unique(groups))
    test = np.isin(groups,order[:round(.2*len(order))])
    return records, counts, y, groups, test


def prepare(root, backbone, *, frozen_blocks=None):
    torch.set_num_threads(4)
    net = mobilenet_v3_small()
    net.load_state_dict(torch.load(backbone, weights_only=True, map_location='cpu'))
    net.classifier = torch.nn.Identity()
    net.eval()
    transform = MobileNet_V3_Small_Weights.DEFAULT.transforms()
    records, counts, y, groups, test = grouped_records(root)
    extractor = net if frozen_blocks is None else net.features[:frozen_blocks]
    features = []
    with torch.inference_mode():
        for start in range(0,len(records),32):
            batch = []
            for path,_,box,_ in records[start:start+32]:
                with Image.open(path) as im:
                    batch.append(transform(im.convert('RGB').crop(box)))
            features.append(extractor(torch.stack(batch)).numpy())
    x = np.concatenate(features)
    return net, transform, records, counts, x, y, groups, test
