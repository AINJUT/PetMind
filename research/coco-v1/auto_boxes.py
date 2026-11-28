"""Local OpenCV frontal cat-face detection; annotations are never passed to the detector."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import threading

import cv2
import numpy as np
from PIL import Image

OUTPUT = Path(__file__).resolve().parent
CASCADE = 'haarcascade_frontalcatface_extended.xml'
_LOCAL = threading.local()


def cascade_path():
    bundled = getattr(getattr(cv2, 'data', None), 'haarcascades', '')
    for base in (bundled, '/usr/local/opt/opencv/share/opencv4/haarcascades',
                 '/opt/homebrew/opt/opencv/share/opencv4/haarcascades'):
        path = Path(base) / CASCADE
        if base and path.is_file():
            return path
    raise FileNotFoundError(CASCADE)


def detect_boxes(image):
    """Return all detected cat face boxes (x1, y1, x2, y2) in original pixel coordinates."""
    if not hasattr(_LOCAL, 'cascade'):
        _LOCAL.cascade = cv2.CascadeClassifier(str(cascade_path()))
        if _LOCAL.cascade.empty():
            raise ValueError('Cannot load cat-face cascade')
    gray = np.asarray(image.convert('L'))
    height, width = gray.shape
    ratio = min(1., 480 / max(height, width))
    scaled = cv2.resize(gray, (max(1,round(width*ratio)), max(1,round(height*ratio))),
                        interpolation=cv2.INTER_AREA) if ratio < 1 else gray
    boxes = _LOCAL.cascade.detectMultiScale(cv2.equalizeHist(scaled), scaleFactor=1.1,
                                             minNeighbors=3, minSize=(24,24))
    sx = width / scaled.shape[1]
    sy = height / scaled.shape[0]
    return sorted([[max(0,int(x*sx)), max(0,int(y*sy)),
                    min(width,int(np.ceil((x+w)*sx))), min(height,int(np.ceil((y+h)*sy)))]
                   for x,y,w,h in boxes])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dataset', type=Path)
    args = parser.parse_args()
    cv2.setNumThreads(1)
    paths = [f.parent / r['file_name'] for f in sorted(args.dataset.glob('*/_annotations.coco.json'))
             for r in json.loads(f.read_text())['images']]
    if not paths or len(set(paths)) != len(paths):
        raise ValueError('Missing or duplicate image paths')

    def run(path):
        with Image.open(path) as image:
            return path.relative_to(args.dataset).as_posix(), detect_boxes(image)

    with ThreadPoolExecutor(max_workers=min(6,os.cpu_count() or 1)) as pool:
        boxes = dict(pool.map(run, paths))
    metadata = dict(detector='OpenCV frontal cat-face extended Haar cascade', version=cv2.__version__,
                    cascade=CASCADE, sha256=hashlib.sha256(cascade_path().read_bytes()).hexdigest(),
                    max_side=480, min_neighbors=3, scale_factor=1.1, min_size=[24,24],
                    images=len(boxes), detected_images=sum(bool(b) for b in boxes.values()),
                    detections=sum(map(len, boxes.values())))
    for name, value in [('auto_boxes.json',boxes),('auto_boxes_meta.json',metadata)]:
        tmp = OUTPUT / (name+'.tmp')
        tmp.write_text(json.dumps(value,indent=2))
        tmp.replace(OUTPUT / name)
    print(metadata, flush=True)


if __name__ == '__main__':
    main()
