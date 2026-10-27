# 自动框选与定位改进（2026-10-19）

## 已实现

自动检测单个正面猫脸；没有候选或有多个候选时提示手工框选，不把整张图偷偷作为猫脸。自动框经过训练集拟合的范围校正，以包含 CatFLW 标注中的耳朵区域。仍可拖框或输入坐标修正。

结果增加猫脸原图与关键点放大对照，点编号可开关；原图保留完整上下文。接口保留框来源，48 点仍使用原图像素坐标。

## 定位模型比较

相同固定划分：训练 1450、验证 310、测试 311。旧版使用末层 3×3 特征；新版使用 224 输入、中间三层 7×7 空间特征与岭回归。训练集拟合，验证集选择正则强度 10000。保留旧权重。

| 指标（越小越好） | 旧模型 | 新模型 |
|---|---:|---:|
| 验证平均 NME | 0.0383003 | 0.0293395 |
| 测试平均 NME | 0.0386719 | 0.0288448 |
| 测试 P90 NME | 0.0582866 | 0.0492063 |

测试平均误差下降约 25.4%。NME 是点位距离除以真实框对角线，不是准确率。这一对比使用真实标注框，不能代表自动框选全流程效果。测试划分已用于之前开发评估，不是新的外部验证；无法保证猫个体完全独立。

## 自动框选的实际边界

使用 [OpenCV 正面猫脸检测器](https://github.com/opencv/opencv/blob/4.x/data/haarcascades/haarcascade_frontalcatface_extended.xml)，并从训练集 654 个匹配样本拟合框范围的中位数偏移。校正只使用训练集。

311 张测试图片：158 张单一候选（50.8%），140 张未检测到，13 张多候选。单一候选中，148 张与标注框 IoU ≥ 0.5；校正后平均 IoU 0.7826（未校正 0.3722）。单一候选子集的全流程 NME 为 0.0400（未校正 0.0780），不包含未输出的 153 张。没有无猫背景测试集，不能声明背景误检率；检测结果需人工核对。

这仍是正面猫脸研究基线；侧脸、遮挡、特殊头型需人工修正，不宣称已经解决所有定位偏差。CatFLW 没有疼痛标签，自动疼痛仍为 awaiting_labels。

## 复现

```sh
TORCH_HOME="$PWD/.torch-cache" .venv/bin/python -m ml.cli train --manifest artifacts/catflw/manifest.json --out artifacts/catflw/multiscale --multiscale --image-size 224 --device cpu
.venv/bin/python -m ml.calibrate_detector artifacts/catflw/manifest.json artifacts/catflw/detector-calibration.json
sh start-local.sh
```

新版默认服务权重：`artifacts/catflw/multiscale/best.pt`。旧版：`artifacts/catflw/run/best.pt`。可通过 PETMIND_CHECKPOINT 指定。

数据来源：[CatFLW 官方说明](https://github.com/martvelge/CatFLW)，原始数据保持只读。

## 验证记录

Python 35 项测试及 5 个子测试通过；前端 10 项测试通过。包括无检测、多候选拒绝自动输出、自动框原图坐标、框范围校正、旧/新模型结构和原有人工评分流程。语法检查、编译检查及差异空白检查通过。

浏览器实测：`00000003_020.png` 正确显示未检测到提示；测试集中首个单一检测样本 `00000003_024.png` 自动框选并输出 48 点，区域切换及原图对照正常，无浏览器错误。此展示样本不是总体性能证明，整体性能以上述 311 张统计为准。截图保存在 `artifacts/observation-upgrade.jpg`。

全流程评估复现：`.venv/bin/python -m ml.evaluate_detector artifacts/catflw/multiscale/best.pt`。结果保存在 `artifacts/catflw/detection-metrics.json`，保留每张样本的候选数量及可输出样本的 IoU/NME。
