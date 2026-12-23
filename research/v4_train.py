"""Train V4 heads with strict fold-local landmark prediction. No valid inputs."""
import argparse
import json
import os
from pathlib import Path
import time
import numpy as np
import torch
from .v4_vision import sha
from .v4_model import fit_dense, pooled, relative, shape_features, make_dense
from .v4_metrics import summary


def dump(path,data):
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    tmp.replace(path)


class Training:
    def __init__(self,root,landmark=None):
        self.root=root
        self.source={"alignment":root/"alignment/train.jsonl","features":root/"features/train_manual.npz",
                     "split":root/"alignment/split.npz"}
        rows=[json.loads(s) for s in self.source["alignment"].read_text().splitlines()]
        if any(r["split"]!="train" for r in rows):
            raise ValueError("Use training data only")
        keys=np.asarray([r["key"] for r in rows])
        folds=np.asarray([r["fold"] for r in rows])
        keep=folds>=0
        self.idx=np.flatnonzero(keep)
        self.rows=[rows[i] for i in self.idx]
        self.y=np.array([r["label"] for r in self.rows])
        self.folds=folds[keep]
        if len(set(keys))!=len(keys) or set(self.folds)!={0,1,2,3,4}:
            raise ValueError("invalid ids or folds")
        with np.load(self.source["split"]) as split:
            for k,x in [("keys",keys),("labels",[r["label"] for r in rows]),("folds",folds),("groups",[r["group"] for r in rows])]:
                if not np.array_equal(x,split[k]):
                    raise ValueError(f"invalid split {k}")
        for field in ("group","image_id"):
            seen={}
            for r in self.rows:
                if seen.setdefault(r[field],r["fold"])!=r["fold"]:
                    raise ValueError(f"{field} in multiple folds")
        with np.load(self.source["features"]) as data:
            if not np.array_equal(data["keys"],keys):
                raise ValueError("feature mismatch")
            meta=json.loads(data["meta"].item())
            if meta["mode"]!="manual" or meta["size"]!=224 or meta["pad"]!=.12:
                raise ValueError("Unexpected input crop")
            self.meta=meta
            self.maps=data["maps"][keep]
            self.cls=data["cls"][keep]
            self.crops=data["crops"][keep]
        self.global_features=pooled(self.maps,self.cls)
        self.mask=torch.tensor([r["landmarks"] is not None for r in self.rows])
        pts=np.asarray([r["landmarks"] if r["landmarks"] is not None else np.zeros((48,2)) for r in self.rows],dtype="f")
        self.aux=torch.from_numpy(shape_features(pts)[:,:12])
        self.human=relative(pts,self.crops)
        if landmark is not None:
            self.source["points"]=landmark
            with np.load(landmark) as z:
                if not np.array_equal(z["keys"],keys) or not np.array_equal(z["folds"],folds):
                    raise ValueError("landmark keys or folds mismatch")
                self.oof=z["manual"][keep].astype("f")
                self.nested=z["nested_manual"][:,keep].astype("f")
                if self.nested.shape!=(5,len(self.y),48,2) or not np.isfinite(self.nested).all():
                    raise ValueError("Missing nested landmarks")
                if not np.allclose(self.nested[self.folds,np.arange(len(self.y))],self.oof,atol=.0001):
                    raise ValueError("Held landmarks and OOF differ")
        self.hashes={k:sha(v) for k,v in self.source.items()}

    def features(self,k,geo):
        data={"image":self.global_features}
        if geo:
            pts=self.oof if k==-1 else self.nested[k]
            pos=relative(pts,self.crops)
            data["roi"]=pooled(self.maps,self.cls,pos)
            data["geometry"]=torch.from_numpy(shape_features(pts))
            data["ratios"]=data["geometry"][:,:33]
            data["points"]=torch.from_numpy(pos)
        return data

    def indices(self,k):
        return np.flatnonzero(self.folds!=k),np.flatnonzero(self.folds==k)


