"""Fit a cat-category verification gate on validation positives and development controls."""
import argparse,hashlib,json, numpy as np,torch
from pathlib import Path
from PIL import Image
from torchvision.models import mobilenet_v3_small,MobileNet_V3_Small_Weights
from ml.ssd_detector import SSDCatFaceDetector
from ml.acceptance import box_iou


def main():
    p=argparse.ArgumentParser();p.add_argument('--checkpoint',default='artifacts/catflw/ssd-detector/selected.pt');p.add_argument('--manifest',default='artifacts/catflw/manifest.json');p.add_argument('--out',default='artifacts/catflw/ssd-detector');args=p.parse_args();Path(args.out).mkdir(parents=True,exist_ok=True)
    torch.set_num_threads(4)
    verifier=mobilenet_v3_small(weights=MobileNet_V3_Small_Weights.DEFAULT).eval()
    preprocess=MobileNet_V3_Small_Weights.DEFAULT.transforms()
    @torch.inference_mode()
    def score(im,box):
     crop=im.crop(box)
     return float(verifier(preprocess(crop)[None]).softmax(-1)[0,281:286].sum())
    d=SSDCatFaceDetector(args.checkpoint);m=json.loads(Path(args.manifest).read_text());records=[]
    if d.training_fingerprint!=m['dataset_fingerprint']:raise ValueError('Validation split mismatch')
    for r in [r for r in m['records'] if r['split']=='val']:
     path=Path(m['data_root'])/r['image']
     if hashlib.sha256(path.read_bytes()).hexdigest()!=r['sha256']:raise ValueError('Validation image changed')
     im=Image.open(path).convert('RGB');boxes=d.detect(im)
     records.append({'id':r['id'],'candidates':[{'box':b,'cat_score':score(im,b),'iou':box_iou(b,r['bbox'])} for b in boxes]})
    rng=np.random.default_rng(42);neg={**{c:Image.new('RGB',(640,480),c) for c in ('white','black','gray')},'seeded_noise':Image.fromarray(rng.integers(0,256,(480,640,3),dtype=np.uint8))}
    negative={k:[score(im,b) for b in d.detect(im)] for k,im in neg.items()};trials=[]
    for threshold in (.001,.003,.01,.03,.05,.1,.2,.3):
     counts=correct=0
     for r in records:
      candidates=[c for c in r['candidates'] if c['cat_score']>=threshold];correct+=len(candidates)==1 and candidates[0]['iou']>=.5;counts+=len(candidates)==0
     trials.append({'gate_threshold':threshold,'val_automatic_correct_rate':correct/len(records),'val_no_detection':counts,'rejects_controls':all(all(s<threshold for s in values) for values in negative.values())})
    report={'negative_controls':negative,'validation_trials':trials,'validation_records':records}
    (Path(args.out)/'gate-validation.json').write_text(json.dumps(report,indent=2));print(json.dumps({k:v for k,v in report.items() if k!='validation_records'},indent=2))

    selected=max([t for t in trials if t['rejects_controls']],key=lambda t:(t['val_automatic_correct_rate'],t['gate_threshold']))
    c=torch.load(args.checkpoint,map_location='cpu',weights_only=True)
    c['verifier_state']=verifier.state_dict();c['verifier_threshold']=selected['gate_threshold'];c['verifier_selection']=selected
    c['model_version']+='-verified';c['verifier_selection_data']='validation images and synthetic development controls only'
    torch.save(c,Path(args.out)/'selected-gated.pt')

if __name__=='__main__':main()
