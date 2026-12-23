"""Offline V4 prediction from pixels alone. Scores are not probabilities."""
import argparse
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
import torch

from .v4_attention import CueNet
from .v4_detector import CleanSSD
from .v4_geo_control import predict_logits
from .v4_landmarks import LandmarkPredictor
from .v4_model import Dense, make_dense, pooled, relative, shape_features
from .v4_select import combine, GEO, read
from .v4_vision import sha, Vision


def verify(folder):
    spec=read(folder/"manifest.json")
    required={"vision.pt","detector.pt","pain.pt","landmarks.pt","config.json","geometry.npz"}
    if set(spec["files"])!=required or spec["version"]!="petmind-v4":
        raise ValueError("Unexpected V4 bundle")
    for name,digest in spec["files"].items():
        if sha(folder/name)!=digest:
            raise ValueError(f"Unexpected file contents: {name}")
    return spec


def load_state(entry):
    stack=[]
    if len(entry["states"])!=6:
        raise ValueError("Expected full refit and five fold networks")
    for state in entry["states"]:
        net=CueNet(entry["cfg"]) if entry["cfg"]["kind"]=="attention" else Dense(entry["dims"])
        net.load_state_dict(state)
        stack.append(net.eval().requires_grad_(False))
    return entry["cfg"],stack


class V4:
    def __init__(self,model_dir, *, controls=False):
        folder=Path(model_dir)
        self.manifest=verify(folder)
        self.config=read(folder/"config.json")
        self.detector=CleanSSD(folder/"detector.pt")
        if self.detector.training_fingerprint!=self.manifest["training_sha256"]:
            raise ValueError("Mismatched detector training set")
        self.vision=Vision(folder/"vision.pt")
        self.landmarks=LandmarkPredictor(folder/"landmarks.pt",vision=self.vision)
        self.recipes=self.config["recipes"] if controls else {"fusion":self.config["recipes"]["fusion"]}
        used=set().union(*(r["weights"] for r in self.recipes.values()))
        bank=torch.load(folder/"pain.pt",map_location="cpu",weights_only=True)
        self.networks={n:load_state(bank[n]) for n in used-{GEO}}
        self.geo=None
        if GEO in used:
            with np.load(folder/"geometry.npz") as z:
                self.geo=dict(z)
        self.inputs=set().union(*(c.get("inputs",[]) for c,_ in self.networks.values()))
        if any(not math.isfinite(t) for r in self.recipes.values() for t in r["thresholds"].values()):
            raise ValueError("Nonfinite operating point")

    @torch.inference_mode()
    def score_features(self,maps,cls,crops,points):
        """Ordered arrays for detected faces only; no ground-truth fields."""
        if not len(points) or len(maps)!=len(points) or len(cls)!=len(points):
            raise ValueError("Expected a non-empty list of aligned detections")
        p=relative(points,crops)
        geom=torch.from_numpy(shape_features(points))
        features={"geometry":geom,"ratios":geom[:,:33],"points":torch.from_numpy(p)}
        if "image" in self.inputs:
            features["image"]=pooled(maps,cls)
        if "roi" in self.inputs:
            features["roi"]=pooled(maps,cls,p)
        w=self.config["ensemble"]
        raw={}
        if self.geo is not None:
            raw[GEO]=(w["full"]*predict_logits(points,self.geo,"full")+
                      w["fold_mean"]*predict_logits(points,self.geo,"mean"))
        for n,(cfg,stack) in self.networks.items():
            if cfg["kind"]=="attention":
                inputs=[torch.as_tensor(maps).float(),features["points"],features["ratios"]]
            else:
                inputs=[make_dense(features,cfg["inputs"])]
            scores=torch.stack([model(*inputs)[0] for model in stack]).double().cpu().numpy()
            raw[n]=w["full"]*scores[0]+w["fold_mean"]*scores[1:].mean(0)
        if not all(np.isfinite(s).all() for s in raw.values()):
            raise ValueError("Nonfinite pain score")
        return {k:combine(raw,r["weights"],r["calibration"]) for k,r in self.recipes.items()}

    def predict(self,image,mode="primary",include_points=False):
        image=ImageOps.exif_transpose(image).convert("RGB")
        thresholds=self.recipes["fusion"]["thresholds"]
        if mode not in thresholds:
            raise ValueError("Unknown operating point")
        boxes=self.detector.detect(image)
        if len(boxes)!=1:
            return {"status":"no_face" if not boxes else "multiple_faces","boxes":boxes,
                    "score":None,"alert":None,"message":"请提供一张只有一只猫、面部清晰的正面照。"}
        maps,cls,crops=self.vision.encode([image],boxes)
        if self.config["landmark_method"]=="dino":
            pts=self.landmarks.from_map(maps[0],crops[0])
        else:
            pts=self.landmarks(image,boxes[0])
        score=float(self.score_features(maps,cls,crops,pts[None])["fusion"][0])
        alert=score>=thresholds[mode]
        result=dict(status="ok",box=boxes[0],mode=mode,score=score,threshold=thresholds[mode],alert=alert,
                    message="观察到可能与不适相关的面部信号。" if alert else "这张照片未触发提醒，仍无法排除疼痛。",
                    note="研究模型分数不代表疼痛概率，不能作为诊断。")
        if include_points:
            result["landmarks"]=pts.tolist()
        return result


def main():
    p=argparse.ArgumentParser()
    p.add_argument("image",type=Path)
    p.add_argument("--model",type=Path,default=Path("artifacts/pain-v4/model"))
    p.add_argument("--mode",default="primary",choices=["primary","accuracy","balanced","recall70","recall80"])
    p.add_argument("--points",action="store_true")
    a=p.parse_args()
    torch.set_num_threads(3)
    model=V4(a.model)
    with Image.open(a.image) as im:
        print(json.dumps(model.predict(im,a.mode,a.points),ensure_ascii=False,indent=2,allow_nan=False))


if __name__=="__main__":
    main()
