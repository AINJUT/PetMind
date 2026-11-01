"""Run with python -m ml.evaluate_detector CHECKPOINT from the repository root."""
import json,sys
from pathlib import Path
import numpy as np
from PIL import Image
import torch
from .detection import CatFaceDetector
from .inference import LandmarkPredictor
m=json.loads(Path('artifacts/catflw/manifest.json').read_text()); d=CatFaceDetector(); torch.set_num_threads(4)
p=LandmarkPredictor(sys.argv[1]); rows=[r for r in m['records'] if r['split']=='test']; outputs=[]
for i,r in enumerate(rows):
 im=Image.open(Path(m['data_root'])/r['image']).convert('RGB'); boxes=d.detect(im); out={'id':r['id'],'candidates':len(boxes)}
 if len(boxes)==1:
  a=np.array(boxes[0]); b=np.array(r['bbox']); wh=np.maximum(0,np.minimum(a[2:],b[2:])-np.maximum(a[:2],b[:2])); inter=np.prod(wh); out['iou']=float(inter/(np.prod(a[2:]-a[:2])+np.prod(b[2:]-b[:2])-inter)); points=np.array(p.predict(im,boxes[0])['landmarks']);out['nme']=float(np.linalg.norm(points-np.array(r['landmarks']),axis=1).mean()/np.linalg.norm(b[2:]-b[:2]))
 outputs.append(out)
 if i%50==0: print(i,flush=True)
accepted=[x for x in outputs if 'iou' in x]; report={'count':len(rows),'single_detection':len(accepted),'no_detection':sum(x['candidates']==0 for x in outputs),'multiple':sum(x['candidates']>1 for x in outputs),'single_iou_above_half':sum(x['iou']>=.5 for x in accepted),'mean_iou':float(np.mean([x['iou'] for x in accepted])),'detected_subset_mean_nme':float(np.mean([x['nme'] for x in accepted])),'examples':outputs};Path('artifacts/catflw/detection-metrics.json').write_text(json.dumps(report,indent=2));print({k:v for k,v in report.items() if k!='examples'})
