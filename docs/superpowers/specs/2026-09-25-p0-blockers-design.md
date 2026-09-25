# PetMind P0 阻断项收口设计

## 目标与边界

在不实现猫脸检测、Landmark、FGS 或疼痛识别算法的前提下，将 P0 工程能力收口到可安全接入模型服务、可升级、可恢复、可审计和可验证的状态。

完成后，API 必须异步创建持久化任务；Worker 负责 Provider 调度与失败恢复；输入和结果使用版本化契约；回调具备身份验证和防重放；数据库使用 Alembic；单次分析授权可审计；删除业务数据后对象存储最终一致；多实例共享限流；健康检查覆盖关键依赖。开发模拟器不读取图片且不能在生产启用。

本次不实现真实视觉模型、医学阈值、模型校准、临床验证、多猫交互、个体 Baseline、视频分析或标注后台。

## 总体架构

浏览器调用 FastAPI 创建媒体和分析。FastAPI 在 PostgreSQL 中写入业务记录、授权凭证和持久化任务，不同步调用 Provider。Analysis Worker 领取带租约的任务并调度 HTTP Provider。Provider 读取短时效图片地址并回调签名结果。Cleanup Worker 负责 MinIO 或 S3 删除。Redis 保存跨实例限流状态。

组件关系：

    Browser -> FastAPI -> PostgreSQL
                         -> analysis_jobs
                         -> provider_deliveries
                         -> analysis_consents
                         -> storage_deletion_jobs
            -> Redis
    Analysis Worker -> HTTP Provider
    HTTP Provider -> signed callback
    Cleanup Worker -> MinIO / S3

## 分析状态机

状态包括 queued、dispatching、awaiting_provider、processing、succeeded、unable、failed 和 cancelled。

- queued：等待 Worker。
- dispatching：Worker 已获得租约并正在调用 Provider。
- awaiting_provider：Provider 已接受，等待回调。
- processing：Provider 明确报告处理中，为兼容现有记录保留。
- succeeded：有效质量、FGS、风险和可信度结果。
- unable：输入不足以可靠判断，禁止疼痛结论。
- failed：技术失败或重试耗尽。
- cancelled：用户删除或系统取消未结束任务。

领取任务时写入 lease_owner 和 lease_expires_at。Worker 只能更新自己持有的租约。租约超时后任务重新进入 queued，超过最大尝试次数后进入 failed。

Provider 网络超时、429 和 5xx 使用指数退避；认证失败、契约错误和其他不可重试 4xx 进入 failed。所有外部 Provider 调用由 Worker 执行，API 请求线程不访问 Provider。

## Provider 输入契约

provider-input-v1 包含 contract_version、analysis_id、provider、媒体 ID、类型、大小、SHA-256、短时效下载信息、result_contract 和 callback_url。

不向 Provider 暴露邮箱、猫咪名称、疾病历史等推理无关数据。S3 使用五分钟预签名 GET 地址；本地开发存储使用短时效下载令牌，禁止把全局内部令牌返回给 Provider。

## Provider 结果契约

provider-result-v1 的通用字段包括 contract_version、status、quality_score、quality_checks、explanation、failure_code、model_version、dataset_version、provider_trace_id 和 inference_ms。

成功结果必须额外包含 pain_score、risk_level、confidence 和五项 FGS 分数。

quality_checks 使用固定字段：face_present、face_angle_ok、blur_ok、brightness_ok、occlusion_ok、eyes_visible、ears_visible、muzzle_visible 和 in_distribution。

质量分低于 60 时只能返回 unable。unable 和 failed 均不得包含 FGS 或疼痛结论。应用后台不推导医学阈值。

## 回调安全与幂等

Provider 回调必须提供 X-Provider-Id、X-Provider-Key-Id、X-Provider-Timestamp、X-Provider-Delivery 和 X-Provider-Signature。

签名计算为 HMAC-SHA256(secret, timestamp + 点号 + delivery_id + 点号 + raw_body)，响应头值使用 v1=十六进制摘要。

服务端依次验证 Provider 归属、Key ID 状态、五分钟时间窗、HMAC、投递 ID 和请求体摘要。相同投递 ID 和相同请求体重复到达时返回现有结果；相同投递 ID 携带不同请求体返回 409；终态任务拒绝新的不同投递。

