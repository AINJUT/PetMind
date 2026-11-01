"""Align the frontal detector box convention to CatFLW, using training rows only."""
import json
from pathlib import Path
import numpy as np
from PIL import Image
from .detection import CatFaceDetector

def calibrate(manifest_path, output):
    manifest=json.loads(Path(manifest_path).read_text()); detector=CatFaceDetector(calibrated=False); residuals=[]
    for index,row in enumerate(r for r in manifest['records'] if r['split']=='train'):
        im=Image.open(Path(manifest['data_root'])/row['image']).convert('RGB'); boxes=detector.detect(im)
        if len(boxes)==1:
            a=np.array(boxes[0],dtype=float); b=np.array(row['bbox'],dtype=float); size=a[2:]-a[:2]
            # Exclude obvious background detections based on training labels only.
            center=(a[:2]+a[2:])/2
            if np.all(center>b[:2]) and np.all(center<b[2:]):
                residuals.append((b-a)/np.tile(size,2))
        if index%200==0: print(index,flush=True)
    data={'offsets':np.median(residuals,axis=0).tolist(),'training_count':len(residuals),'dataset_fingerprint':manifest['dataset_fingerprint'],'fit_split':'train'}
    Path(output).write_text(json.dumps(data,indent=2)); print(data)

if __name__=='__main__':
    import sys
    calibrate(sys.argv[1],sys.argv[2])
