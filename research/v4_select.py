"""Train-only V4 recipe search, with individual and stacked control branches."""
import argparse
import csv
import itertools
import json
from pathlib import Path

import numpy as np
import torch

from .v4_metrics import summary, thresholds, metrics
from .v4_train import dump
from .v4_vision import sha

STAGES = ("image", "fusion", "base", "hard", "seeds", "distill", "repeat")
GEO = "geo_control"
FIXED = {"image", "image_aux", "visual", "visual_teacher", "local_control"}
SHAPE = {"geometry", "ratios", GEO}


def read(path):
    return json.loads(path.read_text())


def load_training(root, stages):
    with np.load(root/"alignment/split.npz") as split:
        keep = split["folds"] >= 0
        y, folds = split["labels"][keep], split["folds"][keep]
    audit=read(root/"alignment/audit.json")
    source = {k:sha(root/path) for k,path in (
        ("alignment","alignment/train.jsonl"),("split","alignment/split.npz"),
        ("features","features/train_manual.npz"),("points","landmarks/train.npz"))}
    if (audit["train"]["manifest_sha256"]!=source["alignment"] or audit["split_sha256"]!=source["split"]
            or sorted(audit["excluded_train"])!=sorted(read(Path(__file__).with_name("v4_exclusions.json")))):
        raise ValueError("Unexpected cohort or exclusion set")
    points=read(root/"landmarks/freeze.json")
    selected=points["candidates"][points["method"]]
    if (points["train_sha256"]!=source["alignment"] or selected["predictions_sha256"]!=source["points"]
            or sha(root/"landmarks/model.pt")!=selected["checkpoint_sha256"]):
        raise ValueError("Unverified landmark model")
    raw,configs,provenance={},{},{}
    for stage in stages:
        path=root/"loop"/stage
        run=read(path/"run.json")
        for k,v in run["source"].items():
            expected=source.get(k)
            if expected is None:
                expected=sha(Path(__file__).with_name(k+".py"))
            if v!=expected:
                raise ValueError(f"{stage}: stale {k}")
        records=read(path/"trials.json")
        with np.load(path/"oof.npz") as scores:
            for cfg in run["configs"]:
                name=cfg["name"]
                entry=records[name]
                if cfg!=entry["config"] or name in raw:
                    raise ValueError("Duplicate trial or configuration mismatch")
                raw[name]=scores[name]
                for k in range(5):
                    ref=path/f"{name}_{k}.pt"
                    if sha(ref)!=entry["sha256"][k]:
                        raise ValueError("Invalid fold hash")
                    ck=torch.load(ref,weights_only=True,map_location="cpu")
                    if (ck["cfg"]!=cfg or not np.array_equal(ck["held"],np.flatnonzero(folds==k))
                            or not np.array_equal(ck["scores"],raw[name][folds==k])):
                        raise ValueError("Invalid fold score order")
                configs[name]=cfg
                provenance[name]=dict(stage=stage,sha256=entry["sha256"])
    geo=root/"geometry"
    report=read(geo/"report.json")
    if (report["input_sha256"]["train.npz"]!=source["points"] or
            sha(geo/"oof.npy")!=report["oof_sha256"] or sha(geo/"model.npz")!=report["model_sha256"]):
        raise ValueError("Invalid geometry scores")
    raw[GEO]=np.load(geo/"oof.npy")
    configs[GEO]=dict(kind="geometry",name=GEO,method=report["selected"])
    provenance[GEO]=dict(stage="geometry",sha256=report["model_sha256"])
    if not all(x.shape==y.shape and np.isfinite(x).all() and np.std(x)>1e-6 for x in raw.values()):
        raise ValueError("Invalid score matrix")
    return y,folds,source,raw,configs,provenance


def recipes(names):
    """Keep an explicit fixed grid of non-negative weights, independent of holdout data."""
    names=set(names)
    groups=[(n,) for n in sorted(names)]
    for g in [("spatial_teacher","spatial_2","spatial_3"),
              ("local_teacher","local_2","local_3"),
              ("spatial_teacher","spatial_2","spatial_3","local_teacher","local_2","local_3"),
              ("spatial_teacher","local_teacher"),
              ("visual_teacher","local_control"),("geometry",GEO),
              ("repeat_289","repeat_491","repeat_773"),
              ("soft_fused","soft_fused_hard"),
              ("spatial_teacher","local_teacher","repeat_289","repeat_491","repeat_773")]:
        if set(g)<=names:
            groups.append(g)
    for g in groups:
        yield {n:1/len(g) for n in g}
    for a,b in itertools.combinations(groups,2):
        if set(a)&set(b) or len(a)+len(b)>8:
            continue
        if set(a)<=SHAPE and set(b)<=SHAPE:
            continue
        if set(a)<=FIXED and set(b)<=FIXED:
            continue
        for w in (.25,.5,.75):
            yield {**{n:w/len(a) for n in a}, **{n:(1-w)/len(b) for n in b}}


