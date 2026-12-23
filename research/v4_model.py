"""V4 heads. Only the training losses access human landmarks."""
import numpy as np
import torch
from torch import nn
import torch.nn.functional as F


def relative(points, crops):
    xy = np.asarray(points, np.float32)
    c = np.asarray(crops, np.float32)
    if xy.shape != (len(c),48,2) or c.shape != (len(xy),4):
        raise ValueError("mismatched landmark and crop arrays")
    if not np.isfinite(xy).all() or not np.isfinite(c).all() or (c[:,2:] <= c[:,:2]).any():
        raise ValueError("invalid points or crop bounds")
    return (xy - c[:,None,:2]) / (c[:,None,2:] - c[:,None,:2])


def shape_features(xy):
    """Scale- and in-plane roll-invariant ratios with a robust lower bound."""
    p = np.asarray(xy,np.float32)
    def dist(i,j):
        return np.linalg.norm(p[:,i]-p[:,j],axis=-1).clip(min=1e-5)
    base = dist(3,1).clip(min=.06)
    eye = (p[:,1] - p[:,3])/base[:,None]
    q = (p - (p[:,1:2]+p[:,3:4])/2) / base[:,None,None]
    x = (q * eye[:,None]).sum(-1)
    y = q[:,:,1] * eye[:,None,0] - q[:,:,0] * eye[:,None,1]
    feats=[]
    def pair(a,b):
        feats.extend([.5*(a+b),np.abs(a-b)])
    pair(dist(6,7)/base,dist(10,11)/base)
    pair(dist(6,7)/dist(4,5),dist(10,11)/dist(8,9))
    pair(dist(4,5)/base,dist(8,9)/base)
    pair(y[:,24],y[:,29])
    pair(-x[:,24],x[:,29])
    pair(dist(3,24)/base,dist(1,29)/base)
    pair(dist(22,26)/base,dist(27,31)/base)
    pair(dist(3,22)/base,dist(1,31)/base)
    pair(dist(0,3)/base,dist(0,1)/base)
    pair(dist(19,0)/base,dist(21,0)/base)
    pair(dist(32,3)/base,dist(35,1)/base)
    pair(dist(3,38)/base,dist(1,39)/base)
    for a,b in [(24,29),(22,31),(26,27),(19,21),(5,9),(14,15),(42,43),(46,47),(0,2)]:
        feats.append(dist(a,b)/base)
    return np.column_stack([*feats,x,y]).clip(-6,6).astype("f")


def pool_tokens(maps, points):
    """Soft ROIs at predicted left/right eyes, ear tips and muzzle."""
    centers = points[:,[3,1,24,29,0]].clamp(-.1,1.1)
    side = maps.size(-1)
    v = (torch.arange(side,device=maps.device,dtype=maps.dtype)+.5)/side
    dy = centers[:,:,1,None,None]-v[None,None,:,None]
    dx = centers[:,:,0,None,None]-v[None,None,None,:]
    sigma = maps.new_tensor([.057,.057,.088,.088,.076])[None,:,None,None]
    w = (-.5*(dx.square()+dy.square())/sigma.square()).flatten(2).softmax(-1)
    raw = torch.bmm(w,maps.flatten(2).transpose(1,2))
    left,right,ea,eb,muzzle = raw.unbind(1)
    return torch.cat([.5*(left+right), .5*(ea+eb), muzzle,(left-right).abs()],1)


def pooled(maps, cls, points=None):
    outputs=[]
    for i in range(0,len(cls),32):
        arr = torch.from_numpy(np.asarray(maps[i:i+32],np.float32))
        if points is None:
            parts=[arr.mean((2,3)), arr.amax((2,3)),
                   torch.as_tensor(cls[i:i+32]), F.adaptive_avg_pool2d(arr,2).flatten(1)]
            out = torch.cat(parts,1)
        else:
            out = pool_tokens(arr,torch.from_numpy(points[i:i+32]))
        outputs.append(out)
    return torch.cat(outputs)


def project(size,width,drop):
    return nn.Sequential(nn.Dropout(drop),nn.Linear(size,width),nn.LayerNorm(width),nn.GELU())


class Dense(nn.Module):
    """Separate bottlenecks stop high-dimensional image features drowning out geometry."""
    def __init__(self, dims):
        super().__init__()
        self.dims = dims
        self.register_buffer("mu",torch.zeros(sum(dims)))
        self.register_buffer("sd",torch.ones(sum(dims)))
        self.parts = nn.ModuleList(project(d, 48 if d<200 else 96, .22) for d in dims)
        total=sum(48 if d<200 else 96 for d in dims)
        self.head = nn.Sequential(nn.Dropout(.28),nn.Linear(total,1))
        self.aux = nn.Linear(total,12)

    def forward(self,x):
        x=((x-self.mu)/self.sd).clamp(-4,4)
        v=torch.cat([m(t) for m,t in zip(self.parts,x.split(self.dims,1))],1)
        return self.head(v).flatten(),self.aux(v)


def make_dense(data,keys):
    return torch.cat([data[k] for k in keys],1)


def fit_dense(features, cfg, y, fit, targets, mask, seed):
    torch.manual_seed(seed)
    keys=cfg["inputs"]
    net=Dense([features[k].size(1) for k in keys])
    x=make_dense(features,keys)[fit]
    net.mu.copy_(x.mean(0))
    net.sd.copy_(x.std(0).clamp_min(1e-4))
    lab=torch.as_tensor(y[fit],dtype=torch.float32)
    aux=targets[fit]
    use=mask[fit]
    if int(use.sum()) < 2:
        raise ValueError("Each fit needs at least two annotated faces for auxiliary scaling")
    aux=((aux-aux[use].mean(0))/aux[use].std(0).clamp_min(.01)).clamp(-3,3)
    opt=torch.optim.AdamW(net.parameters(),lr=.0017,weight_decay=.04)
    epochs=cfg["epochs"]
    sched=torch.optim.lr_scheduler.CosineAnnealingLR(opt,epochs,eta_min=.0001)
    weights=torch.ones_like(lab)
    history=[]
    for e in range(epochs):
        net.train()
        total=0
        for ids in torch.randperm(len(lab)).split(64):
            logits,geo=net(x[ids])
            bce=F.binary_cross_entropy_with_logits(logits,lab[ids],pos_weight=lab.new_tensor(cfg["pos"]),reduction="none")
            reg=F.smooth_l1_loss(geo,aux[ids],reduction="none").mean(1)
            loss=(bce*weights[ids]+cfg["aux"]*reg*use[ids]).mean()
            opt.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(),2.)
            opt.step()
            total+=loss.item()*len(ids)
        sched.step()
        history.append(total/len(lab))
        if cfg["hard"] and e+1==epochs//2:
            net.eval()
            with torch.no_grad():
                error=(net(x)[0].sigmoid()-lab).abs()
                weights=1+error.clamp(max=.65)*cfg["hard"]
                weights/=weights.mean()
    return net.eval(),history
