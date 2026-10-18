# 多模态看图接入

## 功能与结果

选择 `PETMIND_ANALYSIS_PROVIDER=multimodal` 后，已授权上传的照片通过现有 Worker 调用 Responses API。
整张照片会校正 EXIF 方向、去除元数据、等比例缩至最长边 1600 像素后发送；不使用猫脸裁剪，以保留肩线。
模型返回中文概述、五项可见依据、可选 0–2 分、不可评分原因、建议和限制。
各项不可观察时保存 null；只有五项均可观察时才计算 0–10 的 AI 参考总分。
结果作为 `observation` 保存，与旧的 `fgs`、`pain_score`、`confidence` 独立，不生成疼痛概率。
`observation_summary` 是后端计算字段，包含 total、scorable_count、action。
完整参考总分 ≥4 时显示联系兽医建议，模型的自然语言建议不能取消这条提示。
多模态参考结果不会进入旧的疼痛概率趋势 API，也不与旧模型曲线混画。

## 本机配置

在 `backend/.env` 中设置（真实密钥不要提交到仓库）：

```dotenv
PETMIND_ANALYSIS_PROVIDER=multimodal
PETMIND_MULTIMODAL_API_KEY=填写你自己的API密钥
PETMIND_MULTIMODAL_MODEL=填写账户可用且支持图片与结构化输出的模型ID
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
避免旧 Python/Pydantic 组合在运行时生成 JSON schema 的兼容问题。修改 ObservationReport 时需同步该文件。

`/api/v1/capabilities` 的 `face_analysis.observation.configured` 只表示已填写配置，
不表示密钥有效、模型可用或云端验证通过。未配置时前端禁用分析按钮，API 返回 503。
第一次实际调用时需账户可访问对应服务，并可能产生 API 费用。
自定义地址仅支持兼容 Responses API、图片输入和 strict JSON Schema 的 HTTPS 服务；不承诺支持仅有 Chat Completions 的网关。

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
