"""Spatial diagnosis-free cue classifier, with fold-local shape distillation.

Only predictions enter the forward path. The geometry teacher is fitted inside
each train fold and discarded after generating soft targets for that fold.
"""
import argparse
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

from .v4_model import shape_features
from .v4_train import Training, run_trials


def teacher_targets(points, y, mask):
    """Small logistic teacher operating on training annotation geometry only."""
    target=np.array(y,dtype=float)
    if not np.any(mask):
        return torch.from_numpy(target.astype("f"))
    p=np.asarray(points[mask],np.float64)
    # Include scale-invariant distances within and between eye, muzzle and ear regions.
    idx=np.array([0,1,3,4,5,6,7,8,9,10,11,16,19,21,22,24,26,27,29,31,32,35,38,39])
    left,right=np.triu_indices(len(idx),1)
    distances=np.linalg.norm(p[:,idx[left]]-p[:,idx[right]],axis=2)
    distances/=np.linalg.norm(p[:,1]-p[:,3],axis=1).clip(min=1e-5)[:,None]
    ratios=shape_features(p)[:,:33].astype(float)
    blocks=[]
    for b in [ratios[:,:6],ratios,distances]:
        lo,hi=np.quantile(b,[.02,.98],axis=0)
        b=b.clip(lo,hi)
        blocks.append(((b-b.mean(0))/b.std(0).clip(min=1e-5)).clip(-3,3)/np.sqrt(3*b.shape[1]))
    x=np.column_stack([np.full(len(p),2.),*blocks])
    w=np.zeros(x.shape[1])
    for _ in range(12):
        q=1/(1+np.exp(-np.clip(x@w,-30,30)))
        curvature=(q*(1-q)).clip(min=1e-6)
        h=x.T@(x*curvature[:,None])+np.eye(len(w))
        update=np.linalg.solve(h,x.T@(q-target[mask])+w)
        w-=update
        if np.linalg.norm(update)<1e-6:
            break
    target[mask]=1/(1+np.exp(-np.clip(x@w,-30,30)))
    return torch.from_numpy(target.astype("f"))


def grid_weights(p, side=16, sigma=.065):
    axis=(torch.arange(side,device=p.device,dtype=p.dtype)+.5)/side
    centers=p[:,[3,1,24,29,0]]
    dx=(axis[None,None,None,:]-centers[:,:,0,None,None])
    dy=(axis[None,None,:,None]-centers[:,:,1,None,None])
    g=torch.exp(-.5*(dx.square()+dy.square())/sigma**2)
    return torch.stack([g[:,:2].amax(1),g[:,2:4].amax(1),g[:,4]],1)


class CueNet(nn.Module):
    def __init__(self,cfg):
        super().__init__()
        self.use_points=cfg["points"]
        self.register_buffer("center",torch.zeros(33))
        self.register_buffer("scale",torch.ones(33))
        width=cfg["width"]
        blocks=[nn.BatchNorm2d(384),nn.Conv2d(384,width,1,bias=False),
                nn.BatchNorm2d(width),nn.GELU(),nn.Dropout2d(.12)]
        if cfg["local"]:
            blocks.extend([nn.Conv2d(width,width,3,padding=1,groups=8,bias=False),
                           nn.BatchNorm2d(width),nn.GELU()])
        self.shared=nn.Sequential(*blocks)
        self.masks=nn.Conv2d(width,3,1)
        self.embed=nn.Sequential(nn.LayerNorm(width*4),nn.Dropout(.20),
                                 nn.Linear(width*4,112),nn.LayerNorm(112),nn.GELU())
        self.geometry=nn.Linear(112,12)
        if self.use_points:
            self.shape=nn.Sequential(nn.Dropout(.18),nn.Linear(33,24),nn.LayerNorm(24),nn.GELU())
        self.out=nn.Sequential(nn.Dropout(.24),nn.Linear(136 if self.use_points else 112,1))

    def forward(self,maps,points,ratios):
        h=self.shared(maps)
        raw=self.masks(h)
        a=raw*1.55
        if self.use_points:
            a=a+grid_weights(points)*1.3
        parts=torch.bmm(a.flatten(2).softmax(-1),h.flatten(2).transpose(1,2))
        z=self.embed(torch.cat([h.mean((2,3)),parts.flatten(1)],1))
        aux=self.geometry(z)
        if self.use_points:
            geo=self.shape(((ratios-self.center)/self.scale).clamp(-3,3))
            z=torch.cat([z,geo],1)
        return self.out(z).flatten(),aux,raw


def configs(stage):
    # (name, use predicted points, local conv, soft teacher fraction, hard reweighting,
    #  seed, epochs, positive weight)
    recipes={
        "base":[("visual",False,False,0.,0.,180,12,2.2),
                ("visual_teacher",False,False,.72,0.,180,12,2.2),
                ("spatial",True,False,0.,0.,180,12,2.2),
                ("spatial_teacher",True,False,.72,0.,180,12,2.2)],
        "hard":[("spatial_hard",True,False,.72,1.6,180,12,2.2),
                ("local_teacher",True,True,.65,0.,193,15,2.6),
                ("local_hard",True,True,.65,1.6,193,15,2.6),
                ("local_control",False,True,.65,0.,193,15,2.6)],
        "seeds":[("spatial_2",True,False,.72,0.,877,12,2.2),
                 ("spatial_3",True,False,.72,0.,913,12,2.2),
                 ("local_2",True,True,.65,0.,877,15,2.6),
                 ("local_3",True,True,.65,0.,913,15,2.6)]
    }
    return [dict(kind="attention",name=n,points=p,local=l,soft=s,hard=h,seed=seed,epochs=ep,
                 pos=w,width=64 if l else 96) for n,p,l,s,h,seed,ep,w in recipes[stage]]


