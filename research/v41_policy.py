"""Identical operating-point arithmetic for training replay and offline prediction."""
import math
import numpy as np


def transform(x,kind):
    x=np.asarray(x,np.float64)
    if kind=="logit":
        if ((x<0)|(x>1)).any():
            raise ValueError("Expected a score in [0, 1]")
        x=x.clip(1e-6,1-1e-6)
        return np.log(x/(1-x))
    if kind!="raw":
        raise ValueError("Unknown score transform")
    return x


def standardize(raw,calibration):
    output={}
    for name,(kind,mean,scale) in calibration.items():
        if not math.isfinite(mean) or not math.isfinite(scale) or scale<=0:
            raise ValueError("Bad calibration")
        output[name]=(transform(raw[name],kind)-mean)/scale
    return output


def blend(z,weights):
    if (not weights or not all(np.isfinite(w) and w>0 for w in weights.values())
            or abs(sum(weights.values())-1)>1e-7):
        raise ValueError("Bad model weights")
    return sum(w*z[k] for k,w in weights.items())


def decision(base,value,mode):
    """Return a signed margin. A missing detection always stays missing."""
    if np.shape(base)!=np.shape(value):
        raise ValueError("Score shape mismatch")
    raw=np.asarray(base,float)
    kind=mode["rule"]
    if kind=="guard":
        if not 0<mode["original_cut"]<mode["protect"]<1 or mode["threshold"]!=0:
            raise ValueError("Invalid gate")
        # Preserve all strong original calls. The expert may veto only weak calls.
        return np.minimum(4*(raw-mode["original_cut"]),
                          np.maximum(4*(raw-mode["protect"]),value-mode["floor"]))
    if kind=="blend":
        if mode["protect"] is None:
            return np.where(np.isfinite(raw),value,np.nan)
        # At the learned threshold, a strong original alert or sufficient fused support suffices.
        return np.maximum(value,mode["threshold"]+4*(raw-mode["protect"]))
    raise ValueError("Unsupported rule")


def scored(base,z,mode):
    if mode["rule"]=="rescue":
        if mode["threshold"]!=0 or mode["guard"]["rule"]!="guard":
            raise ValueError("Invalid recovery rule")
        guard=scored(base,z,mode["guard"])
        return np.maximum(guard,blend(z,mode["weights"])-mode["recovery_cut"])
    return decision(base,blend(z,mode["weights"]),mode)


def apply(raw,policy):
    base=np.asarray(raw["base"])
    if base.ndim!=1 or not np.isfinite(base).all():
        raise ValueError("Only score detected faces")
    z=standardize(raw,policy["calibration"])
    if any(v.shape!=base.shape or not np.isfinite(v).all() for v in z.values()):
        raise ValueError("Invalid or misaligned inputs")
    return {k:scored(base,z,m) for k,m in policy["modes"].items()}
