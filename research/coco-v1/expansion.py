"""Load labelled expansion crops while excluding overlap with the development corpus."""
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps


def fingerprint(path, *, mirrored=False):
    with Image.open(path) as image:
        gray = ImageOps.grayscale(ImageOps.exif_transpose(image))
        if mirrored:
            gray = ImageOps.mirror(gray)
        pixels = np.asarray(gray.resize((17, 16), Image.Resampling.LANCZOS))
    return (pixels[:, 1:] > pixels[:, :-1]).ravel()


def load_expansion(root, development_paths):
    paths = sorted(set(development_paths))
    hashes = {hashlib.sha256(path.read_bytes()).digest() for path in paths}
    fingerprints = [fingerprint(path) for path in paths]
    if not fingerprints:
        raise ValueError('Development corpus is required for overlap checking')
    reference = np.stack(fingerprints)
    crops = []
    groups = {}
    version = hashlib.sha256()
    audited = dict(images=0, duplicate_images=0, unsupported_boxes=0, added=0)
    root = root.resolve()
    for manifest in sorted(root.glob('*/_annotations.coco.json')):
        raw = manifest.read_bytes()
        version.update(raw)
        data = json.loads(raw)
        categories = {row['id']: row['name'] for row in data['categories']}
        usable = {}
        for image in data['images']:
            path = (manifest.parent / image['file_name']).resolve()
            if not path.is_relative_to(root):
                raise ValueError('Image path outside dataset root')
            audited['images'] += 1
            digest = hashlib.sha256(path.read_bytes()).digest()
            signature = fingerprint(path)
            if (digest in hashes or np.any(np.count_nonzero(reference != signature, axis=1) <= 12)
                    or any(np.count_nonzero(prior != signature) <= 12 for prior in fingerprints[len(paths):])):
                audited['duplicate_images'] += 1
                continue
            hashes.add(digest)
            version.update(digest)
            original = image.get("extra", {}).get("name", image["file_name"].split(".rf.", 1)[0])
            group = image.get("cat_id") or Path(original).stem.rsplit("_", 1)[0]
            groups[path] = f"expansion:{group}"
            fingerprints.append(signature)
            with Image.open(path) as photo:
                usable[image['id']] = (path, *photo.size)
        for annotation in data['annotations']:
            if annotation['image_id'] not in usable:
                continue
            name = categories[annotation['category_id']]
            if name not in ('pain', 'no_pain', 'healthy'):
                audited['unsupported_boxes'] += 1
                continue
            path, width, height = usable[annotation['image_id']]
            x, y, w, h = annotation['bbox']
            box = (max(0, int(np.floor(x))), max(0, int(np.floor(y))),
                   min(width, int(np.ceil(x+w))), min(height, int(np.ceil(y+h))))
            if box[2] <= box[0] or box[3] <= box[1]:
                raise ValueError(f'Invalid bounding box for {path.name}')
            crops.append((path, box, 'no_pain' if name == 'healthy' else name))
    audited['added'] = len(crops)
    audited["fingerprint"] = version.hexdigest()
    return crops, audited, groups
