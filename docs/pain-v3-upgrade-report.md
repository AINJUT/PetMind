# Cat Pain Recognition Model v3 Upgrade Report (`pain-v3`)

Date: 2026-12-11  
Hardware: NVIDIA GeForce RTX 3060 Laptop GPU (6 GB VRAM, CUDA 12.1 / PyTorch 2.5.1+cu121, AMP fp16)  
Dataset: `cat pain.v1i.coco.zip` (2,040 images / 2,058 cat-face bounding boxes; extracted outside Git repo)  
Code & Artifacts:
- Training / CV / Calibration / Export pipeline: [`research/coco-v1/train_pain_v3.py`](../research/coco-v1/train_pain_v3.py)
- Apples-to-apples E2E SSD & GT evaluation: [`research/coco-v1/eval_pain_v3.py`](../research/coco-v1/eval_pain_v3.py)
- Exported production weights & manifest: [`research/coco-v1/weights/pain-v3/manifest.json`](../research/coco-v1/weights/pain-v3/manifest.json)

---

## 1. Executive Summary

We upgraded PetMind's cat pain classifier from the committed v1 ResNet18-kernel baselines (`multiscale_soft2`, `acc85`, `landmarks_maxaccuracy`) to **`pain-v3-dinov2_s_reg4-effnetv2_s-ensemble`**, a 2-model calibrated vision + 14-d FGS anatomical geometry ensemble exported as compact **fp16-storage / fp32-compute** self-contained TorchScript artifacts (`42.74 MB` + `42.21 MB`, both strictly `< 90 MB` with zero runtime network downloads).

On the **frozen, zero-leakage filename-family holdout** (`holdout_rounds4_8.csv`, 406 GT boxes / 401 matched SSD boxes across 68 completely unseen filename families):

- **Holdout E2E SSD Matched (`n=401`, primary benchmark)**:
  - **ROC-AUC**: `0.8703` (best v1 `acc85`) → **`0.8992`** (**`+0.0289`**)
  - **PR-AUC**: `0.5609` (best v1 `acc85`) → **`0.7069`** (**`+0.1460`**, paired 4,000-draw family bootstrap 95% CI `[+0.0421, +0.2400]`, **`P(v3 > v1) = 99.72%`**)
  - **Brier Score (Calibration)**: `0.0756` (best v1 `acc85`) → **`0.0615`** (**`-0.0141`**, **`P(v3 < v1) = 99.05%`**)
  - **Balanced Accuracy (@ OOF-tuned threshold `0.20`)**: `0.8155` (`acc85`) / `0.8251` (`multiscale_soft2`) → **`0.8259`** (with `86.78%` accuracy vs `80.30%` for `multiscale_soft2`, and Pain F1 **`0.5827`** vs `0.5714` / `0.5093`)
  - **High-Precision Operating Point (`@ 0.50`)**: **`92.27%` Accuracy** (`+1.50%` over v1 `landmarks_maxaccuracy`'s `90.77%`), **`74.01%` Balanced Accuracy** (`+6.25%` over `landmarks_maxaccuracy`'s `67.76%`), **`77.42%` Pain Precision**, **`60.76%` Pain F1**
  - **Selective Prediction (`abstain_band` enabled)**: **`93.99%` Accuracy** (`83.75%` Balanced Accuracy, `66.67%` Pain F1) at **`83.0%` coverage**; at fixed `85% / 90%` coverage (`@ th=0.20`), **`90.91% / 90.31%` Accuracy** (`86.63% / 86.65%` BalAcc) vs v1 `acc85`'s `87.98% / 87.81%`.
- **Holdout GT Boxes (`n=406`)**:
  - **ROC-AUC**: `0.8576` (`acc85`) → **`0.8993`** (**`+0.0417`**)
  - **PR-AUC**: `0.4870` (`acc85`) → **`0.6856`** (**`+0.1986`**)
  - **Balanced Accuracy**: `0.7347` (`acc85`) / `0.7693` (`multiscale_soft2`) → **`0.8507`** (**`+0.0814` to `+0.1160`**)
  - **Pain F1**: `0.4615` (`acc85`) → **`0.6154`** (**`+0.1539`**)
