"""CatFLW-trained SSDLite detector. No whole-image fallback or forced detection."""
from pathlib import Path
import numpy as np
import torch
from torch import nn
from torchvision.models.detection import ssdlite320_mobilenet_v3_large
from torchvision.transforms.functional import to_tensor
from torchvision.models import mobilenet_v3_small, MobileNet_V3_Small_Weights

ARCHITECTURE='ssdlite320_mobilenet_v3_large_catface_v1'

def normalized_target(row,flip=False):
    l,t,r,b=row['bbox'];w,h=row['width'],row['height']
    return [1-r/w,t/h,1-l/w,b/h] if flip else [l/w,t/h,r/w,b/h]

def filter_detections(boxes,scores,labels,size,threshold):
    result=[];w,h=size
    for box,score,label in zip(boxes,scores,labels):
        if int(label)!=1 or not np.isfinite(score) or score<threshold:continue
        b=np.clip(np.asarray(box,dtype=float),0,[w,h,w,h])
        if not np.isfinite(b).all() or b[2]-b[0]<8 or b[3]-b[1]<8:continue
        result.append(np.round(b).astype(int).tolist())
    return result

def build_model(pretrained_path=None):
    model=ssdlite320_mobilenet_v3_large(weights=None,weights_backbone=None,num_classes=91 if pretrained_path else 2,
        score_thresh=.03,nms_thresh=.45,detections_per_img=20,topk_candidates=100)
    if pretrained_path:
        model.load_state_dict(torch.load(pretrained_path,map_location='cpu',weights_only=True))
        # Keep COCO background/cat logits per anchor; regressions then learn face boxes.
        cat_id=17
        for block in model.head.classification_head.module_list:
            old=block[-1];anchors=old.out_channels//91
            replacement=nn.Conv2d(old.in_channels,anchors*2,kernel_size=old.kernel_size,stride=old.stride,padding=old.padding)
            ids=[a*91+c for a in range(anchors) for c in (0,cat_id)]
            with torch.no_grad():
                replacement.weight.copy_(old.weight[ids]);replacement.bias.copy_(old.bias[ids])
            block[-1]=replacement
        model.head.classification_head.num_columns=2
    return model

class SSDCatFaceDetector:
    def __init__(self,path,device='cpu'):
        self.path=Path(path);checkpoint=torch.load(path,map_location='cpu',weights_only=True)
        if checkpoint.get('architecture')!=ARCHITECTURE:raise ValueError('Unsupported face detector checkpoint')
        threshold=checkpoint.get('threshold')
        if not isinstance(threshold,(float,int)) or not np.isfinite(threshold) or not 0<threshold<1:raise ValueError('Invalid detector threshold')
        self.model=build_model();self.model.load_state_dict(checkpoint['model_state']);self.model.to(device).eval()
        self.device=device;self.threshold=float(checkpoint['threshold']);self.offsets=None
        self.model_version=checkpoint['model_version'];self.training_fingerprint=checkpoint['dataset_fingerprint']
        self.verifier=None
        if 'verifier_state' in checkpoint:
            gate=checkpoint.get('verifier_threshold')
            if not isinstance(gate,(float,int)) or not np.isfinite(gate) or not 0<gate<1:raise ValueError('Invalid verifier threshold')
            self.verifier=mobilenet_v3_small(weights=None).to(device).eval()
            self.verifier.load_state_dict(checkpoint['verifier_state'])
            self.verifier_threshold=float(gate)
            self.verifier_preprocess=MobileNet_V3_Small_Weights.DEFAULT.transforms()
    @torch.inference_mode()
    def detect(self,image):
        image=image.convert('RGB');out=self.model([to_tensor(image).to(self.device)])[0]
        boxes=filter_detections(out['boxes'].cpu().numpy(),out['scores'].cpu().numpy(),out['labels'].cpu().numpy(),image.size,self.threshold)
        if boxes and self.verifier is not None:
            inputs=torch.stack([self.verifier_preprocess(image.crop(b)) for b in boxes]).to(self.device)
            cat_scores=self.verifier(inputs).softmax(-1)[:,281:286].sum(-1).cpu().numpy()
            boxes=[b for b,s in zip(boxes,cat_scores) if np.isfinite(s) and s>=self.verifier_threshold]
        return boxes
