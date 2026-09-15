# PetMind Backend

后台数据层实现了游客会话、猫咪档案、媒体元数据、分析任务、FGS 结果、历史趋势、用户反馈、训练授权与删除流程。当前版本不包含猫脸检测、Landmark、FGS 或疼痛模型。

## 本地启动

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env
.venv/bin/uvicorn petmind.main:app --reload
```

默认使用 `sqlite:///./petmind.db`。启动后访问：

- API 文档：http://127.0.0.1:8000/docs
- 健康检查：http://127.0.0.1:8000/api/v1/health
- 能力声明：http://127.0.0.1:8000/api/v1/capabilities

也可在仓库根目录执行 `docker compose up --build`，使用 PostgreSQL 16。

## 业务流程

1. `POST /api/v1/sessions/guest` 获取游客令牌。
2. `POST /api/v1/cats` 创建猫咪档案。
3. `POST /api/v1/media/reservations` 预留图片元数据；对象存储上传 URL 当前明确为空。
4. 对象存储适配器确认上传后，使用内部令牌调用 `POST /internal/v1/media/{media_id}/complete`。客户端不能自行将媒体标记为已上传。
5. `POST /api/v1/analyses` 创建幂等分析任务。当前任务停在 `awaiting_provider`。
6. 未来 AI 服务按 `POST /internal/v1/analyses/{analysis_id}/result` 契约回传结果。
7. 客户端读取历史/趋势，并通过 `PUT /api/v1/analyses/{analysis_id}/feedback` 保存反馈。

除游客会话、健康检查和能力声明外，业务接口都要求：

```http
Authorization: Bearer <access_token>
```

内部模型回调要求：

```http
X-Internal-Token: <PETMIND_INTERNAL_API_TOKEN>
```

## 已冻结的 AI 接口边界

`petmind.ai.AnalysisProvider` 只接收 `analysis_id` 与对象存储键，返回供应方任务标识。默认 `ReservedAnalysisProvider` 不运行任何识别算法，也不生成模拟医学结果。

模型回调支持三种终态：

- `succeeded`：照片质量分必须不低于 60，并同时提供五项 FGS、`pain_score`、风险、可信度、模型版本和数据集版本。
- `unable`：不允许提供 FGS 或疼痛结论，必须提供失败原因。
- `failed`：不允许提供 FGS 或疼痛结论，必须提供技术失败原因。

风险阈值不在后台硬编码，未来由经过验证与校准的模型版本负责输出。后台只执行结果形态、质量门控、版本追踪和数据归属校验。

## 数据与隐私边界

- 所有猫咪、媒体和分析记录都按当前 `user_id` 查询，跨用户访问返回 404。
- 媒体默认 `analysis_only`；选择 `training_opt_in` 前必须已有用户授权。撤回授权会把该用户既有媒体降级为 `analysis_only`。
- 删除猫咪会级联删除其媒体、分析结果和反馈。
- 删除账户要求显式请求头 `X-Confirm-Delete: DELETE`，并级联删除账户数据。
- 图片二进制不写入数据库；当前只保存对象键、类型、大小和哈希。

## 测试

```bash
cd backend
.venv/bin/pytest -q
```

测试覆盖用户隔离、幂等任务、完整结果回调、低质量拒识、无法判断不输出评分、反馈、趋势和删除确认。
