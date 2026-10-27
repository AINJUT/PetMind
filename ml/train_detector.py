"""Train on train only, select checkpoint/score threshold on val only; never read test pixels."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import random
import time
import numpy as np
from PIL import Image,ImageEnhance,ImageOps
import torch
from torch.utils.data import Dataset,DataLoader
from torchvision.transforms.functional import to_tensor
from .ssd_detector import ARCHITECTURE,build_model,normalized_target,filter_detections
from .acceptance import box_iou

class Faces(Dataset):
    def __init__(self,manifest,split):
        self.root=Path(manifest['data_root']);self.rows=[r for r in manifest['records'] if r['split']==split];self.split=split
    def __len__(self):return len(self.rows)
    def __getitem__(self,index):
        row=self.rows[index];raw=(self.root/row['image']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=row['sha256']:raise ValueError('Image changed after audit')
        label_path=self.root/row['label']
        if hashlib.sha256(label_path.read_bytes()).hexdigest()!=row['label_sha256']:raise ValueError('Label changed after audit')
        image=Image.open(self.root/row['image']).convert('RGB');flip=self.split=='train' and random.random()<.5
        box=np.array(normalized_target(row,flip),dtype=np.float32)*320
        image=image.resize((320,320),Image.Resampling.BILINEAR)
        if flip:image=ImageOps.mirror(image)
        if self.split=='train':
            image=ImageEnhance.Brightness(image).enhance(random.uniform(.75,1.25))
            image=ImageEnhance.Contrast(image).enhance(random.uniform(.8,1.2))
        return to_tensor(image),{'boxes':torch.tensor(box[None]),'labels':torch.ones(1,dtype=torch.long)}

def collate(batch):return tuple(zip(*batch))

@torch.inference_mode()
def validate(model,loader,device):
    model.eval();results=[]
    for images,targets in loader:
        preds=model([im.to(device) for im in images])
        for pred,target in zip(preds,targets):
            results.append(({k:v.cpu().numpy() for k,v in pred.items()},target['boxes'][0].numpy()))
    trials=[]
    for threshold in (.1,.2,.3,.4,.5,.6,.7,.8,.9):
        correct=recall=single=0;ious=[]
        for pred,truth in results:
            boxes=filter_detections(pred['boxes'],pred['scores'],pred['labels'],(320,320),threshold)
            iou=max([box_iou(b,truth) for b in boxes],default=0)
            recall+=iou>=.5;single+=len(boxes)==1
            correct+=len(boxes)==1 and iou>=.5;ious.append(iou)
        trials.append({'threshold':threshold,'automatic_correct_rate_iou50':correct/len(results),
         'target_recall_iou50':recall/len(results),'single_rate':single/len(results),'mean_best_iou':float(np.mean(ious))})
    return max(trials,key=lambda r:(r['automatic_correct_rate_iou50'],r['mean_best_iou'])),trials

def train(args):
    if args.epochs<1 or args.budget_epochs<1 or args.batch_size<2:raise ValueError('epochs/budget must be positive, batch size >=2')
    torch.set_num_threads(4);torch.manual_seed(42);np.random.seed(42);random.seed(42)
    m=json.loads(Path(args.manifest).read_text());out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
    train_set=Faces(m,'train');val_set=Faces(m,'val')
    train_loader=DataLoader(train_set,batch_size=args.batch_size,shuffle=True,num_workers=0,collate_fn=collate)
    val_loader=DataLoader(val_set,batch_size=args.batch_size,shuffle=False,num_workers=0,collate_fn=collate)
    device=args.device;model=build_model(args.pretrained).to(device)
    optimizer=torch.optim.AdamW([{'params':model.backbone.parameters(),'lr':.0001},{'params':model.head.parameters(),'lr':.0005}],weight_decay=.0001)
    scheduler=torch.optim.lr_scheduler.CosineAnnealingLR(optimizer,T_max=args.epochs,eta_min=.00001)
    history=[];best=(-1,-1);best_epoch=0;start=time.monotonic()
    version='catface-ssd-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    for epoch in range(1,min(args.epochs,args.budget_epochs)+1):
        model.train();loss_sum=0
        for step,(images,targets) in enumerate(train_loader):
            images=[im.to(device) for im in images];targets=[{k:v.to(device) for k,v in t.items()} for t in targets]
            optimizer.zero_grad(set_to_none=True);losses=model(images,targets);loss=sum(losses.values())
            if not torch.isfinite(loss):raise ValueError('Nonfinite loss')
            loss.backward();torch.nn.utils.clip_grad_norm_(model.parameters(),10);optimizer.step();loss_sum+=float(loss.detach().cpu())
        scheduler.step();val,trials=validate(model,val_loader,device);key=(val['automatic_correct_rate_iou50'],val['mean_best_iou'])
        entry={'epoch':epoch,'loss':loss_sum/len(train_loader),'val':val,'elapsed_seconds':time.monotonic()-start};history.append(entry)
        print(json.dumps(entry),flush=True)
        if key>best:
            best=key;best_epoch=epoch
            torch.save({'architecture':ARCHITECTURE,'model_state':{k:v.detach().cpu() for k,v in model.state_dict().items()},
             'threshold':val['threshold'],'model_version':version,'dataset_fingerprint':m['dataset_fingerprint'],
             'best_epoch':epoch,'validation':val,'validation_trials':trials,'fit_split':'train','selection_split':'val',
             'training_count':len(train_set),'validation_count':len(val_set),'pretrained_sha256':hashlib.sha256(Path(args.pretrained).read_bytes()).hexdigest()},out/'best.pt')
        (out/'history.json').write_text(json.dumps(history,indent=2))
        if epoch-best_epoch>=10:break
    (out/'training-summary.json').write_text(json.dumps({'version':version,'best_epoch':best_epoch,'epochs':len(history),
      'device':device,'elapsed_seconds':time.monotonic()-start,'test_used':False,'config':vars(args)},indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--manifest',default='artifacts/catflw/manifest.json');p.add_argument('--out',default='artifacts/catflw/ssd-detector');p.add_argument('--pretrained',default='.torch-cache/hub/checkpoints/ssdlite320_mobilenet_v3_large_coco-a79551df.pth');p.add_argument('--device',default='mps');p.add_argument('--epochs',type=int,default=40);p.add_argument('--budget-epochs',type=int,default=12);p.add_argument('--batch-size',type=int,default=16);train(p.parse_args())
