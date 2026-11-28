# PetMind 猫咪健康观察 MVP

在项目目录运行 `scripts/cat-preview`，打开 http://127.0.0.1:8771 。视觉 Python 环境和 SSD 权重默认使用本机 PetMind 主项目，可用 `PETMIND_MAIN_PROJECT` 和 `PETMIND_VISION_PYTHON` 指定路径。启动脚本使用本工作树训练的多尺度分类器。

在「开始观察」选择 JPG、PNG、WebP 或 HEIC（macOS）照片。本机服务自动检测猫脸并分类。每张检测到的猫脸分别显示结果，找不到猫脸或脸部照片质量不足时提示重新拍摄。多猫照片标出对应结果，并提示换用单猫照片再保存。可保存结果和反馈，并在历史记录中查看、筛选或删除。

本机服务仅监听回环地址。照片用于当次推理，观察结果保存在当前浏览器。旧版预置记录保留在历史中并标记为演示数据。趋势按所选时段汇总真实观察结果。真实分析显示二分类结果，供健康观察参考。

## 验收

启动本地服务后，用 Node.js 22+ 和本机 Chrome 跑浏览器回归。传入一张可判读的单猫照片和一张能检出多个猫脸的照片。可用 `PETMIND_TEST_URL` 指定测试服务地址，用 `PETMIND_CHROME` 指定 Chrome 路径。

```sh
node tests/browser-observation.mjs /path/to/single-cat.jpg /path/to/multi-cat.jpg
```

用启动服务的 Python 环境运行照片质量分流测试。

```sh
python -m unittest discover -s tests -p test_photo_observation.py
```

## 独立照片验证

准备独立猫照及评估清单，每张照片包含一个评分目标。CSV 字段为 `image,box,label,cat_id`。图像路径相对于独立照片目录，框使用经 EXIF 旋转后的原图像素坐标 `[左,上,右,下]`，标签为 `pain` 或 `no_pain`。同一只猫的多张照片使用同一个匿名编号。参考标签应来自与照片时间对应的专业评分。

用视觉 Python 环境运行下列命令，并把 PetMind 主项目目录加入 `PYTHONPATH`。

```sh
python research/coco-v1/evaluate_observation.py \
  INDEPENDENT_IMAGE_DIR LABELS_CSV DEVELOPMENT_COCO_DIR \
  CLASSIFIER_WEIGHTS SSD_WEIGHTS LANDMARK_WEIGHTS REPORT_JSON
```

报告记录正确分类、错误分类、定位失败和质量拒判。所有样本均计入各类别召回率的分母。报告同时给出按照片和按猫个体等权计算的指标。脚本检查独立照片是否与开发集重复或近重复。评估名单及猫个体来源仍需由数据提供方确认。

## 微信小程序

在微信开发者工具中导入仓库根目录，工具会按 project.config.json 加载 miniprogram。游客模式可在模拟器中调试。启动识别服务：

```sh
./scripts/cat-preview
```

本机模拟器使用 miniprogram/config.js 中的 http://127.0.0.1:8771。仅在本地调试时，在开发者工具的本地设置中关闭合法域名校验。手机的 127.0.0.1 指向手机自身。真机联调和发布需要在 config.js 配置手机可访问的 HTTPS 服务地址，将其添加到对应小程序的 request 合法域名，并将 project.config.json 的游客 AppID 替换为该小程序的 AppID。识别服务可通过反向代理转发 POST /predict，保留二进制请求体。按实际照片处理方式填写小程序隐私保护指引，完成真机预览后再提交审核。

运行原生页面交互回归：

```sh
node --test tests/wechat-observation.cjs
```
