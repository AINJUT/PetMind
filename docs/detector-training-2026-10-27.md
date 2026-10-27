> 优先级已调整：痛苦程度识别为唯一 P0。本文件是猫脸检测辅助模块的历史记录，以 [核心 MVP 与优先级](mvp-priority.md) 为准。

> 最终启用方案包括猫类别核验，完整结果及边界见 [验收结果](detector-results-2026-10-27.md)。

# 猫脸检测实施记录（辅助模块）

## 本轮决策

替换旧正面猫脸 Haar 检测器，使用 PyTorch 官方 COCO 预训练 SSDLite320 + MobileNetV3 Large，在现有 CatFLW 框标注上微调为背景/猫脸两类。模型仍需依据证据确认，不能将猫身体检测直接作为猫脸结果。

模型与依赖文档：https://docs.pytorch.org/vision/main/models/generated/torchvision.models.detection.ssdlite320_mobilenet_v3_large.html

数据沿用固定分组划分：1450 训练 / 310 验证 / 311 开发测试；仅训练集反向传播，验证集选择权重和分数阈值。所有图片与原始标签哈希在读取时核验。使用水平翻转、亮度和对比度增强。输入 320；GPU 训练，CPU 页面推理。

训练最多 40 轮，验证结果 10 轮未改善时停止。本次资源预算在查看新模型测试集之前固定为最多 12 个已完成轮次；若验证 10 轮未改善则更早停止，保留验证最佳权重。训练监控不读取测试集。

测试需要报告与 47.6% Haar 基线一致的自动正确框比例，且失败计入分母；继续报告 IoU≥0.75、框与关键点共同达标比例以及全流程延迟。初步门槛为正确框90%、框与点位85%、CPU暖运行P95≤2秒；代表性无猫测试和猫个体独立外部验收仍缺失。

只有新结果优于旧基线，才生成 ignored artifacts/catflw/active-detector.json 激活。缺少指定权重时明确报错，不能偷偷回退到不同模型。保留 --backend haar 复现原基线。

复现：

```sh
PYTORCH_ENABLE_MPS_FALLBACK=1 .venv/bin/python -m ml.train_detector --epochs 40 --budget-epochs 12 --batch-size 16 --device mps
.venv/bin/python -m ml.acceptance --backend ssd --detector-checkpoint artifacts/catflw/ssd-detector/best.pt --out artifacts/mvp-ssd-20261027
```