- **Mobile JPEG Q40 Robustness (Holdout SSD `n=401`)**:
  - v1 `acc85` degrades `-4.92%` in Balanced Accuracy (`81.55% → 76.63%`) and `-5.04%` in Pain F1 (`57.14% → 52.10%`).
  - `pain-v3` shows **zero degradation** under JPEG Q40: **ROC-AUC `0.8982`, PR-AUC `0.7126`, Accuracy `87.03%`, BalAcc `82.73%` (`+6.11%` over v1), Pain F1 `58.73%` (`+6.63%` over v1), Brier `0.0618`**.

---

## 2. Dataset Audit & Zero-Leakage Protocol

We audited `cat pain.v1i.coco.zip` using the exact SHA-256 + filename-family union-find grouping from `research/coco-v1/features.py`:

| Split / Partition | Images | Face Boxes | `pain` | `no_pain` | Filename Families | Leakage Status |
|---|---:|---:|---:|---:|---:|---|
| Full COCO Dataset | 2,040 | 2,058 | 260 (12.6%) | 1,798 (87.4%) | 339 | ~6.9:1 class imbalance |
| **Frozen Seed-42 Holdout (`holdout_rounds4_8.csv`)** | **405** | **406** | **49** | **357** | **68** | **0% family overlap with dev; untouched by both v1 and v3** |
| Dev Split (non-holdout, after cross-split dedup) | 1,626 | 1,643 | 209 | 1,434 | 270 | Used strictly for 5-fold StratifiedGroupKFold + OOF calibration |
| Excluded Cross-Split Near-Duplicate (`00000301`) | 9 | 9 | 2 | 7 | 1 | Excluded from dev (matches `possible_cross_split_duplicates.csv`) |
| Official Roboflow `train/` | 1,632 | 1,647 | 207 | 1,440 | 339 | Contains all 339 families |
| Official Roboflow `valid/` | 408 | 411 | 53 | 358 | 227 | **WARNING: 227/227 families (411/411 boxes, 100%) overlap Roboflow `train/`, and ~80% were directly in dev/v1 training** |

> **Critical Audit Finding**: 100% of Roboflow `valid/` boxes share a filename family with Roboflow `train/`, and ~80% of Roboflow `valid/` falls inside the seed-42 dev training partition used by both committed v1 and v3. Therefore, **the frozen seed-42 family-grouped holdout (`n=406` GT / `n=401` SSD-matched across 68 unseen families) is the ONLY valid apples-to-apples leak-free benchmark**. Roboflow `valid/` numbers are still reported in Section 5 with explicit leakage caveats.

### Cached E2E Detector & Landmark Pipeline
Running `research/coco-v1/weights/ssd-detector/selected-gated.pt` (`catface-ssd-20261027T075632Z-verified`) and `research/coco-v1/weights/multiscale/best.pt` (`catflw-multiscale-20261019`) across all 2,040 images:
- **Total SSD matches (IoU ≥ 0.5, greedy one-to-one)**: 2,023 / 2,058 GT boxes (98.3%)
- **Holdout SSD matches**: **401 / 406 GT boxes** (missed: `1 pain`, `4 no_pain`; extra unmatched detections: `5`)
- **Dev SSD matches**: 1,613 / 1,643 GT boxes (the 30 SSD-missed dev boxes use GT fallback during training so no training examples are dropped)
- For every crop, 48 crop-normalized landmarks `[0, 1]` are converted into the exact **14-d FGS anatomical geometry vector** matching `differentiable_fgs_geometry` in `research/coco_pain_training.py` (eye/ear/muzzle aspect ratios, ear-to-eye and muzzle-to-eye vertical offsets, 4 eyelid apertures + mean + left/right asymmetry, and ear-tip spread).

---

## 3. Architecture & 5-Fold StratifiedGroupKFold Experiments (Dev Only, `n=1,643`, 270 Families)

