# PetMind Backend

后台实现邮箱账户、游客升级、令牌轮换、会话撤销、猫咪档案、媒体对象、持久化分析任务、单次分析授权审计、首页汇总、历史趋势、反馈、Redis 限流与异步对象删除。

## 本地启动

    cd backend
    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    cp .env.example .env
    .venv/bin/alembic -c alembic.ini upgrade head
    .venv/bin/uvicorn petmind.main:app --reload

另开终端启动任务进程：

    cd backend
    .venv/bin/python -m petmind.worker

再启动对象清理进程：

    .venv/bin/python -m petmind.cleanup

默认使用 SQLite。API 文档为 http://127.0.0.1:8000/docs 。仓库根目录运行 `docker compose up --build` 可启动页面、API、迁移、两个 Worker、PostgreSQL 16、Redis 7 和 MinIO。

## 业务流程

1. 创建游客会话，或通过邮箱注册和登录。
2. 创建猫咪档案。
3. 预留媒体并获得一次性本地上传地址或 S3 预签名地址。
4. 上传后由服务端验证声明类型、实际可解码格式、像素上限、大小和 SHA-256；对象存储也读取实际内容核验。
5. 创建幂等分析任务，由持久化任务进程消费。
6. 客户端轮询结果、写入反馈，并读取首页汇总、历史和趋势。

除健康检查、能力声明和登录入口外，业务接口要求 Bearer 访问令牌。Provider 回调要求 Provider ID、Key ID、时间戳、Delivery ID 和 HMAC-SHA256 签名。Provider 接收任务时必须将 `analysis_id` 作为幂等键；HTTP 适配器同时发送 `Idempotency-Key`。轮换密钥时在 `PETMIND_PROVIDER_CALLBACK_KEYS` 同时配置 current 与 previous，确认旧任务清空后再移除 previous。

Worker 持续扫描回调等待任务。`PETMIND_PROVIDER_RESULT_TIMEOUT_SECONDS` 默认 300 秒，从 Provider 接收任务时开始计时；已有缺少开始时间的任务以创建时间计时。超时后任务变为 `failed`，错误码为 `provider_timeout`，不会自动重复提交已接收的任务。迟到回调返回 409，已完成结果不受超时扫描影响。需要保持 Worker 运行才能执行超时回收。

## AI 接口边界

当前已支持手动猫脸框内的真实 48 点关键点预览；观察主流程尚未接入自动猫脸检测、FGS 或疼痛模型。已新增论文启发的视频猫脸/48 点关键点处理组件及质量门控，并可用 CatFLW 在本地训练已知猫脸框内的关键点模型；使用方法与尚未满足的模型条件见 [视频关键点开发说明](docs/video-landmarks.md)。默认预留 Provider 不运行识别算法。开发环境的合约模拟 Provider 只返回固定测试数据，不读取图片，并写入 simulated=true。生产环境禁止启用模拟 Provider。

成功结果必须包含照片质量、五项 FGS、pain_score、风险、可信度、模型版本和数据集版本。低质量结果必须返回 unable，且不允许包含 FGS 或疼痛结论。任一质量检查失败也不能成功返回评分；非模拟合格结果额外输出 `fgs_summary`，提供五项合计、标准化分数与联系兽医提示，详见 [健康观察评分说明](docs/health-scoring.md)。

## 数据与权限

- 资源按当前 user_id 查询，跨用户访问返回 404。
- 刷新令牌每次使用都会轮换；退出和远程撤销会使会话失效。
- 媒体上传令牌只能使用一次；对象上传后校验大小和哈希。
- 每次媒体预约必须记录政策版本和授权来源；训练授权与单次分析授权相互独立。
- 删除媒体、猫咪或账户时先持久化对象清理任务；存储故障会重试，不会遗失对象键。
- 登录和分析入口使用 Redis 共享限流；Redis 故障时写入口返回 503。
- `/api/v1/health/live` 检查进程，`/api/v1/health/ready` 检查数据库、Redis 和存储。`/internal/v1/workers` 与 `/internal/v1/metrics` 需要内部令牌。

对象孤儿扫描只报告、不删除：

    .venv/bin/python -m petmind.orphan_scan

## 测试

    cd backend
    .venv/bin/pytest -q
    node --check ../app.js
    node --check ../api-client.js
    docker compose -f ../docker-compose.yml config -q
    git diff --check

测试覆盖账户注册登录、游客升级、令牌轮换、会话撤销、用户隔离、一次性上传令牌、任务处理、幂等任务、低质量拒识、无法判断、反馈、首页汇总、趋势和删除确认。

## 多模态日常观察

已支持通过 Responses API 接入看图服务，输出逐项依据和可选参考分。配置方法见 [多模态观察接入](docs/multimodal-observation.md)。升级前先运行 Alembic，实际云端调用需要自行配置 API 密钥及支持图片和结构化输出的模型。
