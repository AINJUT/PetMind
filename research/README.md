# 真实 FGS 标注与研究训练

当前 CatFLW 没有五项 FGS 标签。该模块接受真实观察者的标注，不从关键点生成伪标签。网页导出的 JSON 包含 `annotations` 数组；只有同时存在关键点预测和人工观察时才生成可训练记录。预测点位须复核，身份编号须对应真实独立猫。

每条标注包含 `schema_version: petmind.fgs.annotation.v1`、`cat_id`、稳定的原图 `image_id`、`rater_id`、`bbox`、48 个 `keypoints`、`keypoint_source: model|reviewed`、`model_version`，以及五项 `action_units`。键为 `ear/eye/muzzle/whisker/head`，每项为 `{score:0|1|2|null, reason:...}`；null 必须有原因。框和点使用浏览器显示方向下的原图像素坐标。

多标注者原始标签保留，训练目标取每张图每项可用评分的均值。缺失值屏蔽；同一图像同一标注者标签冲突时拒绝导入，不静默覆盖。必须有至少 10 只猫才开启探索性训练（程序门槛，不等于临床有效样本量），按猫个体固定 80/20 划分。每项至少三个训练猫且存在测试标签。

```sh
.venv/bin/python -m research.pain_training --annotations exports/*.json --validate-only
.venv/bin/python -m research.pain_training --annotations exports/*.json --out artifacts/pain-research
```

输出五个随机森林回归器、原始标签、标注分歧、猫个体划分和各项 MAE/猫平均 MAE/平均分基线。此模块不预测“是否可评分”，不提供可信临床疼痛概率。研究权重不会被网页自动加载；上线自动评分仍需独立临床验证、可评分性模型、足够数据和明确发布评审。

获得真实标注并训练后，可对关键点 JSON 做离线研究推理：

```sh
.venv/bin/python -m research.predict --model artifacts/pain-research/pain_research.joblib --landmarks artifacts/prediction.json
```

输出连续的五项人工评分预测及 `research_only` 标识，不给出临床疼痛概率。仅加载自己生成的可信本地 joblib 权重。目前没有真实标签，因此项目没有已训练的疼痛权重；测试中的人工构造数据仅验证软件，不是模型表现证据。
