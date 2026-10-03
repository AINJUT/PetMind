# PetMind 猫咪健康观察助手

根据《AI猫咪疼痛健康观察助手 PRD V1.0》开发。目前包含接入真实后台接口的可交互页面，以及 FastAPI、任务进程、PostgreSQL 和对象存储组成的 P0 运行闭环。

## 启动

在仓库根目录运行 docker compose up --build，访问 http://127.0.0.1:5173 。API 文档位于 http://127.0.0.1:8000/docs 。

体验路径：游客会话或邮箱登录 → 创建猫咪档案 → 上传照片 → 排队处理 → 观察结果 → 填写反馈 → 历史与趋势。

已支持邮箱注册登录、游客数据升级、访问与刷新令牌、会话撤销、多猫档案新增与切换、上传校验、单次分析授权审计、租约任务、Provider 签名回调、Redis 共享限流、异步对象清理、运行状态、记录删除、历史与趋势、独立训练授权和账户数据删除。详细接口和单独启动方法见 [后台说明](backend/README.md)。

## 当前边界

开发环境使用明确标记的“合约模拟 Provider”验证完整流程。它不读取照片内容，也不执行猫脸检测、Landmark、FGS 或疼痛识别；真实面部识别只保留 Provider 接口。模拟结果在页面仅作为演示记录展示，不进入健康趋势，也不能用于健康判断。生产环境会拒绝启用模拟 Provider 和默认内部令牌。

运行测试：

    cd backend
    .venv/bin/pytest -q

数据库结构由 Alembic 管理。首次启动和升级均先运行 `cd backend && .venv/bin/alembic -c alembic.ini upgrade head`。

已提供手动画猫脸框和本地 48 点关键点预览。进入“开始观察”上传照片，在照片上拖动画框，确认上传分析授权后点击“定位 48 个关键点”。后台需使用视觉运行环境，并配置 `PETMIND_LANDMARK_CHECKPOINT_PATH`；详见 [模型说明](backend/docs/video-landmarks.md)。此预览不产生健康评分或健康观察记录。
