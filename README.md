> 本地主应用默认使用 [V4.1 高召回版](docs/local-pain-v41.md)，随仓库提供推理权重。V2 可在本地回退。

> 2026-11-01 已冻结 [私邀试用 MVP v1.0](docs/superpowers/specs/2026-11-01-petmind-private-pilot-design.md)，开发与验收按 [实施清单](docs/superpowers/plans/2026-11-01-petmind-private-pilot.md) 推进。该文档描述目标，不代表所有控制功能已经完成。

> 核心 MVP、唯一 P0：**识别猫咪痛苦程度**。猫脸检测、关键点及情绪观察均为辅助能力；检测准确率不代表痛苦程度评估准确率。后续以 [核心 MVP 与优先级](docs/mvp-priority.md) 为准。

> 2026-10-19 更新：已接入自动猫脸框选、区域放大对照和新版 48 点模型。默认使用 `artifacts/catflw/multiscale/best.pt`。见 [实测报告](docs/landmark-upgrade-2026-10-19.md)。

# PetMind 本机训练与观察

当前核心提供 DeepSeek 结构化面部疼痛观察、无法判断、独立人工FGS复核与模型/人工记录分离；另有参考一致性评测入口。猫脸48点定位为辅助能力。系统提供 AI 辅助评估，不承诺已可靠识别真实痛苦程度；临床验证不作为功能 MVP 上线前置条件。详见 [痛苦程度 MVP 实施状态](docs/pain-mvp-2026-10-27.md)。原始交互原型仍明确使用演示数据。

## dev 主应用入口（2026-11-01）

核心开发与用户流程统一在 dev 完整应用：页面 http://127.0.0.1:5173 ，API http://127.0.0.1:8000 。DeepSeek 图片接口、上传授权、任务Worker、数据库历史和模型JSON导出共用这条主流程。

已有 `backend/.venv-vision` 及配置后，在仓库根目录运行：

```sh
sh start-dev.sh
```

该命令先检查端口与SQLite配置、执行迁移，再启动主应用网页、API、观察Worker和照片清理Worker。按Ctrl+C会停止本次启动的全部服务。端口被占用时直接报告，不终止其他进程。

```sh
# 仅浏览账户与历史，不运行观察及清理Worker
sh start-dev.sh --browse-only
# 检查服务启动并自动停止，仍会短暂运行Worker，请仅用于无待处理任务的测试数据库
sh start-dev.sh --smoke
# 使用自定义端口，页面自动连接对应API
sh start-dev.sh --web-port 5175 --api-port 8002
```

主应用用于账户、猫咪档案和后台历史；5174研究页用于独立人工复核及浏览器记录，两套历史不混用。启动服务不会提交新的模型请求，但观察Worker会处理已接收的排队任务，清理Worker会执行已授权的数据生命周期任务。

内存限流用于本机单进程开发，生产与多实例部署继续使用Redis。首次安装、数据库迁移及依赖见后台说明；DeepSeek协议与密钥配置见 `backend/docs/multimodal-observation.md`。复制代码不包含本机密钥和权重。

本地研究观察页与训练工具使用独立研究环境和可选入口，不将研究页的浏览器记录冒充后台历史。

## 可选的本地研究观察

本工作树已安装独立 ARM64 `.venv` 并完成关键点训练。在项目目录执行：

```sh
sh start-local.sh
```

打开 http://127.0.0.1:5174/observe 。核心路径：选照片 → 确认发送到 DeepSeek → 评估面部疼痛表现 → 查看证据与缺失 → 独立人工复核 → 保存或导出。上传照片后可直接拖动预设框，或确认本机处理后自动检测猫脸并运行48点定位。检测框内可拖动移动，边缘/手柄可缩放，不需填写坐标。人工观察可独立填写，保存浏览器记录或导出JSON。服务只绑定回环地址，不保存上传图片。本地点位定位不外传；另有 DeepSeek 图片观察，只有勾选发送确认并点击分析时才调用外部服务。

`PETMIND_PORT=5180 sh start-local.sh` 可更换端口；`PETMIND_CHECKPOINT=/absolute/path/best.pt` 可指定可信本地关键点权重。模型文件没有找到或加载失败时，页面不会显示伪造预测。