开发环境旧内部令牌回调会被移除。模拟 Provider 通过内部函数提交结果，不走弱化网络回调。Provider 密钥从环境变量加载，支持当前和上一 Key ID 的轮换窗口，且不得写入数据库、日志、响应或前端。

## 数据库迁移

引入 Alembic：

1. 基线迁移覆盖当前已推送的数据模型。
2. P0 增量迁移新增任务租约、Provider 投递、分析授权、存储删除任务、Worker 心跳和模型元数据。

应用和 Worker 启动不再调用 create_all。容器启动先执行 alembic upgrade head，成功后才启动服务。迁移测试覆盖空库升级、基线升级以及降级后再次升级。SQLite 用于本地测试，PostgreSQL 是部署目标。

## 单次分析授权

新增 analysis_consents，与媒体和分析任务关联，保存 user_id、cat_id、media_id、analysis_id、purpose、policy_version、granted_at、revoked_at 和 source。

创建媒体预留时客户端提交当前授权版本和明确同意。服务端创建授权凭证后才返回上传地址。创建分析时验证授权有效且用户、猫咪和媒体一致。训练授权继续独立管理，不能由单次授权推导。

## 对象存储删除一致性

账户、猫咪和媒体删除在同一数据库事务中收集对象键并创建 storage_deletion_jobs，然后删除或软删除业务记录。Cleanup Worker 删除对象；对象已不存在视为成功；网络错误指数退避；超过上限进入死信并保留对象键和错误码。

提供管理员孤儿扫描命令，对比数据库媒体与对象存储键。默认只报告，不自动删除。

## 分布式限流

Redis 使用原子操作实现固定窗口限流：

- 登录和注册：IP 加规范化邮箱。
- 游客会话：IP。
- 创建分析：用户 ID。
- Provider 回调：Provider ID。

Redis 不可用时，登录、注册、Provider 回调和分析创建返回 503；已登录用户读取不受影响。429 响应包含 Retry-After。

## 健康检查和可观测性

- /api/v1/health/live 只检查 API 进程。
- /api/v1/health/ready 检查数据库、Redis和对象存储。
- /internal/v1/workers 使用内部认证返回 Worker 心跳和积压数量。

结构化日志包含 request_id、analysis_id、provider_job_id 和 provider_trace_id，不记录令牌、密钥、预签名 URL或图片内容。

指标至少覆盖任务状态数量、队列等待、Provider 延迟和错误率、回调验证失败、端到端耗时、存储删除积压和死信。

## 前端行为

生产环境移除模拟场景选择器；开发环境根据能力接口决定是否显示。媒体预留提交授权版本。页面展示上传、排队、等待 Provider、失败和超时状态。unable 根据稳定错误码展示可执行的重拍提示。

稳定错误码至少包括 face_not_present、face_angle_invalid、image_blurry、brightness_invalid、face_occluded、eyes_not_visible、ears_not_visible、muzzle_not_visible、landmark_confidence_low、model_confidence_low、out_of_distribution、provider_timeout、provider_auth_failed、provider_contract_invalid、provider_unavailable、retry_exhausted 和 storage_unavailable。

## 验收标准

1. API 创建分析时不执行外部网络调用。
2. Worker 能在 Provider 暂时失败后重试，并在重启后继续。
3. 两个 Worker 不会同时成功领取同一任务。
4. 伪造签名、过期签名、未知 Key ID 和错误 Provider 均被拒绝。
5. 相同投递重复回调幂等，篡改重放返回 409。
6. 质量分低于 60 不能产生成功或疼痛结论。
7. unable 不保存 FGS 或疼痛分数。
8. 未授权媒体不能创建分析。
9. 删除账户或猫咪后，对象存储删除任务最终完成。
10. Redis 限流在两个 API 实例间共享计数。
11. Alembic 能从空库和基线版本升级。
12. PostgreSQL、MinIO、Redis 和模拟 Provider 集成测试通过。
13. 浏览器可完成游客建档、授权、上传、排队、结果、反馈、历史和删除闭环。
14. 生产配置无法启用模拟 Provider 或默认密钥。

## 兼容与发布

保留现有公开用户 API 路径，新增字段保持向后兼容。Provider 内部接口依赖契约版本，不承诺未版本化字段兼容。

发布顺序为数据库迁移、Redis、Cleanup Worker、Analysis Worker、API、前端。切换真实 Provider 前必须通过契约测试；未通过时保持 reserved。任何发布说明都不得声称已具备真实疼痛识别能力。