All three complementary vision+geometry candidates were evaluated with strict **5-fold `StratifiedGroupKFold`** (zero filename-family overlap between train and val folds), trained on RTX 3060 6GB AMP fp16 with:
- Frozen early layers + unfrozen top blocks/stages (`lr_backbone` `3.5e-5`–`1e-4`, `lr_head` `3.5e-4`–`5e-4`, `AdamW`, Cosine LR with warmup, EMA weight averaging)
- Multi-scale / dual pooling (`[CLS, Mean(patches), Max(patches)]` for ViT; `[AvgPool, MaxPool]` for ConvNets) fused with a standardized 14-d FGS geometry MLP (`LayerNorm + GELU`, 15% modality dropout + `0.05` Gaussian noise during training)
- Group-moderated (`group_count^-0.5`) + class-balanced sampling (~34% pain/batch) with Focal-BCE (`pos_weight=1.6, gamma=1.0, label_smoothing=0.03`)
- Realistic mobile augmentations: SSD box jitter (`±7%` shift, `0.90–1.14` scale), **mobile JPEG Q40–85** (`p=0.40`), flip synced with exact 14-d geometry left/right swap (`lid_l <-> lid_r`, `lid_l2 <-> lid_r2`), mild rotation (`±10°`), color/contrast/saturation/noise jitter, and random erasing.
- Flip TTA (2 views) averaged in raw logit space.

### 5-Fold CV Results on Dev (`n=1,643`, 270 filename families)

| Candidate Architecture | Input / Pretraining | Mean Fold ROC-AUC | Mean Fold PR-AUC | Pooled OOF ROC-AUC | Pooled OOF PR-AUC | Pooled OOF BalAcc | Pooled OOF Pain F1 | Pooled OOF Brier | Median Best Epoch | Selected OOF Weight |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **`dinov2_s_reg4`** (`vit_small_patch14_reg4_dinov2.lvd142m`) | 252px + 14-d FGS | **0.8909** | **0.5944** | **0.8824** | **0.5698** | **0.8023** | **0.5661** | **0.0770** | 8 | **0.85** |
| `convnext_tiny` (`convnext_tiny.fb_in22k_ft_in1k_384`) | 256px + 14-d FGS | 0.8798 | 0.5630 | 0.8613 | 0.4950 | 0.7745 | 0.5279 | 0.0824 | 6 | 0.00 (pruned) |
| **`effnetv2_s`** (`tf_efficientnetv2_s.in21k_ft_in1k`) | 256px + 14-d FGS | 0.8776 | 0.5434 | 0.8613 | 0.5051 | 0.7963 | 0.5487 | 0.0814 | 5 | **0.15** |
| **Selected OOF Ensemble (`0.85 dinov2_s_reg4 + 0.15 effnetv2_s`)** | 252/256px + 14-d FGS | **0.8940** | **0.5976** | **0.8856** | **0.5809** | **0.8097** | **0.5704** | **0.0755** | 8 / 6 | **Promoted** |

**Honest Experimental Notes**:
1. `dinov2_s_reg4` (self-supervised DINOv2 with 4 register tokens) was consistently the strongest individual architecture across all 5 folds (`0.8702`–`0.9082` ROC-AUC).
2. Blending `0.85 dinov2_s_reg4 + 0.15 effnetv2_s` (effective ~78% / 22% variance-normalized contribution since `effnetv2_s` has wider logit std `2.04` vs `1.29`) beat every single model and every 3-model combination including `convnext_tiny` on both pooled OOF (`0.8856 / 0.5809 / Brier 0.0755`) and mean-fold PR-AUC (`0.5976`). `convnext_tiny` was honestly pruned rather than adding `+54 MB` and latency without OOF gain.
3. All calibration parameters (`a=1.367329, b=-1.369983`), decision threshold (`0.20`), risk bands (`low_max=0.13, medium_max=0.603`), and abstention band (`min_margin=0.06, max_model_disagreement=0.25`) were fitted **strictly on the 5-fold OOF predictions** — never on the holdout set.

---

## 4. Apples-to-Apples Holdout Benchmark: Committed v1 vs `pain-v3` (ZERO Leakage)

### 4.1 Primary Benchmark: Frozen Holdout E2E SSD Crops (`n=401` matched / `406` total GT, 68 unseen families)

