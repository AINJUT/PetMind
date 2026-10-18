# 面部关键点与健康观察评分

## 本轮能力

CatFLW 本地模型从用户提供的猫脸框预测 48 个关键点。训练加入幅度可配置的框边扰动，目标关键点随裁剪坐标重新计算；保留全部已标注关键点，避免左右翻转导致索引错位。推理检查输出形状及数值有效性。

这仍是已知猫脸框内的定位模型，不是自动猫脸检测器，也不是 FGS 或疼痛分类器。坐标、图像清晰度和几何稳定性不能代替经过验证的疼痛标签。

## 评分契约

`AnalysisOut.fgs_summary` 为新增的只读字段，不需要数据库迁移：

```json
{"total":4,"max_score":10,"normalized_score":"0.4","action":"contact_vet","source":"provider_fgs","rule_version":"fgs-five-units-v1","interpretation":"面部疼痛观察评分达到联系兽医的参考阈值，请咨询兽医；不是整体健康评分。"}
```

- 五项 FGS 必须是 0、1、2 的整数，拒绝布尔值、字符串及小数；缺失项不填零。
- 合计为五项之和，标准化值为合计除以 10。根据 [FGS 官方使用说明](https://www.felinegrimacescale.com/practice-your-skills)，合计 **≥4/10** 时提示联系兽医。低于阈值不能排除疼痛或其他健康异常。
- 本字段仅对成功、非模拟、质量分 ≥60 且九项质量检查全部明确通过的记录生成。其他记录返回 null；历史不合格结果不补算摘要。60 是项目已有工程门槛，不是本轮验证的临床阈值。
- 任何质量检查失败的 Provider 成功回调均返回 422，不写入评分；Provider 应改报 `unable`，带具体失败原因，不携带疼痛/FGS 结论。
- 原有 `pain_score` 与 `risk_level` 是 Provider 自身输出，**不与 FGS 强行等同**。前端展示五项合计和解释，并在达到 FGS 阈值时突出联系兽医提示。并未声称模型置信度已校准。
- 演示 Provider 的固定数据仍不展示健康分数、不进入趋势。关键点预览也不生成健康评分。

## 尚需的数据

当前 CatFLW 标签提供猫脸框和 48 点位置，不包含真实疼痛监督信号。所参考的 [视频疼痛识别论文](https://www.nature.com/articles/s41598-024-78406-2) 使用另外的疼痛标注视频，其 Data availability 要求向作者申请数据。训练真实评分模型还需取得带猫身份、采集场景、观察时间与兽医 FGS 或疼痛标签的数据，并完成按猫隔离的外部验证、质量拒识及置信度校准。当前接口规则不能充当这项验证。

## 可复现验证

```sh
# backend 目录；保留旧权重，使用新输出目录
.venv-vision/bin/python -m petmind.ai.catflw_training \
  --dataset '/path/to/CatFLW dataset' --output data/catflw-crop-v4 \
  --initial-checkpoint data/catflw-finetuned-v3/catflw_landmarks.pt \
  --epochs 4 --crop-jitter 0.1

.venv-vision/bin/python -m petmind.ai.catflw_evaluation \
  --dataset '/path/to/CatFLW dataset' \
  --baseline data/catflw-finetuned-v3/catflw_landmarks.pt \
  --candidate data/catflw-crop-v4/catflw_landmarks.pt \
  --output data/catflw-crop-v4/crop-validation.json
```

评估固定使用验证集和随机种子，对原始框、扰动框分别计算平均误差、P90 与文件族平均误差；统一以原始框归一化，避免放大输入框人为降低误差。文件族划分不等于独立猫身份划分。这些指标不是论文 NME、疼痛识别准确率或临床验证。

## 本地评估记录（2026-10-04）

详见 [v4 训练及扰动评估报告](model-reports/catflw-crop-v4.json)。原始四轮任务在生成报告前中断，保存的最佳权重来自第 3 轮；随后在新目录 `data/catflw-crop-v4-final` 追加一轮（新优化器），验证结果未改善，自动保留第 3 轮权重。报告明确记录这一过程，未将追加训练记为性能提升。

| 内部指标 | v3 | v4 |
|---|---:|---:|
| 验证集原始框平均误差（260 张） | 0.04195 | 0.04040 |
| 验证集 10% 框边扰动平均误差 | 0.04846 | 0.04373 |
| 验证集扰动 P90 误差 | 0.07338 | 0.06653 |
| 已用于迭代开发的内部测试集误差（343 张） | 0.04318 | 0.04093 |

扰动会保留所有已标注关键点，尚不能代表切掉耳朵、眼睛或多猫等任意错误框选。本地预览配置已指向 `data/catflw-crop-v4-final/catflw_landmarks.pt`；旧权重保留。权重与原始数据未纳入 Git，只提交代码和评估报告。


## 面向主人的观察展示（2026-10-18）

结果页以日常观察参考呈现，不将 Provider 的 confidence 展示为可信度百分比。
直接展示已有 explanation，并做 HTML 转义；没有解释时明确提示未提供，不能从分数反向编造照片特征。
完整 FGS 参考分和逐项分数仅在后端提供通过质量检查的 fgs_summary 且五项分数有效时展示。
缺少有效总分时显示无法判断和具体重拍提示，不将缺失数据显示为 0。演示结果和未完成任务继续使用独立展示。

Provider v1 仍要求完整五项 FGS。新增多模态模式使用独立的 observation 结构支持部分项目，
不会改变 v1 的评分含义。配置和验证边界见 [多模态接入说明](multimodal-observation.md)。
