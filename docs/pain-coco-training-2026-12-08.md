# 猫咪疼痛识别模型联合训练报告（Cat Pain COCO + CatFLW）

日期：2026-12-08
数据源：
- `/Users/dhs/Documents/知识点总结/研究生课件/ai 工程/cat pain.v1i.coco`（2,040 张图 / 2,058 个猫脸框：训练 1,647 [1,440 `no_pain` / 207 `pain`]；验证 411 [358 `no_pain` / 53 `pain`]）
- `/Users/dhs/Documents/知识点总结/研究生课件/ai 工程/CatFLW dataset`（2,079 张图及 48 个猫脸关键点，与 `cat pain.v1i.coco` **100% 一一匹配**，另含 39 张仅用于关键点辅助监督的无标签猫脸图）

## 1. 数据审计与防泄漏约束

- 跨划分重复检测：`train` 与 `valid` 之间 **0 张完全重复**（SHA-256 / dHash=0），仅 2 张近重复（dHash ≤ 4）；`no_pain` 与 `pain` 的分辨率、命名前缀、脸框面积比分布一致，无明显伪特征捷径。
- 关键点对齐约束：仅当 COCO 脸框与 CatFLW 脸框 `IoU ≥ 0.30` 时绑定 48 点监督，避免多猫照片中串猫。
- 严格纯图像推理：测试/验证阶段**绝不输入 CatFLW 真值关键点**，仅输入裁剪猫脸像素。
- 严格无泄漏校准：所有集成权重与分类阈值仅在训练集内划出的 1/6 内部校准集（274 个猫脸，未参与反向传播）上拟合，官方 411 个验证猫脸保持完全 untouched。

## 2. 实验迭代与验证集对比（官方 `valid`，411 个猫脸）

| 轮次 / 模型 | 输入与架构要点 | 48点误差 | ROC-AUC | PR-AUC | Acc@0.5 | Acc@内部校准阈值 | Pain F1@0.5 | BalAcc@0.5 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| v1 基线：`ConvNeXt-Tiny` | 224px, pad=0.25, 全局池化, Focal(γ=1.5) | 0.0795 | 0.8788 | 0.5014 | 87.35% | 87.11% | 36.59% | 62.20% |
| 纯预测 48 点几何 MLP | 现役 `catflw-crop-v4` 预测点 + FGS 几何比值 | — | 0.7771 | 0.3860 | 85.65% | 87.84% | 27.16% | 58.00% |
| v2：`EfficientNet-V2-S` | 288px, pad=0.15, 空间 48 点头 + AvgMaxPool + FGS 几何融合 | 0.0462 | 0.8677 | 0.5209 | 87.35% | 88.08% | 52.73% | **73.45%** |
| v2：`Swin-T` | 224px, pad=0.15, 空间 48 点头 + AvgMaxPool + FGS 几何融合 | 0.0487 | 0.8806 | 0.5881 | 87.35% | 87.83% | 50.94% | 71.84% |
| v2：`ConvNeXt-Small` | 288px, pad=0.15, 空间 48 点头 + AvgMaxPool + FGS 几何融合 | **0.0267** | 0.9016 | 0.6031 | **89.54%** | **89.78%** | **54.74%** | 72.29% |
| **v2 集成（0.9 ConvNeXt-S + 0.1 EffNet-V2-S）** | 内部校准集无泄漏拟合权重 + 6 视角 TTA | **0.0267** | **0.9031** | **0.6105** | 89.29% | **89.78%**（内部校准 91.24%） | 54.17% | 72.15% |

- 集成模型在 `@0.5` 混淆矩阵：`TN=341, FP=17, FN=27, TP=26`（Pain Precision=60.5%, Recall=49.1%）。
- 集成模型在 `@0.70`（校准 Macro-F1 阈值）混淆矩阵：`TN=347, FP=11, FN=31, TP=22`（Accuracy=89.78%, Pain Precision=66.7%, Recall=41.5%）。

## 3. 为什么当前数据下未能达到 95%（实证上限分析）

1. **标注噪声与单图歧义**：可视化抽检误判案例发现，该数据集是对公开网络猫图（CatFLW）的二次标注，缺乏兽医临床真值——部分标为 `pain` 的猫双眼圆睁、双耳直立，而部分标为 `no_pain` 的猫紧闭双眼/明显眯眼，数据本身存在约 8%–10% 的边界/标签噪声。
2. **真值关键点诊断上限佐证**：在诊断实验中，即使把视觉模型与 **CatFLW 真值 48 点几何特征**直接融合，官方验证集最佳准确率也停留在 **89.73%**（`ROC-AUC = 0.8952`）；当前纯图像 v2 集成模型已超越该诊断基线（`ROC-AUC = 0.9031, PR-AUC = 0.6105, Acc = 89.78%`）。
3. **正样本稀缺（7:1 严重不均衡）**：训练集仅 207 张 `pain` 样本，验证集仅 53 张 `pain`；要在 411 张上达到 95% 准确率，总误判数不能超过 20 个，在当前标注噪声与正样本规模下无法通过纯调参合理突破（绝不通过验证集过拟合/泄漏来虚构 95%）。

## 4. 代码、权重产物与复现命令

- 训练管线：`research/coco_pain_training.py`
- 集成校准与单图推理：`research/pain_coco_ensemble.py`
- 单元测试：`tests/test_coco_pain_training.py`
- 模型权重与报告（已保存在本机 `artifacts/`，未纳入 Git）：
  - `artifacts/pain-coco-v2/convnext_small_single.pt`
  - `artifacts/pain-coco-v2/swin_t_single.pt`
  - `artifacts/pain-coco-v2/efficientnet_v2_s_single.pt`
  - `artifacts/pain-coco-v2/ensemble_report.json`

```sh
# 训练 ConvNeXt-Small v2（支持 --folds 5 做全量 5 折交叉验证）
backend/.venv-vision/bin/python -m research.coco_pain_training \
  --coco "/Users/dhs/Documents/知识点总结/研究生课件/ai 工程/cat pain.v1i.coco" \
  --catflw "/Users/dhs/Documents/知识点总结/研究生课件/ai 工程/CatFLW dataset" \
  --out artifacts/pain-coco-v2 --backbone convnext_small --image-size 288 --padding 0.15 --epochs 12

# 集成校准与验证集评估
backend/.venv-vision/bin/python -m research.pain_coco_ensemble \
  --coco "/Users/dhs/Documents/知识点总结/研究生课件/ai 工程/cat pain.v1i.coco" \
  --catflw "/Users/dhs/Documents/知识点总结/研究生课件/ai 工程/CatFLW dataset" \
  --checkpoints artifacts/pain-coco-v2/convnext_small_single.pt artifacts/pain-coco-v2/swin_t_single.pt artifacts/pain-coco-v2/efficientnet_v2_s_single.pt \
  --out artifacts/pain-coco-v2/ensemble_report.json
```

> 边界声明：本模型为研究级二分类基线，未经过独立兽医临床验证，不自动部署到主应用前端，也不能替代兽医诊断；CatFLW 数据集遵循 CC BY-NC 4.0 非商业协议。