在另一台机器首次安装（Python 3.12 推荐）：

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements-lock.txt
```

依赖安装与首次下载官方预训练权重需要网络，后续训练读取本机数据。当前数据源采用 [CatFLW CC BY-NC 4.0](https://github.com/martvelge/CatFLW) 非商业许可；本版本按学术研究用途实现。

## 重新训练与研究流程

```sh
.venv/bin/python -m ml.cli audit --data '/Users/dhs/Documents/知识点总结/研究生课件/ai 工程/CatFLW dataset' --out artifacts/catflw
TORCH_HOME="$PWD/.torch-cache" .venv/bin/python -m ml.cli train --manifest artifacts/catflw/manifest.json --out artifacts/catflw/multiscale --solver ridge --multiscale --image-size 224 --device cpu --threads 4
.venv/bin/python -m ml.cli evaluate --manifest artifacts/catflw/manifest.json --checkpoint artifacts/catflw/multiscale/best.pt --split test
```

详见 [训练模块](ml/README.md)、[真实FGS标注与训练](research/README.md) 和 [本次训练报告](docs/training-report.md)。原图只读，所有产物在 `artifacts/`，关键点权重 `artifacts/catflw/multiscale/best.pt`。虚拟环境、数据和模型未纳入Git；复制代码到其他工作树时需要重新安装环境并复制可信权重或重训。

CatFLW没有疼痛标签。本地结构化观察来自 DeepSeek，人工复核独立填写，缺失值不会填0：四项及以上可评分时按有效分母归一化，少于四项保留记录且不计算总分。本地监督训练疼痛模型仍为 `awaiting_labels`，与 DeepSeek 辅助评估分开。

积累真实受训标注者数据后，可运行：

```sh
.venv/bin/python -m research.pain_training --annotations exports/*.json --validate-only
.venv/bin/python -m research.pain_training --annotations exports/*.json --out artifacts/pain-research
.venv/bin/python -m research.predict --model artifacts/pain-research/pain_research.joblib --landmarks artifacts/prediction.json
```

研究模块按猫个体划分，保留多标注者分歧、屏蔽缺失项并比较平均分基线。至少10只猫是程序的探索性训练门槛，不能代替样本量估算或临床验证。疼痛权重不会自动接入网页；当前无真实疼痛训练权重。

## 验证

```sh
.venv/bin/python -m pytest -q
node --test tests/observation.test.js
node --check observation.js
git diff --check
```

## dev 完整应用与后台

根据《AI猫咪疼痛健康观察助手 PRD V1.0》制作，原生 HTML/CSS/JavaScript，无需安装依赖。

## 启动

在本目录运行 `python3 -m http.server 5173 --bind 127.0.0.1`，访问 http://127.0.0.1:5173 。也可直接打开 index.html。

## 体验路径

首页 → 开始观察 → 上传照片或使用示例 → 选择演示场景 → 勾选本次使用授权 → 质量确认 → 分析结果 → 填写反馈 → 保存 → 历史与趋势。

支持四种演示场景、猫档案编辑、记录详情及删除、7/30/90 日趋势筛选、隐私偏好和全部本地数据删除。电脑与手机响应式布局。默认预置一个示例猫档案与七条演示记录。

这是第一步页面原型。未连接真实检测、FGS 模型、账户认证、相机实时检测、后端或云存储。所有分数均为预设演示数据，不依据上传图片进行医学判断。浏览器文件选择器在支持的移动设备上可提供拍照入口。图片缩小后保存于当前浏览器 localStorage；清理浏览器数据会删除记录。个体基线为后续能力，不伪造基线计算结果。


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

## 合并后的入口说明

- `index.html`、`app.js`、`api-client.js` 和 `face-box.js` 保留 dev 完整应用，通过 Docker/后台 API 运行。
- `sh start-local.sh` 提供独立本地研究观察入口（5174），不替代 dev 的账户、猫咪档案与任务后台；两套记录尚未打通。
- 本地 `/demo` 使用隔离的 `research-demo.html` / `research-demo.js`，继续明确标注预设数据，避免覆盖 dev 应用或混用后台结果。

## 猫咪照片观察与微信小程序

在项目根目录导入微信开发者工具。运行 `scripts/cat-preview` 启动本地网页和识别服务。通过 `PETMIND_VISION_PYTHON` 指定已安装视觉依赖的 Python。模型、训练和评估报告位于 `research/coco-v1/`。[照片观察说明](research/coco-v1/web/README.md)
## 本机 MySQL（2026-11-02）

开发数据库已配置为 `127.0.0.1:3306/petmind`，连接凭据仅保存在被 Git 忽略的 `backend/.env`。应用、Worker 和 Alembic 从 `backend` 目录启动，使用同一配置。

```sh
cd backend
.venv-vision/bin/python -m pip install -r requirements.txt
.venv-vision/bin/alembic upgrade head
```

当前本机 MySQL 5.7.26 已实际迁移至 `0010`，19 张表；使用 utf8mb4。5.7 的任务队列采用阻塞行锁，MySQL 8.0.1 及以上使用 SKIP LOCKED。迁移 0010 补齐 MySQL 原生枚举中的 dispatching/cancelled 状态。

已验证真实 MySQL 的中文/emoji、JSON、任务状态及行锁读写，验证事务已回滚。既有 SQLite 文件保留，历史数据尚未导入新 MySQL；旧服务进程需重启才能读取新配置。

## 测试阶段数据库（2026-11-03）

按当前约定，本机测试使用 SQLite：`backend/.env` 中 `PETMIND_DATABASE_URL=sqlite:///./petmind.db`，从 `backend` 目录启动服务。原 MySQL 数据库保留，暂不使用；上节记录的是此前验证结果。自动化测试继续使用独立的 `petmind-test.db`。

本机研究观察页面报 `Failed to fetch` 时，先确认 `5174` 服务正在运行。可使用 `PETMIND_PYTHON=/absolute/path/to/python sh start-local.sh` 复用已有研究环境。启动成功后点击页面“刷新状态”；该入口与 SQLite 账户数据库无关。不要因连接中断连续提交外部模型请求，服务商可能已接收上一请求。

## 指定照片的单次验收

为避免一次启动处理整条队列，Worker支持只执行一个指定任务一次：

```sh
cd backend
.venv-vision/bin/python -m petmind.worker --analysis-id TASK_UUID
```

任务不存在、尚未到执行时间或已经终结时直接退出，不会改为处理另一张照片。常规后台Worker模式保持独立。

`scripts/verify_observation_once.py` 可在独立临时SQLite库验证上传、幂等提交、指定任务单次执行、历史、导出、反馈及删除。默认只准备照片摘要，不发请求：

```sh
backend/.venv-vision/bin/python scripts/verify_observation_once.py --image /absolute/path/cat.png
```

只有明确批准这张照片的外部处理后，才加 `--run --expected-sha256 PHOTO_SHA256`。运行前核对哈希，并限制为已配置的官方DeepSeek HTTPS地址。脚本不自动重试付费请求，不使用真实账户的历史，不将输出当作人工真值。若服务错误或合理拒判，保留真实状态，不补造分数。