| Model | Operating Point | ROC-AUC [95% CI] | PR-AUC [95% CI] | Matched Acc | Matched BalAcc (All-GT E2E) | Pain Recall | Pain Prec | Pain F1 | Brier | Sel@85% Acc (BalAcc) | Sel@90% Acc (BalAcc) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| v1 `multiscale_soft2` | native margin ≥ 0 | 0.8649 [0.800, 0.917] | 0.5169 [0.397, 0.658] | 80.30% | 82.51% (81.19%) | 85.42% | 36.28% | 50.93% | 0.0769 | 82.11% (82.80%) | 82.83% (83.21%) |
| v1 `acc85` | native margin ≥ 0 | 0.8703 [0.809, 0.921] | 0.5609 [0.439, 0.683] | 86.53% | 81.55% (80.29%) | 75.00% | 46.15% | 57.14% | 0.0756 | 87.98% (85.18%) | 87.81% (84.62%) |
| v1 `landmarks_maxaccuracy` | native margin ≥ 0 | 0.8155 [0.740, 0.880] | 0.5315 [0.394, 0.659] | 90.77% | 67.76% (66.83%) | 37.50% | 72.00% | 49.32% | 0.0811 | 94.14% (50.00%) | 93.08% (53.70%) |
| v1 Calibrated Ensemble | `@ 0.50` | 0.8624 [0.798, 0.915] | 0.5589 [0.434, 0.682] | 90.27% | 70.18% (69.19%) | 43.75% | 63.64% | 51.85% | 0.0782 | 94.14% (69.21%) | 93.08% (67.99%) |
| v1 Calibrated Ensemble | `@ dev bal th=0.13` | 0.8624 [0.798, 0.915] | 0.5589 [0.434, 0.682] | 86.28% | 78.71% (77.51%) | 68.75% | 45.21% | 54.55% | 0.0782 | 88.86% (84.94%) | 88.37% (82.21%) |
| v3 member: `dinov2_s_reg4` | `@ OOF th=0.20` | 0.8911 [0.842, 0.931] | 0.6439 [0.522, 0.759] | 83.54% | 82.55% (81.25%) | 81.25% | 40.63% | 54.17% | 0.0681 | 87.10% (84.85%) | 85.87% (84.13%) |
| v3 member: `effnetv2_s` | `@ OOF th=0.20` | 0.8829 [0.819, 0.932] | 0.7021 [0.592, 0.799] | 89.53% | 76.95% (75.81%) | 60.42% | 55.77% | 58.00% | 0.0626 | 93.55% (83.33%) | 93.35% (81.63%) |
| **`pain-v3` Ensemble** | **`@ OOF th=0.20`** | **0.8992 [0.847, 0.943]** | **0.7069 [0.587, 0.808]** | **86.78%** | **82.59% (81.31%)** | **77.08%** | **46.84%** | **58.27%** | **0.0615** | **90.91% (86.63%)** | **90.31% (86.65%)** |
| **`pain-v3` Ensemble** | **`@ 0.50` (high-prec)** | **0.8992 [0.847, 0.943]** | **0.7069 [0.587, 0.808]** | **92.27%** | **74.01% (72.95%)** | **50.00%** | **77.42%** | **60.76%** | **0.0615** | **96.48%** | **95.85%** |
| **`pain-v3` w/ Abstain Band** | **83.0% cov (68 abstained)** | — | — | **93.99%** | **83.75%** | **71.43%** | **62.50%** | **66.67%** | — | — | — |

Confusion matrices on Holdout SSD (`n=401`):
- `pain-v3 @ 0.20`: `TN=311, FP=42, FN=11, TP=37` (E2E missed by SSD: `1 pain, 4 no_pain`; extra detections predicted pain: `4`)
- `pain-v3 @ 0.50`: `TN=346, FP=7, FN=24, TP=24` (same 98.0% specificity as `landmarks_maxaccuracy`, while raising pain recall from `37.5% → 50.0%` and precision from `72.0% → 77.4%`!)

### 4.2 Paired Family-Group Statistical Significance (`v3 - v1`, 4,000 Bootstrap Draws across 68 Unseen Families)

| Comparison (`n=401` Holdout SSD) | Δ ROC-AUC (95% CI) | P(v3 > v1) | Δ PR-AUC (95% CI) | P(v3 > v1) | Δ Brier | P(v3 < v1) |
|---|---:|---:|---:|---:|---:|---:|
| `pain-v3` − v1 `acc85` | `+0.0291` (`[-0.0187, +0.0751]`) | 89.38% | **`+0.1416`** (`[+0.0421, +0.2400]`) | **99.72%** | **`-0.0141`** | **99.05%** |
| `pain-v3` − v1 `multiscale_soft2` | `+0.0344` (`[-0.0144, +0.0803]`) | 92.45% | **`+0.1800`** (`[+0.0665, +0.2839]`) | **99.82%** | **`-0.0154`** | **99.50%** |
| `pain-v3` − v1 `landmarks_maxaccuracy` | **`+0.0840`** (`[+0.0195, +0.1522]`) | **99.45%** | **`+0.1736`** (`[+0.0599, +0.2914]`) | **99.82%** | **`-0.0198`** | **99.78%** |

