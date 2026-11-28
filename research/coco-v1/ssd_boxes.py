"""Generate photo-space boxes with the main project's SSD checkpoint."""
import argparse
import csv
import json
from pathlib import Path

from PIL import Image
import torch
from ml.ssd_detector import SSDCatFaceDetector

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', type=Path)
    parser.add_argument('checkpoint', type=Path)
    parser.add_argument('--manifest', type=Path, help='CSV with an image column relative to the dataset')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if args.manifest and not args.output:
        parser.error('--manifest requires an explicit --output')
    if args.manifest:
        with args.manifest.open(newline='') as stream:
            names = sorted({row['image'] for row in csv.DictReader(stream)})
    else:
        names = [
            (manifest.parent / row['file_name']).relative_to(args.dataset).as_posix()
            for manifest in sorted(args.dataset.glob('*/_annotations.coco.json'))
            for row in json.loads(manifest.read_text())['images']
        ]
    if not names:
        raise ValueError('No images found in the evaluation input')
    if any(not name or Path(name).is_absolute() or '..' in Path(name).parts for name in names):
        raise ValueError('Image paths must be relative to the dataset')
    torch.set_num_threads(4)
    detector = SSDCatFaceDetector(args.checkpoint)
    boxes = {}
    for name in names:
        with Image.open(args.dataset / name) as image:
            boxes[name] = detector.detect(image)
    output = args.output or Path(__file__).with_name('ssd_boxes.json')
    output.write_text(json.dumps(boxes))
    print(len(boxes), sum(bool(value) for value in boxes.values()), detector.model_version)
