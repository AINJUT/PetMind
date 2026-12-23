"""V4 local ViT-S/14 image features. No classifier, annotation points or labels used."""
import argparse
import hashlib
import json
import math
import time
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image, ImageOps
from torchvision.models.vision_transformer import VisionTransformer


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def crop_rect(size, box, pad=0.12):
    w, h = size
    x, y, r, b = map(float, box)
    if not (0 <= x < r <= w + 1 and 0 <= y < b <= h + 1):
        raise ValueError(f"invalid box {box} for {size}")
    dx, dy = pad * (r - x), pad * (b - y)
    return max(0, math.floor(x-dx)), max(0, math.floor(y-dy)), min(w, math.ceil(r+dx)), min(h, math.ceil(b+dy))


class Vision:
    def __init__(self, source, device="cpu", size=224):
        self.net = VisionTransformer(image_size=224, patch_size=14, num_layers=12,
                                     num_heads=6, hidden_dim=384, mlp_dim=1536)
        self.net.heads = torch.nn.Identity()
        self.net.load_state_dict(torch.load(source, weights_only=True, map_location="cpu"))
        self.net.eval().to(device)
        self.device = device
        self.size = size
        if size % 14:
            raise ValueError("expected size divisible by 14")
        torch.backends.mha.set_fastpath_enabled(False)

    @torch.inference_mode()
    def encode(self, images, boxes, pad=0.12):
        crops = [crop_rect(im.size, b, pad) for im, b in zip(images, boxes, strict=True)]
        rgb = np.stack([np.array(im.convert("RGB").crop(c).resize((self.size, self.size), Image.Resampling.BICUBIC))
                        for im,c in zip(images,crops)])
        x = torch.from_numpy(rgb).float() / 255
        x = (x - torch.tensor([.485, .456, .406])) / torch.tensor([.229, .224, .225])
        x = x.permute(0,3,1,2).to(self.device)
        x = torch.cat([x, x.flip(-1)])
        vit, side = self.net, self.size // 14
        patch = vit.conv_proj(x).flatten(2).transpose(1,2)
        pos = vit.encoder.pos_embedding
        if side != 16:
            grid = pos[:,1:].transpose(1,2).reshape(1,384,16,16)
            grid = F.interpolate(grid, size=(side,side), mode="bicubic", align_corners=False)
            pos = torch.cat([pos[:,:1], grid.flatten(2).transpose(1,2)], 1)
        z = torch.cat([vit.class_token.expand(len(x),-1,-1), patch],1) + pos
        maps = []
        for i,layer in enumerate(vit.encoder.layers):
            z = layer(z)
            if i in (8,10,11):
                maps.append(F.layer_norm(z[:,1:], (384,)))
        fmap = torch.stack(maps).mean(0).transpose(1,2).reshape(len(x),384,side,side)
        a,b = fmap.chunk(2)
        c,d = vit.encoder.ln(z[:,0]).chunk(2)
        return ((a+b.flip(-1))*.5).half().cpu().numpy(), ((c+d)*.5).cpu().numpy(), np.asarray(crops)


def encode_rows(net, rows, mode, batch=8, pad=.12):
    field = "bbox" if mode == "manual" else mode + "_bbox"
    indices = [i for i,row in enumerate(rows) if row[field] is not None]
    side = net.size//14
    maps = np.zeros((len(rows),384,side,side), dtype=np.float16)
    cls = np.zeros((len(rows),384), dtype=np.float32)
    crops = np.zeros((len(rows),4),dtype=np.int32)
    t = time.monotonic()
    for j in range(0,len(indices),batch):
        ids = indices[j:j+batch]
        images = []
        for i in ids:
            with Image.open(rows[i]["image_path"]) as im:
                images.append(ImageOps.exif_transpose(im).convert("RGB"))
        maps[ids], cls[ids], crops[ids] = net.encode(images, [rows[i][field] for i in ids],pad)
        if j % (batch*15) == 0:
            print(mode,j+len(ids),len(indices),round(time.monotonic()-t,1),flush=True)
    if not np.isfinite(maps).all() or not np.isfinite(cls).all():
        raise ValueError("nonfinite vision features")
    return dict(keys=np.asarray([r["key"] for r in rows]), maps=maps, cls=cls, crops=crops)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--manifest",type=Path,required=True)
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--dest",type=Path,required=True)
    p.add_argument("--mode",default="manual",choices=["manual","ssd","clean"])
    p.add_argument("--device",default="cpu")
    p.add_argument("--batch",type=int,default=8)
    p.add_argument("--size",type=int,default=224)
    p.add_argument("--pad",type=float,default=.12)
    a=p.parse_args()
    torch.set_num_threads(3)
    rows=[json.loads(line) for line in a.manifest.read_text().splitlines()]
    meta=dict(manifest=sha(a.manifest),source=sha(a.source),code=sha(__file__),mode=a.mode,size=a.size,pad=a.pad)
    if a.dest.exists():
        with np.load(a.dest) as z:
            if json.loads(z["meta"].item()) != meta:
                raise ValueError("stale vision cache, use a new path")
        return
    net=Vision(a.source,a.device,a.size)
    data=encode_rows(net,rows,a.mode,a.batch,a.pad)
    a.dest.parent.mkdir(parents=True,exist_ok=True)
    tmp=a.dest.with_suffix(".partial.npz")
    np.savez(tmp,**data,meta=json.dumps(meta))
    tmp.replace(a.dest)
    print("done",a.dest,meta,flush=True)


if __name__=="__main__":
    main()
