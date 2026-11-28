"""Fit a face-crop head to detector crops with unambiguous >=0.5 IoU labels."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image
import torch
from torch import nn
from torchvision.models import mobilenet_v3_small, MobileNet_V3_Small_Weights

from features import grouped_records


def iou(a, b):
    w = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    h = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    area = lambda box: (box[2] - box[0]) * (box[3] - box[1])
    return w*h / (area(a) + area(b) - w*h)


def select_crops(records, mask, detections, root):
    images = defaultdict(list)
    for index in np.flatnonzero(mask):
        path, _, box, label = records[index]
        images[path].append((box, label))
    crops = []
    for path, targets in images.items():
        boxes = detections[str(path.relative_to(root))]
        options = []
        for box in boxes:
            matches = [j for j,(target,_) in enumerate(targets) if iou(box,target) >= .5]
            if len(matches) == 1:
                j = matches[0]
                options.append((iou(box, targets[j][0]), j, box))
        used = set()
        for _, j, box in sorted(options, reverse=True):
            if j not in used:
                crops.append((path,box,targets[j][1]))
                used.add(j)
    return crops


def encode(crops, net, transform):
    chunks = []
    with torch.inference_mode():
        for start in range(0,len(crops),32):
            images = []
            for path,box,_ in crops[start:start+32]:
                with Image.open(path) as image:
                    images.append(transform(image.convert('RGB').crop(box)))
            chunks.append(net(torch.stack(images)).numpy())
    return np.concatenate(chunks), np.array([r[2]=='pain' for r in crops])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', type=Path)
    parser.add_argument('--ssd', action='store_true')
    parser.add_argument('--robust', action='store_true')
    args = parser.parse_args()
    root = args.dataset
    mode = 'ssd' if args.ssd else 'auto'
    out = Path(__file__).resolve().parent
    boxes_file = out/f'{mode}_boxes.json'
    detections = json.loads(boxes_file.read_text())
    records, _, _, groups, test = grouped_records(root)
    order = np.random.default_rng(19).permutation(np.unique(groups[~test]))
    valid = np.isin(groups,order[:round(.2*len(order))])
    train = ~(valid | test)
    train_crops = select_crops(records,train,detections,root)
    val_crops = select_crops(records,valid,detections,root)
    torch.set_num_threads(4)
    net = mobilenet_v3_small()
    net.classifier = nn.Linear(576,1)
    net.load_state_dict(torch.jit.load(str(out/'face_crop_round5.pt')).state_dict())
    net.classifier = nn.Identity()
    net.eval()
    transform = MobileNet_V3_Small_Weights.DEFAULT.transforms()
    x,y = encode(train_crops,net,transform)
    v,t = encode(val_crops,net,transform)
    if len(np.unique(y)) != 2 or len(np.unique(t)) != 2:
        raise ValueError('Both classes are required on each side')
    mean = x.mean(0)
    scale = x.std(0).clip(.01)
    design = np.column_stack([(x-mean)/scale, np.ones(len(x))])
    weights = np.where(y,.5/y.mean(),.5/(~y).mean())
    target = np.where(y, 1., -1.)
    candidates = []
    for strength in (100, 500, 2000):
        penalty = strength*np.eye(design.shape[1])
        penalty[-1,-1] = 0
        for cutoff in ((.4, .8, 1.2) if args.robust else (None,)):
            fit_weights = weights.copy()
            for _ in range(6 if cutoff is not None else 1):
                gram = design.T @ (fit_weights[:, None] * design)
                rhs = design.T @ (fit_weights * target)
                coef = np.linalg.solve(gram+penalty, rhs)
                if cutoff is not None:
                    residual = np.abs(target-design@coef).clip(.001)
                    fit_weights = weights * np.minimum(1, cutoff/residual)
            w = coef[:-1]/scale
            b = coef[-1]-mean@w
            scores = v@w+b
            for threshold in np.unique(scores):
                pred = scores>=threshold
                tp = (pred&t).sum()
                recall = tp/t.sum()
                if recall>=.65:
                    candidates.append((tp/pred.sum(),recall,strength,float(threshold),w,b,cutoff))
    precision,recall,strength,threshold,w,b,cutoff = max(candidates,key=lambda c:c[:2])
    net.classifier = nn.Linear(len(mean),1)
    with torch.no_grad():
        net.classifier.weight.copy_(torch.from_numpy(w[None]))
        net.classifier.bias.fill_(b-threshold)
    suffix = '_robust' if args.robust else ''
    artifact = out/f'face_crop_{mode}{suffix}.pt'
    temp = artifact.with_suffix('.tmp')
    torch.jit.trace(net.eval(),torch.zeros(1,3,224,224)).save(str(temp))
    path,box,_ = val_crops[0]
    with Image.open(path) as im, torch.inference_mode():
        margin = torch.jit.load(str(temp)).eval()(transform(im.convert('RGB').crop(box))[None]).item()
    np.testing.assert_allclose(margin,v[0]@w+b-threshold,atol=1e-4)
    temp.replace(artifact)
    report = dict(train_boxes=int(train.sum()),matched_train=len(y),matched_train_pain=int(y.sum()),
                  val_boxes=int(valid.sum()),matched_val=len(t),matched_val_pain=int(t.sum()),
                  val_matched_precision=precision,val_matched_recall=recall,strength=strength,threshold=threshold,robust_cutoff=cutoff,
                  detector_boxes_sha256=hashlib.sha256(boxes_file.read_bytes()).hexdigest())
    (out/f'results_{mode}{suffix}_train.json').write_text(json.dumps(report,indent=2))
    print(report)


if __name__ == '__main__':
    main()