def dense_configs(stage):
    if stage=="image":
        items=[("image",["image"],10,2.4,.0,0,101),
               ("image_aux",["image"],14,2.4,.65,0,103)]
    else:
        items=[("geometry",["geometry"],14,2.4,0,0,112),
               ("ratios",["ratios"],16,2.4,0,0,116),
               ("eyes",["roi"],12,2.4,.45,0,118),
               ("local_shape",["roi","geometry"],12,2.4,.5,0,121),
               ("fused",["image","roi","geometry"],12,2.4,.5,0,123),
               ("fused_hard",["image","roi","geometry"],12,2.4,.5,1.5,123),
               ("global_shape",["image","ratios"],12,3,.6,0,125),
               ("eye_shape",["roi","ratios"],16,3,.35,1,127)]
    return [dict(name=n,inputs=keys,epochs=e,pos=pos,aux=aux,hard=h,seed=seed,kind="dense")
            for n,keys,e,pos,aux,h,seed in items]


def run_trials(data,configs,dest,fit_fn,geo=True,device="cpu"):
    dest.mkdir(parents=True,exist_ok=True)
    source=dict(data.hashes)
    for name in ["v4_train","v4_model","v4_metrics"] + (["v4_attention"] if configs[0]["kind"]=="attention" else []):
        source[name]=sha(Path(__file__).with_name(name+".py"))
    run=dict(source=source,configs=configs,device=device)
    protocol=dest/"run.json"
    if protocol.exists() and json.loads(protocol.read_text())!=run:
        raise ValueError("Training inputs changed. Choose a new output directory.")
    dump(protocol,run)
    t=time.monotonic()
    for k in range(5):
        features=data.features(k,geo)
        fit,held=data.indices(k)
        for cfg in configs:
            tag=cfg["name"]
            path=dest/f"{tag}_{k}.pt"
            if path.exists():
                continue
            seed=cfg["seed"]*100+k
            model,history,scores=fit_fn(data,features,cfg,fit,held,seed,device)
            if not np.isfinite(history).all() or not torch.isfinite(scores).all() or scores.shape!=(len(held),):
                raise ValueError("invalid training output")
            tmp=path.with_suffix(".partial")
            torch.save(dict(cfg=cfg,history=history,held=torch.from_numpy(held),scores=scores,
                            model=model.cpu().state_dict(),seed=seed),tmp)
            os.replace(tmp,path)
            print(f"fold {k} {tag} loss={history[-1]:.4f} time={time.monotonic()-t:.1f}",flush=True)
    trials={}
    all_scores={}
    for cfg in configs:
        tag=cfg["name"]
        oof=np.full(len(data.y),np.nan)
        hashes=[]
        for k in range(5):
            path=dest/f"{tag}_{k}.pt"
            ckpt=torch.load(path,map_location="cpu",weights_only=True)
            held=data.indices(k)[1]
            if ckpt["cfg"]!=cfg or not np.array_equal(ckpt["held"].numpy(),held):
                raise ValueError("invalid checkpoint")
            oof[held]=ckpt["scores"].numpy()
            hashes.append(sha(path))
        stat=summary(data.y,oof,data.folds)
        trials[tag]=dict(config=cfg,sha256=hashes,**stat)
        all_scores[tag]=oof
        print(tag,"auc",round(stat["roc_auc"],4),"ap",round(stat["average_precision"],4),
              "primary",stat["results"]["primary"],flush=True)
    np.savez(dest/"oof.npz",**all_scores)
    dump(dest/"trials.json",trials)


def dense_fn(data,features,cfg,fit,held,seed,device):
    model,history=fit_dense(features,cfg,data.y,fit,data.aux,data.mask,seed)
    with torch.no_grad():
        scores=model(make_dense(features,cfg["inputs"])[held])[0]
    return model,history,scores


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,default=Path("artifacts/pain-v4"))
    p.add_argument("--stage",choices=["image","fusion"],required=True)
    p.add_argument("--landmark",type=Path)
    p.add_argument("--run")
    a=p.parse_args()
    torch.set_num_threads(2)
    geo=a.stage=="fusion"
    tr=Training(a.root,(a.landmark or a.root/"landmarks/train.npz") if geo else None)
    run_trials(tr,dense_configs(a.stage),a.root/"loop"/(a.run or a.stage),dense_fn,geo=geo)
