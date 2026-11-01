"""Reproducible MVP evaluation: count misses in the end-to-end denominator."""
import argparse
import hashlib
import json
import time
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw
import torch
from .detection import CatFaceDetector
from .inference import LandmarkPredictor


def box_iou(a,b):
 a,b=np.array(a,dtype=float),np.array(b,dtype=float)
 intersection=np.prod(np.maximum(0,np.minimum(a[2:],b[2:])-np.maximum(a[:2],b[:2])))
 union=np.prod(a[2:]-a[:2])+np.prod(b[2:]-b[:2])-intersection
 return float(intersection/union) if union>0 else 0.


def summarize(rows):
 n=len(rows)
 if not n: raise ValueError('No evaluation samples')
 single=[r for r in rows if r['candidates']==1]
 errors=[r['auto_nme'] for r in single]
 return {'count':n,'no_detection':sum(r['candidates']==0 for r in rows),
  'multiple_candidates':sum(r['candidates']>1 for r in rows),
  'single_candidate_rate':len(single)/n,
  'target_recall_iou50':sum(r['best_iou']>=.5 for r in rows)/n,
  'automatic_correct_rate_iou50':sum(r['best_iou']>=.5 for r in single)/n,
  'automatic_correct_rate_iou75':sum(r['best_iou']>=.75 for r in single)/n,
  'automatic_usable_rate':sum(r['best_iou']>=.5 and r['auto_nme']<=.05 for r in single)/n,
  'single_candidate_wrong_box_count':sum(r['best_iou']<.5 for r in single),
  'single_candidate_mean_nme':float(np.mean(errors)) if errors else None,
  'single_candidate_p90_nme':float(np.quantile(errors,.9)) if errors else None,
  'latency_p50_ms':float(np.median([r['latency_ms'] for r in rows])),
  'latency_p95_ms':float(np.quantile([r['latency_ms'] for r in rows],.95))}


def run(manifest_path,checkpoint,out,backend="auto",detector_checkpoint=None):
 out=Path(out);out.mkdir(parents=True,exist_ok=True)
 m=json.loads(Path(manifest_path).read_text());torch.set_num_threads(4)
 detector=CatFaceDetector(backend=backend,checkpoint=detector_checkpoint);predictor=LandmarkPredictor(checkpoint)
 if getattr(detector.impl,'training_fingerprint',m['dataset_fingerprint'])!=m['dataset_fingerprint']:raise ValueError('Detector split fingerprint mismatch')
 if m['dataset_fingerprint']!=predictor.training_fingerprint:raise ValueError('Split fingerprint mismatch')
 rows=[r for r in m['records'] if r['split']=='test'];results=[]
 predictor.predict(Image.new('RGB',(160,160)),[0,0,160,160])
 for i,r in enumerate(rows):
  path=Path(m['data_root'])/r['image'];raw=path.read_bytes()
  if hashlib.sha256(raw).hexdigest()!=r['sha256']:raise ValueError('Image changed: '+r['id'])
  if hashlib.sha256((Path(m['data_root'])/r['label']).read_bytes()).hexdigest()!=r['label_sha256']:raise ValueError('Label changed: '+r['id'])
  im=Image.open(path).convert('RGB');start=time.perf_counter();boxes=detector.detect(im)
  item={'id':r['id'],'candidates':len(boxes),'boxes':boxes,'target_bbox':r['bbox'],'best_iou':max([box_iou(b,r['bbox']) for b in boxes],default=0)}
  diagonal=np.linalg.norm(np.array(r['bbox'][2:])-r['bbox'][:2]);target=np.array(r['landmarks'])
  if len(boxes)==1:
   points=np.array(predictor.predict(im,boxes[0])['landmarks'])
   item['auto_nme']=float(np.linalg.norm(points-target,axis=1).mean()/diagonal)
  item['latency_ms']=(time.perf_counter()-start)*1000
  points=np.array(predictor.predict(im,r['bbox'])['landmarks'])
  item['annotated_box_nme']=float(np.linalg.norm(points-target,axis=1).mean()/diagonal)
  results.append(item)
  if i%50==0:print(f'{i+1}/{len(rows)}',flush=True)
 report=summarize(results)
 report.update({'model_version':predictor.model_version,'checkpoint_sha256':predictor.checkpoint_sha256,
  'dataset_fingerprint':m['dataset_fingerprint'],'detector_offsets':detector.offsets,'detector_backend':detector.backend,'detector_version':detector.model_version,
  'detector_checkpoint_sha256':hashlib.sha256(detector.impl.path.read_bytes()).hexdigest() if hasattr(detector.impl,'path') else None,
  'annotated_box_mean_nme':float(np.mean([r['annotated_box_nme'] for r in results])),
  'metric_definitions':{'automatic_usable_rate':'single candidate AND IoU >= .5 AND NME <= .05, divided by ALL test images',
   'target_recall_iou50':'at least one candidate matches annotated target; includes user-selection cases',
   'latency':'warm local CPU, detection + automatic prediction when one candidate; excludes image decoding and network'},
  'limitations':['Development holdout previously inspected; not independent external validation.',
   'No reliable cat identity grouping or clinical pain ground truth.',
   'Dataset annotates a target face, not necessarily every face; extra candidates are not automatically false positives.',
   'No representative no-cat test set, therefore specificity/background false-positive rate are unknown.'],
  'proposed_mvp_gate':{'automatic_correct_rate_iou50':.9,'automatic_usable_rate':.85,'latency_p95_ms':2000},
  'samples':results})
 report['proposed_gate_pass']=report['automatic_correct_rate_iou50']>=.9 and report['automatic_usable_rate']>=.85 and report['latency_p95_ms']<=2000
 (out/'metrics.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
 # Fixed first examples from each failure category, not only attractive successes.
 categories={'miss':[x for x in results if x['candidates']==0], 'ambiguous':[x for x in results if x['candidates']>1],
  'wrong_box':[x for x in results if x['candidates']==1 and x['best_iou']<.5],
  'landmark_error':[x for x in results if x['candidates']==1 and x['best_iou']>=.5 and x['auto_nme']>.05]}
 lookup={r['id']:r for r in rows};sheet=Image.new('RGB',(1200,4*280),'#eeeeee');draw=ImageDraw.Draw(sheet)
 for y,(category,items) in enumerate(categories.items()):
  for x,item in enumerate(items[:4]):
   r=lookup[item['id']];im=Image.open(Path(m['data_root'])/r['image']).convert('RGB');d=ImageDraw.Draw(im)
   d.rectangle(r['bbox'],outline='#00ff00',width=max(2,im.width//150))
   for box in item['boxes']:d.rectangle(box,outline='#ff3355',width=max(2,im.width//150))
   im.thumbnail((290,230));sheet.paste(im,(x*300,y*280+40));draw.text((x*300+5,y*280+5),category+' '+item['id'],fill='black')
 sheet.save(out/'failure-gallery.jpg')
 print(json.dumps({k:v for k,v in report.items() if k!='samples'},ensure_ascii=False,indent=2))
 return report

if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--manifest',default='artifacts/catflw/manifest.json');p.add_argument('--checkpoint',default='artifacts/catflw/multiscale/best.pt');p.add_argument('--out',default='artifacts/mvp-acceptance-20261026');p.add_argument('--backend',choices=['auto','haar','ssd'],default='auto');p.add_argument('--detector-checkpoint');a=p.parse_args();run(a.manifest,a.checkpoint,a.out,a.backend,a.detector_checkpoint)