### 4.3 Holdout GT Boxes (`n=406`, Isolating Classifier Accuracy from SSD Localization)

| Model (Holdout GT, `n=406`) | ROC-AUC | PR-AUC | Accuracy | BalAcc | Pain Recall | Pain Prec | Pain F1 | Brier | Sel@85% Acc |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| v1 `multiscale_soft2` (margin ≥ 0) | 0.8515 | 0.4535 | 79.56% | 76.93% | 73.47% | 33.96% | 46.45% | 0.0856 | 80.29% |
| v1 `acc85` (margin ≥ 0) | 0.8576 | 0.4870 | 82.76% | 73.47% | 61.22% | 37.04% | 46.15% | 0.0835 | 87.54% |
| v1 `landmarks_maxaccuracy` (margin ≥ 0) | 0.8116 | 0.5258 | 89.90% | 66.97% | 36.73% | 64.29% | 46.75% | 0.0848 | 94.20% |
| **`pain-v3` Ensemble (`@ OOF th=0.20`)** | **0.8993** | **0.6856** | **87.69%** | **85.07%** | **81.63%** | **49.38%** | **61.54%** | **0.0623** | **91.30%** |
| **`pain-v3` Ensemble (`@ 0.50`)** | **0.8993** | **0.6856** | **92.12%** | **72.63%** | **46.94%** | **79.31%** | **58.97%** | **0.0623** | **96.81%** |
| **`pain-v3` w/ Abstain Band (82.0% cov)** | — | — | **94.90%** | **85.61%** | **74.19%** | **71.88%** | **73.02%** | — | — |

### 4.4 Ablations & Mobile Robustness (Holdout SSD `n=401`)

| Diagnostic Experiment | ROC-AUC | PR-AUC | Accuracy | BalAcc | Pain F1 | Brier | Finding |
|---|---:|---:|---:|---:|---:|---:|---|
| `pain-v3` with 14-d FGS geometry (production) | 0.8992 | 0.7069 | 86.78% | **82.59%** | 58.27% | **0.0615** | Real 14-d FGS geometry adds **`+3.84%` Balanced Accuracy** and improves Brier calibration (`-0.0042`) |
| `pain-v3` with mean-imputed geometry (ablated) | 0.9037 | 0.7128 | 89.03% | 78.75% | 59.62% | 0.0657 | Visual backbones alone preserve ranking; geometry strengthens sensitivity & calibration at clinical operating point |
| v1 `acc85` under Mobile **JPEG Q40** | 0.8692 | 0.5830 | 85.79% | 76.63% | 52.10% | 0.0728 | Degrades `-4.92%` BalAcc & `-5.04%` Pain F1 under heavy phone JPEG compression |
| **`pain-v3` under Mobile JPEG Q40** | **0.8982** | **0.7126** | **87.03%** | **82.73%** | **58.73%** | **0.0618** | **Zero degradation** under Q40 compression (`+6.11%` BalAcc & `+6.63%` Pain F1 over v1) |

---

## 5. Official Roboflow `valid/` Reference Metrics (With Explicit Leakage Warning)

> **Leakage Warning**: As audited in Section 2, **100% of Roboflow `valid/` (411/411 boxes, 227/227 filename families) overlaps Roboflow `train/`**, and **~80% of Roboflow `valid/` images were part of the seed-42 dev split used to train BOTH committed v1 and `pain-v3`**. These numbers are included purely for historical continuity with prior reports and **must NOT be interpreted as generalization accuracy**.

