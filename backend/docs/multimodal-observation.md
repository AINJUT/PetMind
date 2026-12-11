# 多模态看图接入

## 功能与结果

选择 `PETMIND_ANALYSIS_PROVIDER=multimodal` 后，已授权上传的照片通过现有 Worker 调用 Responses API。
整张照片会校正 EXIF 方向、去除元数据、等比例缩至最长边 1600 像素后发送；不使用猫脸裁剪，以保留肩线。
模型返回中文概述、五项可见依据、可选 0–2 分、不可评分原因、建议和限制。
各项不可观察时保存 null；至少四项可评分时汇总，分母为有效项数乘2（例如0/8），少于四项不汇总。缺失项不计零。
结果作为 `observation` 保存，与旧的 `fgs`、`pain_score`、`confidence` 独立，不生成疼痛概率。
`observation_summary` 是后端计算字段，包含 total、scorable_count、action。
模型参考比值 ≥0.4 时显示咨询兽医提示（未验证的辅助提示，不是模型的临床判断阈值），模型的自然语言建议不能取消这条提示。
多模态参考结果不会进入旧的疼痛概率趋势 API，也不与旧模型曲线混画。

## 本机配置

在 `backend/.env` 中设置（真实密钥不要提交到仓库）：

```dotenv
PETMIND_ANALYSIS_PROVIDER=multimodal
PETMIND_OPENAI_API_KEY=填写你的OpenAI项目API密钥
PETMIND_MULTIMODAL_API_FORMAT=responses
PETMIND_MULTIMODAL_MODEL=gpt-6.2-sol
PETMIND_MULTIMODAL_BASE_URL=https://api.openai.com/v1
PETMIND_MULTIMODAL_TIMEOUT_SECONDS=60
PETMIND_PROCESSING_TIMEOUT_SECONDS=120
```

后台和 Worker 必须使用同一份配置。迁移数据库后重启两个进程：

```sh
cd backend
.venv-vision/bin/python -m alembic upgrade head
.venv-vision/bin/python -m uvicorn petmind.main:app --host 127.0.0.1 --port 8000
# 在另一个终端、同一 backend 目录：
.venv-vision/bin/python -m petmind.worker
```

不使用关键点模型时也可用 `.venv`。Responses 请求 schema 已保存为 `petmind/ai/observation.schema.json`，
避免旧 Python/Pydantic 组合在运行时生成 JSON schema 的兼容问题。修改 VisionObservationResponse 时需同步该文件。

`/api/v1/capabilities` 的 `face_analysis.observation.configured` 只表示已填写配置，
不表示密钥有效、模型可用或云端验证通过。未配置时前端禁用分析按钮，API 返回 503。
第一次实际调用时需账户可访问对应服务，并可能产生 API 费用。
默认使用 Responses 协议。设置 PETMIND_MULTIMODAL_API_FORMAT=chat_completions 可接入支持图片与JSON模式的 Chat Completions HTTPS 服务，两者共用同一服务端严格校验与任务链路。

## 授权、失败与重试

网页对外部图片处理单独说明，上传授权保存 `vision-external-v1`。
缺少该版本授权的旧照片/旧任务不会自动发送给多模态服务；重新上传并授权后分析。
API 密钥不会进入前端或结果；请求使用 `store=false`，但这不等同于服务商的零保留承诺。
鉴权失败、拒绝、截断、非法结果不伪造观察结论。网络超时、429/5xx 采用现有次数上限重试；
重试可能产生重复 API 费用，不承诺云端请求恰好一次。
结果写回要求任务仍处于当前 Worker 的处理租约内，取消、删除或替代租约不会被迟到结果覆盖。

## 验证范围

自动测试使用模拟 HTTP 响应，覆盖图片请求结构、部分观察、缺失原因、错误处理、授权、租约、API读回和前端转义。
未配置真实密钥时，不宣称已完成真实模型联调或评分准确性验证。

官方接口文档：
- https://developers.openai.com/api/docs/guides/images-vision
- https://developers.openai.com/api/docs/guides/structured-outputs

## 自动猫脸检测和关键点定位（2026-10-24）

上传页取消手动画框。用户确认照片授权并开始观察后，同一次远程看图请求同时返回
`face_detection.boxes`（0–1000 归一化坐标，包含双耳至下巴）。框选由多模态模型估计，非独立验证过的目标检测器。
后端校验框的范围和正面积，再在 EXIF 校正后的原图上换算像素位置，自动调用已配置的本地 48 点模型。
完整照片仍用于表情观察和头肩关系评估，不用裁剪脸图代替全图。

没有清晰猫脸或存在多个猫脸时，不选取任意一只，结果提示重新拍摄单只猫，保留无法判断。
关键点模型不可用、猫脸太小或定位失败时只显示自动猫脸位置和明确原因，不编造关键点。
模型返回的观察报告与后台生成的 `localization` 分开校验；远程服务不能提交本地关键点。
坐标与关键点随 observation JSON 存储，无需额外数据库迁移。旧历史记录仍可读取，不补造坐标。
`GET /api/v1/media/{id}/image` 仅向照片所属账户提供图片，返回 `Cache-Control: no-store`；
结果画布只读，不提供人工调框操作。图片读取失败不会隐藏已保存的观察结果。

新版远程输出 schema 为 `VisionObservationResponse`，协议版本 `owner-observation-v3`。
修改该类型时用 Python 3.12 更新 `petmind/ai/observation.schema.json`，不要将后台 localization 字段加入远程 schema。

## dev P0 统一（2026-11-01）

主应用继续使用账户、猫咪档案、上传授权、任务Worker与数据库记录。本地研究页保留为辅助研究工具，不将其localStorage记录冒充后台历史。人工评分独立，模型导出不生成训练标注。

DeepSeek配置见 `backend/.env.example` 的注释示例。服务地址只接受HTTPS，密钥保持后台配置。不要仅为使用同名接口就把密钥发送到不同网关。官方协议参考：https://api-docs.deepseek.com/guides/vision/ 。

新模型响应必须包含 `awake_state` 和 `head_context_visible`。睡眠/不确定清醒状态时照片不可评分、所有项null；缺少头颈肩线参照时头部评分null。旧历史允许缺少新增字段，不补造旧模型观察。

`GET /api/v1/analyses/{id}/export` 只允许所属账户导出已完成且非模拟的模型观察，包含原图SHA256、模型、请求号、协议及计算汇总。未完成或模拟记录返回409，跨账户返回404。结果页可复制JSON及下载，不把模型分数自动当人工参考。

本地与后台共同使用“至少4项、有效分母”规则。旧的FGS/疼痛概率协议与演示记录保持独立，不修改为新模型结果，也不混入原趋势。
