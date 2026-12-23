"""Offline PetMind V4.1, pixels only. No network, filenames or human landmarks as inputs."""
import argparse
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image,ImageOps
import torch

from . import v41_geometry,v41_smooth
from .v4_predict import V4
from .v4_vision import Vision,sha
from .v41_head import signals,from_state,score_heads
from .v41_policy import apply


VERSION="petmind-v4.1"
FILES={"base/manifest.json","experts.pt","geometry.npz","smooth.npz","policy.json"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify(folder):
    meta=read(folder/"manifest.json")
    if meta["version"]!=VERSION or set(meta["files"])!=FILES:
        raise ValueError("Unexpected V4.1 model structure")
    for name,digest in meta["files"].items():
        if sha(folder/name)!=digest:
            raise ValueError(f"Changed weight or policy: {name}")
    return meta


class Shapes:
    """Load all six compact geometry states once, keeping prediction independent of sklearn."""
    def __init__(self,path,module):
        self.module=module
        with np.load(path,allow_pickle=False) as z:
            if str(z["version"])!=module.VERSION:
                raise ValueError("Mismatched geometry model")
            self.layout=str(z["layout"])
            self.states=[{k[len(prefix):]:z[k] for k in z.files if k.startswith(prefix)}
                         for prefix in ("full_","0_","1_","2_","3_","4_")]
        if any(not p for p in self.states):
            raise ValueError("Missing geometry weights")

    def stack(self,points):
        if self.module is v41_geometry:
            x=self.module.features(points,self.layout)
            fn=self.module.score
        else:
            x=self.module.design(points,self.layout)
            fn=self.module.forward
        return np.stack([fn(x,p) for p in self.states])


def combine(stack,ensemble):
    a=np.asarray(stack,dtype=float)
    if (a.ndim!=2 or len(a)!=6 or not np.isfinite(a).all() or
            ensemble!={"full":.5,"fold_mean":.5}):
        raise ValueError("Expected full plus five fold predictors")
    return ensemble["full"]*a[0]+ensemble["fold_mean"]*a[1:].mean(0)


class V41:
    def __init__(self,model_dir):
        root=Path(model_dir)
        self.manifest=verify(root)
        self.policy=read(root/"policy.json")
        if self.policy["version"]!=VERSION:
            raise ValueError("Bad policy version")
        self.base=V4(root/"base")
        if (self.base.manifest["training_sha256"]!=self.manifest["training_sha256"] or
                self.base.config["landmark_method"]!="dino"):
            raise ValueError("Unexpected reference training data or points")
        self.default=self.policy["default"]
        self.cuts={k:mode["threshold"] for k,mode in self.policy["modes"].items()}
        if self.default not in self.cuts or not all(math.isfinite(t) for t in self.cuts.values()):
            raise ValueError("Invalid decision thresholds")
        self.shapes={"forest":Shapes(root/"geometry.npz",v41_geometry),
                     "smooth":Shapes(root/"smooth.npz",v41_smooth)}
        bank=torch.load(root/"experts.pt",map_location="cpu",weights_only=True)
        names=set(self.policy["calibration"])-{"base","forest","smooth"}
        if not names or len(bank)!=6 or any(set(h)!=names for h in bank):
            raise ValueError("Expert table mismatch")
        for fold,b in enumerate(bank,start=-1):
            for ck in b.values():
                if ck["fold"]!=fold:
                    raise ValueError("Expert held fold mismatch")
                ck["net"]=from_state(ck)
        self.bank=bank
        self.keys=set().union(*(h["keys"] for h in bank[0].values()))
        self.high=Vision(root/"base/vision.pt",size=336) if any(k.startswith("hi_") for k in self.keys) else None

    @torch.inference_mode()
    def features(self,maps,cls,crops,points,high):
        base=self.base.score_features(maps,cls,crops,points)["fusion"]
        inputs=signals(maps,cls,crops,points,high,self.keys)
        ensemble=self.policy["ensemble"]
        scores=[score_heads(inputs,bank) for bank in self.bank]
        raw={name:combine([s[name] for s in scores],ensemble) for name in scores[0]}
        for name,model in self.shapes.items():
            if name in self.policy["calibration"]:
                raw[name]=combine(model.stack(points),ensemble)
        raw["base"]=base
        return apply(raw,self.policy),base

    @torch.inference_mode()
    def predict_all(self,image,*,points=False):
        image=ImageOps.exif_transpose(image).convert("RGB")
        boxes=self.base.detector.detect(image)
        if len(boxes)!=1:
            return dict(status="multiple_faces" if boxes else "no_face",boxes=boxes,
                        scores=None,reference=None,message="请提供一张只有一只猫、面部清晰的正面照。")
        maps,cls,crops=self.base.vision.encode([image],boxes)
        pts=self.base.landmarks.from_map(maps[0],crops[0])
        high=None
        if self.high is not None:
            m,c,b=self.high.encode([image],boxes)
            if not np.array_equal(b,crops):
                raise ValueError("Inconsistent views")
            high=(m,c)
        scores,base=self.features(maps,cls,crops,pts[None],high)
        result=dict(status="ok",boxes=boxes,scores={k:float(s[0]) for k,s in scores.items()},
                    reference=float(base[0]))
        if points:
            result["landmarks"]=pts.tolist()
        return result

    def predict(self,image,mode=None,include_points=False):
        mode=self.default if mode is None else mode
        if mode not in self.cuts:
            raise ValueError(f"Unknown operating point: {mode}")
        result=self.predict_all(image,points=include_points)
        if result["status"]!="ok":
            return dict(status=result["status"],boxes=result["boxes"],score=None,alert=None,
                        message=result["message"])
        score=result["scores"][mode]
        cut=self.cuts[mode]
        alert=score>=cut
        out=dict(status="ok",box=result["boxes"][0],mode=mode,score=score,threshold=cut,alert=alert,
                 message="观察到可能与不适相关的面部信号。" if alert else "这张照片未触发提醒，仍无法排除疼痛。",
                 note="分数仅用于当前模式的判断，不能解释为疼痛概率、严重程度或诊断。")
        if include_points:
            out["landmarks"]=result["landmarks"]
        return out


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("image",type=Path)
    p.add_argument("--model",type=Path,default=Path(__file__).resolve().parents[1] / "models/pain-v4-1")
    p.add_argument("--mode",choices=["recall80","sensitive","fusion_recall80","primary","fusion_primary"])
    p.add_argument("--points",action="store_true")
    a=p.parse_args()
    torch.set_num_threads(3)
    model=V41(a.model)
    with Image.open(a.image) as image:
        print(json.dumps(model.predict(image,a.mode,a.points),ensure_ascii=False,indent=2,allow_nan=False))


if __name__=="__main__":
    main()