| Model (Roboflow `valid/` SSD, `n=404` matched / `411` GT) | ROC-AUC | PR-AUC | Accuracy | BalAcc | Pain Recall | Pain Prec | Pain F1 | Brier |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| v1 `multiscale_soft2` *(~80% in training)* | 0.9452 | 0.8332 | 83.91% | 88.34% | 94.34% | 44.64% | 60.61% | 0.0478 |
| v1 `acc85` *(~80% in training)* | 0.9425 | 0.8187 | 88.61% | 86.24% | 83.02% | 54.32% | 65.67% | 0.0497 |
| v1 `landmarks_maxaccuracy` *(~80% in training)* | 0.9297 | 0.8861 | 96.29% | 87.45% | 75.47% | 95.24% | 84.21% | 0.0333 |
| **`pain-v3` Ensemble (`@ th=0.20`, ~80% in dev)** | **0.9685** | **0.8680** | **90.35%** | **92.04%** | **94.34%** | **58.14%** | **71.94%** | **0.0447** |
| **`pain-v3` Ensemble GT (`n=411`, `@ th=0.20`)** | **0.9680** | **0.8530** | **90.75%** | **92.28%** | **94.34%** | **58.82%** | **72.46%** | **0.0463** |

---

## 6. Production Export Verification & Runtime Contract

All weights in `research/coco-v1/weights/pain-v3/` use **fp16 weight storage + native fp32 compute** (`Fp16StorageLinear` / `Fp16StorageConv2d`) traced into self-contained TorchScript modules requiring **zero external downloads** at runtime:

| Artifact | Size (Limit `< 90 MB`) | Signature (`uses_geom=true`) | Warm CPU Latency (2-view TTA) | Warm CUDA Latency (2-view TTA) | CPU vs CUDA Max Abs Diff |
|---|---:|---|---:|---:|---:|
| `pain_v3_dinov2_s_reg4_fp16.pt` | **42.74 MB** | `(B,3,252,252), (B,14) -> (B,1) fp32` | 218.5 ms | 18.9 ms | `0.00000` |
| `pain_v3_effnetv2_s_fp16.pt` | **42.21 MB** | `(B,3,256,256), (B,14) -> (B,1) fp32` | 172.9 ms | 49.9 ms | `0.00163` |
| **Total Ensemble** | **84.95 MB** (max file 42.74 MB) | `manifest.json` (`schema_version=1`) | **391.4 ms / face** | **68.8 ms / face** | **Verified on CPU & CUDA** |

### Limitations & Clinical Boundaries
- This dataset originates from web-sourced CatFLW cat photos with secondary binary pain/no_pain annotations (~8–10% inherent label ambiguity) rather than veterinarian-verified clinical ground truth.
- `pain-v3` is an observational screening upgrade with calibrated risk bands (`low < 0.13`, `medium 0.13–0.603`, `high ≥ 0.603`) and an explicit abstention band (`unable` when `|p - 0.20| < 0.06` or model probability spread `> 0.25`) — it is **not** a veterinary medical diagnosis.

---

## 7. Exact Reproduction Commands

```powershell
# 1. Extract dataset outside repo (never commit raw images)
Expand-Archive "E:\xwechat_files\wxid_iavrsd4s3gry22_a1de\msg\file\2026-12\cat pain.v1i.coco.zip" `
  -DestinationPath "$env:TEMP\petmind-datasets\cat-pain-coco" -Force

# 2. Build SSD + 48-landmark + 14-d FGS cache & evaluate committed v1 baselines
E:\orca\PetMind\backend\.venv\Scripts\python.exe research\coco-v1\eval_pain_v3.py `
  --dataset "$env:TEMP\petmind-datasets\cat-pain-coco" --eval-v1 --device cuda

# 3. Run 5-fold StratifiedGroupKFold CV, OOF calibration, and fp16 TorchScript export
E:\orca\PetMind\backend\.venv\Scripts\python.exe research\coco-v1\train_pain_v3.py `
  --dataset "$env:TEMP\petmind-datasets\cat-pain-coco" `
  --candidates dinov2_s_reg4 convnext_tiny effnetv2_s --folds 5 --export-final --device cuda

# 4. Run apples-to-apples v1 vs v3 holdout evaluation + CPU/CUDA runtime verification
E:\orca\PetMind\backend\.venv\Scripts\python.exe research\coco-v1\eval_pain_v3.py `
  --dataset "$env:TEMP\petmind-datasets\cat-pain-coco" --eval-v1 `
  --manifest research\coco-v1\weights\pain-v3\manifest.json --verify-runtime --device cuda
```
