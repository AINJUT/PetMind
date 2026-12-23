"""V4.1 local cue features. All points in this module are predictions."""
import numpy as np
import torch
from torch import nn
from .v4_model import relative, shape_features, pool_tokens
from .v41_geometry import features as geometry


def regional(maps, points):
    # Bilateral averages use the same channel order after a horizontal flip.
    n, c, side, w=maps.shape
    if side!=w:
        raise ValueError("Square patch map required")
    centers=points[:,[1,3,24,29,0,19,21,22,31]]
    x=(torch.arange(side,dtype=maps.dtype)+.5)/side
    widths=maps.new_tensor([.039,.039,.078,.078,.053,.051,.051,.060,.060])
    dx=centers[:,:,0,None,None]-x[None,None,None,:]
    dy=centers[:,:,1,None,None]-x[None,None,:,None]
    heat=(-.5*(dx.square()+dy.square())/widths[None,:,None,None].square()).flatten(2)
    values=heat.softmax(-1)@maps.flatten(2).transpose(1,2)
    l,r,e1,e2,nose,m1,m2,b1,b2=values.unbind(1)
    eye=(l+r)*.5
    tip=(e1+e2)*.5
    return dict(eye=eye,eye_pair=torch.cat([eye,(l-r).abs()],1),
                face=torch.cat([eye,tip,nose,(m1+m2)*.5,(b1+b2)*.5],1),
                contrast=torch.cat([eye,eye-nose,eye-(m1+m2)*.5,tip-(b1+b2)*.5],1))


def signals(maps,cls,crops,points,high=None,keys=None):
    """Compute the same compact descriptors for either cached maps or a live image."""
    if not len(points) or len(maps)!=len(points) or len(cls)!=len(points):
        raise ValueError("Missing or unaligned feature inputs")
    rel=relative(points,crops)
    base={"geometry":shape_features(points),
          "pair":geometry(points,"paired"),"sym":geometry(points,"symmetric")}
    out={k:torch.from_numpy(v.astype("f")) for k,v in base.items() if keys is None or k in keys}
    for prefix,features in (("",(maps,cls)),("hi_",high)):
        if features is None or (keys and prefix and not any(k.startswith("hi_") for k in keys)):
            continue
        m,cl=features
        if len(m)!=len(points) or len(cl)!=len(points):
            raise ValueError("Unaligned multi-scale features")
        blocks={}
        for idx in range(0,len(m),32):
            sl=slice(idx,idx+32)
            a=torch.as_tensor(m[sl]).float()
            p=torch.as_tensor(rel[sl]).float()
            values=regional(a,p)
            values["roi"]=pool_tokens(a,p)
            values["whole"]=torch.cat([a.mean((2,3)),a.amax((2,3)),torch.as_tensor(cl[sl]).float()],1)
            for name,v in values.items():
                if keys is None or prefix+name in keys:
                    blocks.setdefault(prefix+name,[]).append(v)
        out.update({k:torch.cat(v) for k,v in blocks.items()})
    if (keys and not set(keys)<=out.keys()) or any(not torch.isfinite(v).all() for v in out.values()):
        raise ValueError("Invalid live feature set")
    return out


class CueClassifier(nn.Module):
    def __init__(self,dims,drop=.24):
        super().__init__()
        self.dims=list(dims)
        self.register_buffer("mu",torch.zeros(sum(dims)))
        self.register_buffer("scale",torch.ones(sum(dims)))
        widths=[32 if d<200 else 64 for d in dims]
        self.encoders=nn.ModuleList(nn.Sequential(nn.Dropout(drop),nn.Linear(d,w),
                nn.LayerNorm(w),nn.GELU()) for d,w in zip(dims,widths,strict=True))
        self.score=nn.Sequential(nn.Dropout(.25),nn.Linear(sum(widths),1))
        self.shape=nn.Linear(sum(widths),12)

    def forward(self,x):
        x=((x-self.mu)/self.scale).clamp(-3.5,3.5)
        h=torch.cat([module(block) for module,block in
                     zip(self.encoders,x.split(self.dims,1),strict=True)],1)
        return self.score(h).flatten(),self.shape(h)


def from_state(ck):
    net=CueClassifier(ck["dims"])
    net.load_state_dict(ck["state"])
    return net.eval().requires_grad_(False)


def score_heads(data,entries):
    scores={}
    for name,ck in entries.items():
        x=torch.cat([data[k] for k in ck["keys"]],1)
        net=ck["net"] if "net" in ck else from_state(ck)
        with torch.inference_mode():
            scores[name]=net(x)[0].double().numpy()
    return scores
