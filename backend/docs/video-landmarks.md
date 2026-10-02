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

当前仓库没有论文训练权重、关键点验证网络权重、疼痛分类器或可授权的训练数据，因此尚不能声称复现论文的端到端模型。原有网页仍使用单张照片合同与模拟 Provider；本模块尚未接入其上传/任务 API。后续需要先取得模型及许可，再补充真实视频媒体处理、独立猫级验证、跨数据集测试与低质量拒识验收，最后才考虑将分类结果接入健康观察流程。
