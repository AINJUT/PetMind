# 猫脸与 48 点关键点识别：论文方法的工程边界

参考论文：[Martvel 等，Scientific Reports 2024](https://www.nature.com/articles/s41598-024-78406-2)。论文处理的是视频，不是单张照片：按 1.5、3 或 6 FPS 采帧，使用定制 YOLOv8 模型定位猫脸，再使用 ELD 检测 48 个面部关键点并筛除低质量帧，最后才由自编码器与 XGBoost 进行时序疼痛分类。论文中的两组准确率不是 PetMind 的实测结果。

`petmind.ai.video_landmarks` 已实现视频帧采样、猫脸检测适配、单猫筛选、48 点形状校验、低置信度拒识和逐帧结果汇总。检测阈值采用论文中的猫脸置信度 25% 与关键点验证置信度高于 58%；默认采样率为 3 FPS。`LandmarkDetector.detect` 必须返回**关键点验证模型的置信度**，不能用未经校准的检测器输出代替。

使用时需自行提供有权使用的猫脸 YOLOv8 权重，以及与论文 48 点顺序兼容的 ELD/关键点验证实现。关键点适配器应返回相对检测框归一化到 `[0, 1]` 的坐标与独立验证置信度。`YoloCatFaceDetector` 只接受类别 0 名称为 `cat_face` 的本地模型，不会下载通用物体检测权重。可选运行环境需要 OpenCV 和 Ultralytics；这些库及模型的使用许可应在部署前核对。

```python
from petmind.ai.video_landmarks import YoloCatFaceDetector, analyze_video

face_detector = YoloCatFaceDetector("/secure/models/cat-face.pt")
landmark_detector = YourLicensed48PointELDAndVerifier()
sequence = analyze_video("/secure/input/cat.mp4", face_detector, landmark_detector)
# sequence.status 仅为 landmarks_ready 或 unable；不包含疼痛分数。
```

## CatFLW 本地训练

用户提供的 CatFLW 图片和标注可训练一个**已知猫脸框内的 48 点回归器**。`petmind.ai.catflw_training` 对同一文件名家族分组，再固定划分训练、验证和测试集；用验证集选择最佳轮次，只在每次训练最后评估一次测试集，并与训练集平均脸型基线比较。该分组只是文件名近似分组，**尚未验证不同组是否属于同一只猫**。开发中已用同一留出集比较过多版结构，所以它只能作为内部基准，仍需新增完全独立的数据评估。输出的平均归一化点误差以实际整数裁剪框宽、高分别归一化，模型和平均脸基线使用相同坐标系，不能直接当作论文中的 NME 或疼痛识别准确率。

数据集原始图片、标签和训练权重保留在本地，不提交到仓库。CatFLW 官方许可是 [CC BY-NC 4.0](https://github.com/martvelge/CatFLW)；训练权重的使用和分发也应按该数据集许可核对。用独立视觉环境安装 `requirements-vision.txt` 后运行：

```bash
python -m petmind.ai.catflw_training --dataset /path/to/CatFLW --output data/catflw-v1
```

输出为 `catflw_landmarks.pt` 和 `training_report.json`。本地推理可加载权重，再传入 PIL 图片及已知猫脸框：

本地 8 轮空间特征模型的内部基准：最佳第 7 轮；343 张测试图片的平均归一化点误差为 0.0442，训练集平均脸型基线为 0.0930。这不是独立猫级、外部数据或疼痛能力验证，权重不随仓库分发。

```python
from petmind.ai.catflw_inference import CatFLWLandmarks

model = CatFLWLandmarks("data/catflw-v1/catflw_landmarks.pt")
points = model.predict_points(image, (x1, y1, x2, y2))
```

该模型**不会寻找猫脸，也不返回独立的关键点质量置信度**，因此目前不能直接作为 `analyze_video` 的 `LandmarkDetector`，更不能输出 FGS 或疼痛分数。原有网页仍使用单张照片合同与模拟 Provider；视频模块尚未接入其上传/任务 API。后续仍需有授权的猫脸检测模型、独立质量验证、带疼痛标签的视频及独立猫级验证，才能继续完成论文式端到端流程。

## 继续微调与数值检查

训练时仅最后三个骨干模块及回归头参与更新，冻结模块的 BatchNorm 统计量也保持固定。可从空间特征模型继续微调，需使用新的输出目录保留原始权重：

```bash
python -m petmind.ai.catflw_training --dataset /path/to/CatFLW --initial-checkpoint data/catflw-spatial-v2/catflw_landmarks.pt --output data/catflw-finetuned-v3 --epochs 4
```

这会新建优化器，并非恢复原训练进度。原权重首先参与验证集比较（第 0 轮）；后续只有验证误差更低的权重才会被选中。模型结构或输入尺寸不匹配时直接报错。报告包含初始权重 SHA-256、初始验证误差、随机种子和训练参数，便于追溯。

推理会拒绝非有限输出及映射后超出给定猫脸框的关键点，不会静默裁剪或生成替代坐标。这些检查仅验证数值有效性，不能证明图片确实包含猫脸，也不提供可信度或疼痛结论。

2026-10-03 本地继续微调 4 轮，选择第 4 轮：验证误差 0.04427 → 0.04195（下降 5.24%）；343 张内部测试图片误差 0.04424 → 0.04318（下降 2.40%）。分区仍为 1476 / 260 / 343 张，沿用原内部基准，并非外部独立验证。完整参数与权重哈希见 [训练报告](model-reports/catflw-finetuned-v3.json)。新权重保存在本地 `backend/data/catflw-finetuned-v3/catflw_landmarks.pt`，不随代码仓库分发。

## 网页手动画框与关键点预览

启动 API 时使用安装了 `requirements-vision.txt` 的解释器，并设置 `PETMIND_LANDMARK_CHECKPOINT_PATH=data/catflw-finetuned-v3/catflw_landmarks.pt`。框选入口位于“开始观察”的照片下方。页面用鼠标或触摸拖动框选，以照片原始像素坐标提交 `(x1, y1, x2, y2)`；支持反向拖动和重画。后台按 EXIF 显示方向解释坐标。

`POST /api/v1/media/{media_id}/landmarks` 接收 `{"box":[x1,y1,x2,y2]}`，要求当前账户拥有已上传照片、有有效上传分析授权，并通过限流和内容校验。响应含 `image_width`、`image_height`、`box` 与 48 个相对框归一化的 `points`，页面叠加橙色关键点。模型仅加载本地配置权重；未配置或视觉环境缺失时返回 503，页面会说明不可用。

预览不创建健康观察记录，不进入健康趋势，不输出 FGS、质量置信度或疼痛判断。框选、换图及切换猫咪时，已有关键点清除，旧请求结果不能覆盖新选择。上传照片沿用账户媒体存储和删除机制。
