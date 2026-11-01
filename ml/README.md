# CatFLW 本机训练

这是猫脸 **48 个关键点定位**的可复现训练管线。输入为整张照片和人工/已知猫脸框，输出原图像素坐标。模型使用 ImageNet 预训练 MobileNetV3-small 空间特征，冻结骨干，实际训练坐标回归层。它不包含自动猫脸检测，也不产生疼痛、FGS 或诊断结论。

## 环境与运行

在项目独立环境安装 `torch torchvision numpy Pillow`，不要修改系统 Python。首次训练会由 torchvision 下载 MobileNetV3-small 官方预训练权重。`--no-pretrained` 只用于离线烟雾测试，不能替代正式训练。

```sh
python -m ml.cli audit \
  --data '/Users/dhs/Documents/知识点总结/研究生课件/ai 工程/CatFLW dataset' \
  --out artifacts/catflw

python -m ml.cli train \
  --manifest artifacts/catflw/manifest.json \
  --out artifacts/catflw/run \
  --epochs 100 --device cpu --threads 4

python -m ml.cli evaluate \
  --manifest artifacts/catflw/manifest.json \
  --checkpoint artifacts/catflw/run/best.pt --split test

python -m ml.cli predict \
  --checkpoint artifacts/catflw/run/best.pt \
  --image '/absolute/path/cat.jpg' \
  --bbox 10 20 250 260 \
  --out artifacts/prediction.json

python -m unittest discover -s tests -p 'test_landmarks.py' -v
```

`bbox` 的格式是 `[左上x, 左上y, 右下x, 右下y]`，单位为原图像素。训练、离线评估使用数据集标注框；网页需要人工框选，不能将这种评估解释为整图自动检测结果。训练只读取原始数据，报告/权重写入 `artifacts`。EXIF 不旋转，保持与 CatFLW 原始坐标一致；上传端应先将图像方向标准化再提供框选坐标。

## 数据与拆分

- 校验全部图像实际解码、48×2 有限坐标、边界框合法性、关键点是否超出图像。
- SHA-256 完全重复图像只保留一份，异常项列入 `audit.json`。
- 对全图计算64位 dHash，汉明距离≤4的图片通过连通分量分组，使用固定种子42按相似组拆为约70%/15%/15%训练/验证/测试集；各集合图片比例可能略有偏差。
- 文件名前缀不作为猫个体ID。没有个体ID时，相似组只能降低近重复泄漏，**不能证明个体独立性**。正式研究仍需人工同猫审核或可靠来源ID。
- `manifest.json`保存图像/标签哈希、拆分、坐标和全局数据指纹。特征提取会核对图片哈希；缓存绑定数据指纹、模型结构、输入尺寸和随机种子。
- 原始标签保留在 manifest 中作为评估依据；推理结果只由模型生成。

## 训练与指标

先将标注框向外扩展10%，裁剪并缩放至160×160；坐标转换为裁剪图相对坐标。冻结骨干，计算3×3空间特征，只用训练集计算特征均值/标准差和平均脸基线。默认使用 Ridge 回归训练96维坐标层，仅在训练集拟合，从预设正则化系数 10/100/1000/10000/100000 中按验证集 NME 选择。权重转换回 Torch 线性层供部署使用。`--solver adam` 可运行 AdamW/Smooth L1 对照实验；默认 Ridge 不使用 epoch/lr/patience 参数。

每张图片的 NME = 48 个预测点与标注点的平均欧氏距离 / **原始标注框对角线长度**。越小越好；它不是疼痛评分、分类准确率，也不能和使用眼间距归一化的论文数字直接比较。

- `run/best.pt`：验证集最佳权重及训练数据指纹。
- `run/history.json`：各 Ridge 候选的验证NME；Adam模式下为每轮损失与验证NME。
- `run/metrics.json`：验证/测试NME均值、中位数、P90及平均脸基线，设备与训练参数。
- `run/feature_cache.pt`：加快继续实验的本机特征缓存。
- `run/{val,test}_examples/*.jpg`：按固定顺序展示样本，绿色圆圈是标注，红色叉是模型预测，未按好坏挑选。

测试集只在当前训练运行的模型选择结束后评估。反复查看测试结果再改参数会造成测试集污染；后续调参只依据验证集，并为正式论文准备新的外部测试集。

## Python 接口

```python
from PIL import Image
from ml.inference import LandmarkPredictor

predictor = LandmarkPredictor('artifacts/catflw/run/best.pt', device='cpu')
result = predictor.predict(Image.open('cat.jpg'), bbox=[10, 20, 250, 260])
# result['landmarks']: 48×2 原图坐标
# result['model_version'], result['checkpoint_sha256']
# result['confidence'] is None：未校准置信度，禁止制造分值。
```

推理时不把坐标裁切到图像内来掩盖错误，越界点附加复核提示。短头猫、侧脸、遮挡、眼病和项圈等子组尚无独立验证。数据没有FGS/疼痛标签，后续疼痛功能必须基于独立人工评分/临床标注，不能把关键点几何值改名为疼痛概率。

## P0 猫脸检测器微调

旧 Haar 基线可用 `CatFaceDetector(backend='haar')` 或验收命令 `--backend haar` 复现。新版使用 Torchvision SSDLite320/MobileNetV3 Large，数据框由本机 CatFLW 提供，不把猫身体框当作猫脸训练标签。

```sh
mkdir -p .torch-cache/hub/checkpoints
curl --fail --location https://download.pytorch.org/models/ssdlite320_mobilenet_v3_large_coco-a79551df.pth --output .torch-cache/hub/checkpoints/ssdlite320_mobilenet_v3_large_coco-a79551df.pth
PYTORCH_ENABLE_MPS_FALLBACK=1 .venv/bin/python -m ml.train_detector --device mps --epochs 40 --budget-epochs 12
TORCH_HOME="$PWD/.torch-cache" .venv/bin/python -m ml.calibrate_verifier --checkpoint artifacts/catflw/ssd-detector/best.pt
.venv/bin/python -m ml.acceptance --backend ssd --detector-checkpoint artifacts/catflw/ssd-detector/selected-gated.pt --out artifacts/mvp-ssd-gated-20261027
```

无 Apple GPU 时指定 `--device cpu`，训练会更慢。训练只读取 train、val 的像素和标签；验证集选择阈值和权重，记录每轮结果。`--epochs` 决定学习率调度长度，`--budget-epochs` 决定本次最大实际训练轮数。

默认运行模型由本机 `artifacts/catflw/active-detector.json` 决定，其示例为 `{"backend":"ssd","checkpoint":"artifacts/catflw/ssd-detector/selected-gated.pt"}`。在完成验收并确认优于原基线后再配置。指定权重缺失时不自动回退；删去此配置可恢复旧 Haar 基线。模型权重、数据与激活配置都不纳入 Git。
