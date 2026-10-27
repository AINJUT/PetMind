"""Local OpenCV frontal-cat detector. Empty/ambiguous results require manual selection."""
import json
from pathlib import Path
import cv2
import numpy as np

def align_box(box, offsets, size):
    box=np.asarray(box,dtype=float)
    offsets=np.asarray(offsets,dtype=float)
    if offsets.shape != (4,) or not np.isfinite(offsets).all():
        raise ValueError('Invalid detector alignment')
    result=box+offsets*np.tile(box[2:]-box[:2],2)
    result=np.clip(np.round(result),0,np.tile(size,2)).astype(int)
    if np.any(result[2:]<=result[:2]):
        raise ValueError('Invalid aligned box')
    return result.tolist()

class CatFaceDetector:
    def __init__(self, calibrated=True):
        path=Path(__file__).resolve().parents[1]/"artifacts/catflw/detector-calibration.json"
        self.offsets=json.loads(path.read_text())["offsets"] if calibrated and path.exists() else None
        self.cascade = cv2.CascadeClassifier(cv2.data.haarcascades + 'haarcascade_frontalcatface_extended.xml')
        if self.cascade.empty():
            raise RuntimeError('Cat face detector unavailable')

    def detect(self, image):
        scale = min(1., 900 / max(image.size))
        small = image.convert('RGB').resize((max(1,round(image.width*scale)),max(1,round(image.height*scale))))
        gray = cv2.cvtColor(np.asarray(small), cv2.COLOR_RGB2GRAY)
        boxes = self.cascade.detectMultiScale(cv2.equalizeHist(gray), scaleFactor=1.05, minNeighbors=4, minSize=(40,40))
        result = [[max(0,int(x/scale)),max(0,int(y/scale)),min(image.width,int((x+w)/scale)),min(image.height,int((y+h)/scale))] for x,y,w,h in boxes]
        return [align_box(box,self.offsets,image.size) for box in result] if self.offsets is not None else result