def combine(raw,weights,calibration):
    z=sum(w*((raw[n]-calibration[n][0])/calibration[n][1]) for n,w in weights.items())
    return 1/(1+np.exp(-np.clip(z,-25,25)))


def calibrate(raw, use):
    return {n:[float(np.mean(s[use])),float(np.std(s[use]))] for n,s in raw.items()}


def recipe_stats(y,folds,raw,weights,cal):
    s=combine(raw,weights,cal)
    stat=summary(y,s,folds)
    # Sensitivity check: train the operating point on the other four OOF blocks.
    # The shared base training sets make this a calibration diagnostic, not nested model selection.
    cross=np.empty_like(s)
    ts=[]
    for k in range(5):
        fit=folds!=k
        t=thresholds(y[fit],s[fit])["primary"]
        ts.append(t)
        cross[~fit]=s[~fit]>=t
    return dict(weights=weights,calibration={n:cal[n] for n in weights},
                threshold_stability=metrics(y,cross,.5),other_fold_cutoffs=ts,**stat)


def search(y,folds,raw):
    cal=calibrate(raw,slice(None))
    best={}
    table=[]
    seen=set()
    for weights in recipes(raw):
        key=tuple(sorted((k,round(v,8)) for k,v in weights.items()))
        if key in seen:
            continue
        seen.add(key)
        stat=summary(y,combine(raw,weights,cal),folds)
        group="image_only" if set(weights)<=FIXED else "shape_only" if set(weights)<=SHAPE else "fusion"
        row=dict(group=group,rank=stat["rank"],auc=stat["roc_auc"],ap=stat["average_precision"],
                 **stat["results"]["primary"],accuracy_mode=stat["results"]["accuracy"]["accuracy"],
                 recipe=json.dumps(weights,sort_keys=True))
        table.append(row)
        if group not in best or row["rank"]>best[group]["rank"]:
            best[group]=row
    selected={k:recipe_stats(y,folds,raw,json.loads(v["recipe"]),cal) for k,v in best.items()}
    selected["global_baseline"]=recipe_stats(y,folds,raw,{"image":1.},cal)
    return selected,sorted(table,key=lambda r:-r["rank"])


def run(root,stages,dest):
    y,folds,source,raw,configs,provenance=load_training(root,stages)
    selected,rows=search(y,folds,raw)
    dest.mkdir(parents=True,exist_ok=True)
    if (dest/"selection.json").exists():
        raise FileExistsError(f"Refusing to change selection {dest}")
    with (dest/"candidates.csv").open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    logits={k:combine(raw,v["weights"],v["calibration"]) for k,v in selected.items()}
    np.savez(dest/"selected_oof.npz",folds=folds,**logits)
    payload=dict(version="petmind-v4",samples=len(y),pain=int(y.sum()),source=source,
                 candidates=len(rows),selected=selected,configs=configs,provenance=provenance,
                 ensemble_weights={"full":.5,"fold_mean":.5},
                 code_sha256=sha(Path(__file__)),protocol_sha256=sha(root/"protocol.md"),
                 candidate_sha256=sha(dest/"candidates.csv"),scores_sha256=sha(dest/"selected_oof.npz"))
    dump(dest/"selection.json",payload)
    for k,v in selected.items():
        print(k,v["weights"],"AUC",round(v["roc_auc"],4),"AP",round(v["average_precision"],4),
              "primary",v["results"]["primary"],"accuracy",v["results"]["accuracy"]["accuracy"])
    print(len(rows),"recipes selected on train OOF only")
    return payload


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--root",type=Path,default=Path("artifacts/pain-v4"))
    p.add_argument("--stages",nargs="+",default=STAGES)
    p.add_argument("--dest",type=Path)
    args=p.parse_args()
    run(args.root,args.stages,args.dest or args.root/"selection")
