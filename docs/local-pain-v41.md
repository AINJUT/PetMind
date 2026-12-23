# PetMind 本地照片分析

从仓库根目录运行，建议 Python 3.12。API 和 Worker 需要使用同一环境和配置。

```sh
python3.12 -m venv backend/.venv-vision
backend/.venv-vision/bin/python -m pip install -r backend/requirements-vision.txt
./start-dev.sh
```

单图验证可用 `backend/.venv-vision/bin/python -m research.v41_predict 猫咪.jpg --mode recall80 --points`。

## 版本选择

设置环境变量 `PETMIND_LOCAL_PAIN_MODEL` 后重启 API 和 Worker。外部模型保持禁用。

| 取值 | 行为 |
| --- | --- |
| auto（默认） | 优先加载 models/pain-v4-1，仅在缺件或加载、推理发生技术异常且 V2 权重齐备时回退 |
| v41 | 只运行 V4.1 高召回版 |
| v2 | 强制使用原本地 V2 |

V2 继续使用以下本地文件，未附在 Git 仓库中。新克隆缺少这些文件时仍可直接使用 V4.1。

- `artifacts/catflw/ssd-detector/selected-gated.pt`
- `artifacts/pain-coco-v2/convnext_small_single.pt`
- `artifacts/pain-coco-v2/efficientnet_v2_s_single.pt`

未找到脸或检测到多张脸时提示重拍，不切换版本。两套权重都缺失时拒绝提交分析。能力接口提供首选可用模型，结果的 model_version 记录实际执行版本。新旧历史记录均使用本地结果卡。

V4.1 保持冻结的 recall80 判定及 48 点预测。接口把有符号分数差转换为 0.5 + 0.5 × tanh(分数差)，判定分界为 0.5。标签直接采用冻结模型输出。分数不能解释为疼痛概率，无 FGS 分项。

409 张历史照片上共 411 个标注，检出 45/53 个疼痛标注，误报 65 个，判对 330/411。与 V4 高召回版相比，原图少 1 个误报。亮度降至 70% 或水平镜像时各多漏 1 个。未验证新个体泛化能力，不能用作诊断。
