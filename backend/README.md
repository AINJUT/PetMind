# PetMind Backend

后台实现邮箱账户、游客升级、令牌轮换、会话撤销、猫咪档案、媒体对象、持久化分析任务、首页汇总、历史趋势、反馈、训练授权、限流与删除流程。

## 本地启动

    cd backend
    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    cp .env.example .env
    .venv/bin/uvicorn petmind.main:app --reload

另开终端启动任务进程：

    cd backend
    .venv/bin/python -m petmind.worker

默认使用 SQLite。API 文档为 http://127.0.0.1:8000/docs 。仓库根目录运行 docker compose up --build 可一次启动页面、API、任务进程、PostgreSQL 16 和 MinIO。

## 业务流程

1. 创建游客会话，或通过邮箱注册和登录。
2. 创建猫咪档案。
3. 预留媒体并获得一次性本地上传地址或 S3 预签名地址。
4. 上传后由服务端验证类型、大小和 SHA-256。
5. 创建幂等分析任务，由持久化任务进程消费。
6. 客户端轮询结果、写入反馈，并读取首页汇总、历史和趋势。

除健康检查、能力声明和登录入口外，业务接口要求 Bearer 访问令牌。模型结果回调额外要求 X-Internal-Token。

## AI 接口边界

当前不包含猫脸检测、Landmark、FGS 或疼痛模型。默认预留 Provider 不运行识别算法。开发环境的合约模拟 Provider 只返回固定测试数据，不读取图片，并写入 simulated=true。生产环境禁止启用模拟 Provider。

成功结果必须包含照片质量、五项 FGS、pain_score、风险、可信度、模型版本和数据集版本。低质量结果必须返回 unable，且不允许包含 FGS 或疼痛结论。

## 数据与权限

- 资源按当前 user_id 查询，跨用户访问返回 404。
- 刷新令牌每次使用都会轮换；退出和远程撤销会使会话失效。
- 媒体上传令牌只能使用一次；对象上传后校验大小和哈希。
- 训练授权与单次分析分离，默认关闭；撤回后既有媒体降级为 analysis_only。
- 删除猫咪或账户会级联删除媒体、分析、反馈和会话。
- 登录和分析入口有独立限流。

## 测试

    cd backend
    .venv/bin/pytest -q

测试覆盖账户注册登录、游客升级、令牌轮换、会话撤销、用户隔离、一次性上传令牌、任务处理、幂等任务、低质量拒识、无法判断、反馈、首页汇总、趋势和删除确认。