def fit_attention(data,features,cfg,fit,held,seed,device):
    torch.manual_seed(seed)
    rng=np.random.default_rng(seed)
    net=CueNet(cfg)
    ratios=features["ratios"][fit]
    net.center.copy_(ratios.mean(0))
    net.scale.copy_(ratios.std(0).clamp_min(.001))
    net.to(device,memory_format=torch.channels_last)
    x=torch.as_tensor(data.maps[fit]).to(device=device,dtype=torch.float32,memory_format=torch.channels_last)
    rp=features["points"][fit].to(device)
    ratios=ratios.to(device)
    mask=data.mask[fit]
    if int(mask.sum()) < 2:
        raise ValueError("Each fit needs at least two annotated faces for auxiliary scaling")
    aux=data.aux[fit]
    aux=((aux-aux[mask].mean(0))/aux[mask].std(0).clamp_min(.01)).clamp(-3,3).to(device)
    truth=data.y[fit]
    if cfg["soft"]>0:
        # Recover pixels using crop aspect ratio for roll-invariant teacher features.
        points=data.human[fit]*(data.crops[fit,None,2:]-data.crops[fit,None,:2])
        q=teacher_targets(points,truth,mask.numpy())
        t=(1-cfg["soft"])*torch.as_tensor(truth,dtype=torch.float32)+cfg["soft"]*q
    else:
        t=torch.as_tensor(truth,dtype=torch.float32)
    t=t.to(device)
    human=torch.from_numpy(data.human[fit]).to(device)
    # Targets for unannotated secondary faces are ignored by both auxiliary losses.
    valid=mask.float().to(device)
    opt=torch.optim.AdamW(net.parameters(),lr=.0021,weight_decay=.025)
    sched=torch.optim.lr_scheduler.CosineAnnealingLR(opt,cfg["epochs"],eta_min=.0001)
    weight=torch.ones_like(t)
    pos=t.new_tensor(cfg["pos"])
    history=[]
    for e in range(cfg["epochs"]):
        net.train()
        total=t.new_zeros(())
        order=rng.permutation(len(t))
        for j in range(0,len(t),48):
            ids=torch.tensor(order[j:j+48],device=device)
            a=x.index_select(0,ids)
            hint=rp[ids]
            gt=human[ids]
            if rng.random()<.5:
                # Paired symmetric regions and the 33 shape ratios are flip-invariant.
                a=a.flip(-1)
                hint=torch.stack([1-hint[:,:,0],hint[:,:,1]],-1)
                gt=torch.stack([1-gt[:,:,0],gt[:,:,1]],-1)
            if rng.random()<.35:
                dx,dy=rng.integers(-1,2,size=2).tolist()
                a=a.roll((dy,dx),(-2,-1))
                shift=gt.new_tensor([dx/16,dy/16])
                hint=hint+shift
                gt=gt+shift
            z,est,raw=net(a,hint,ratios[ids])
            loss=F.binary_cross_entropy_with_logits(z,t[ids],pos_weight=pos,reduction="none")
            geom=F.smooth_l1_loss(est,aux[ids],reduction="none").mean(1)
            region=F.binary_cross_entropy_with_logits(raw,grid_weights(gt),reduction="none").mean((1,2,3))
            loss=(loss*weight[ids]+(.45*geom+.5*region)*valid[ids]).mean()
            opt.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(),2.)
            opt.step()
            total+=loss.detach()*len(ids)
        sched.step()
        history.append(total.item()/len(t))
        if cfg["hard"]>0 and e+1==cfg["epochs"]//2:
            net.eval()
            with torch.no_grad():
                pred=torch.cat([net(a,b,c)[0] for a,b,c in zip(x.split(64),rp.split(64),ratios.split(64))])
                error=(pred.sigmoid()-torch.tensor(truth,dtype=torch.float32,device=device)).abs()
                weight=1+error.clamp(max=.65)*cfg["hard"]
                weight/=weight.mean()
    net.cpu().eval()
    with torch.no_grad():
        scores=torch.cat([net(torch.as_tensor(data.maps[ids]).float(),features["points"][ids],features["ratios"][ids])[0]
                          for ids in np.array_split(held,max(1,len(held)//40))])
    return net,history,scores


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,default=Path("artifacts/pain-v4"))
    p.add_argument("--device",default="cpu")
    p.add_argument("--stage",choices=["base","hard","seeds"],required=True)
    a=p.parse_args()
    torch.set_num_threads(2)
    data=Training(a.root,a.root/"landmarks/train.npz")
    run_trials(data,configs(a.stage),a.root/"loop"/a.stage,fit_attention,device=a.device)


if __name__=="__main__":
    main()
