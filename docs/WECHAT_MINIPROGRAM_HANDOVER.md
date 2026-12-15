# PetMind 微信小程序接任开发完整交接文档

> **文档版本**：v1.0（基于仓库代码只读双轮审计整合）
> **代码基线**：`feat/petmind-complete-v1`（基线提交 `57edb1c`）
> **远端仓库**：`https://github.com/AINJUT/PetMind.git`
> **安全声明**：本文档已严格脱敏，不包含任何访问令牌、密码、隧道密钥、个人邮箱或个人测试照片路径；文中所有 API 路径、字段名、数据表、阈值、CSS Token、资产尺寸与文案均直接核对自当前源码。
> **约定标记**：源码当前尚未实现、面向小程序扩展的建议统一标注为 **【小程序建议】**；前后端或历史认知与当前源码存在差异之处统一标注为 **【源码实况】**，开发时一律以源码实况为准。

---

## 目录

- [0. 接任必读速览（TL;DR）](#0-接任必读速览tldr)
- [1. 产品定位、边界与核心用户流](#1-产品定位边界与核心用户流)
- [2. 代码仓库、分支状态与模型权重交接](#2-代码仓库分支状态与模型权重交接)
- [3. 后端服务架构与全量 API 契约](#3-后端服务架构与全量-api-契约)
- [4. 数据库 Schema 与媒体存储架构](#4-数据库-schema-与媒体存储架构)
- [5. AI 痛觉识别管线（pain-v3）与 Plan A 策略](#5-ai-痛觉识别管线pain-v3与-plan-a-策略)
- [6. 前端交互与吉普赛多色视觉设计体系](#6-前端交互与吉普赛多色视觉设计体系)
- [7. 14 幅原创吉普赛立绘清单与 2MB 主包拆分方案](#7-14-幅原创吉普赛立绘清单与-2mb-主包拆分方案)
- [8. 48 点面部关键点叠加层（Web → 小程序 Canvas 2D）](#8-48-点面部关键点叠加层web--小程序-canvas-2d)
- [9. 文案、「人类年龄小惊喜」与情感化设计指南](#9-文案人类年龄小惊喜与情感化设计指南)
- [10. 微信小程序架构、API 迁移、登录与审核避坑手册](#10-微信小程序架构api-迁移登录与审核避坑手册)
- [11. 本地开发、生产部署与上线验收门禁](#11-本地开发生产部署与上线验收门禁)
- [12. 关键风险登记表（前后端联合盘点）](#12-关键风险登记表前后端联合盘点)

---

## 0. 接任必读速览（TL;DR）

接手 PetMind 微信小程序开发前，请先掌握以下 **8 条最核心的工程与产品实况**：

| 维度 | 核心实况（已核对源码） |
|---|---|
| **已有小程序原型状态** | 仓库根目录存在旧版 `miniprogram/` 原型，但它调用已废弃的 `POST /predict`、指向 `127.0.0.1:8771`、使用本地缓存、旧配色 `#386851`、文件上限写 15MB，与当前 Web 完全体完全脱节。**必须按本文重写，不要直接沿用旧原型逻辑**（可保留 `project.config.json` 骨架并替换为正式 AppID）。 |
| **模型权重交接** | 全部推理权重（`pain-v3` 双成员 + `manifest.json`、SSD 猫脸检测、48 点关键点）**均已随 Git 仓库追踪**，无需额外索取离线权重包，clone `feat/petmind-complete-v1` 即可完整离线推理。 |
| **后端认证现状** | 【源码实况】后端并非无认证单用户，已具备 `guest` / 邮箱注册登录 / 刷新 / 撤销会话及 `user_id` 级数据隔离，但**尚未接入微信 `wx.login` / `code2Session` / `OpenID`**，需要在 Phase 2 扩展 `users.wechat_openid` 并签发现有 Bearer 会话。 |
| **图片上传链路** | 服务端采用「三步预留直传」：`POST /api/v1/media/reservations` → `PUT /api/v1/media/{id}/content?upload_token=...`（原始二进制，不带 Bearer，上限 **8 MiB**，校验 SHA-256）→ `POST /api/v1/media/{id}/complete`。**注意**：`wx.uploadFile` 仅支持 `multipart/form-data` POST，不能直接对接 PUT，需用 `wx.request({ method: 'PUT', data: ArrayBuffer })` 或在后端新增 multipart/COS POST 策略。 |
| **Plan A 边缘处理** | 清晰高画质照片落入模型边界/分歧灰区（`abs(pain_score - 0.2) < 0.03` 或成员分歧 `> 0.38`）时，不再拒判为 `unable`，而是正常返回 `status: "succeeded"`、48 点定位与五项观察，同时将 `confidence` 钳位在 `0.48..0.65` 并附温和复拍提示。【源码实况】`boundary_uncertain` 目前仅在本地 provider 内部诊断中生成，**未持久化到 `AnalysisOut` 响应字段**，小程序如需独立“把握度有限”横幅需先扩展后端 schema。 |
| **14 张吉普赛立绘与 2MB 限制** | `assets/gypsy/` 共 14 张 960px 宽 JPG，合计 **2,385,054 B（约 2.27 MB）**，**单独即超过微信小程序主包 2 MB 上限**；且 WXSS 禁用本地路径 `background-image`。14 张原图必须全部迁移至 HTTPS CDN/COS，贴纸单独产出 192×192 缩略图。 |
| **48 点画布防错位** | 后端 `AutomaticLocalization.points` 为人脸框内归一化坐标（`face_box_normalized`），原图尺寸以 `exif_transpose` 后为准。小程序必须使用 `<canvas type="2d">` **单画布先画图再画点**，严禁用 `<image>` + 绝对定位圆点叠加。 |
| **合规红线** | 全栈定位为**「猫咪疼痛健康观察辅助工具 · 非医疗诊断」**。微信小程序提交时切勿选择宠物医疗类目或在名称/介绍中使用“诊断/诊疗/问诊”，并须完成 ICP 备案 HTTPS 域名、微信隐私保护指引（`wx.requirePrivacyAuthorize`）与结果页免责声明。 |

---

## 1. 产品定位、边界与核心用户流

### 1.1 产品定位与医疗边界

- **核心定位**：拍一张猫咪正脸照，自动完成 8 项画质检查、SSD 猫脸与 48 点五官定位、基于猫疼痛表情量表（Feline Grimace Scale, FGS）与 `pain-v3` 集成模型的日常健康观察参考。
- **体验基调**：操作极简（3 个主 Tab，核心观察为单一线性流程）、低摩擦（首屏可免注册自动建游客会话，快速建档仅需“名字 + 年龄”）、视觉温暖且富有吉普赛/波西米亚星月手账艺术感。
- **非医疗诊断红线（全产品强制贯彻）**：
  - 风险等级对用户呈现为**观察信号**而非医学诊断：`low = 观察信号较少`、`medium = 有值得关注的信号`、`high = 观察信号较明显`、`unable = 无法判断`。
  - 任何结果页、照护便签落款、「我的」页与分享导出卡片都必须附带“仅供日常观察参考，不替代兽医诊断”。
  - `contract-demo` 演示模式（`simulated: true`）严禁展示真实风险等级，仅标注“演示数据 · 非临床结果”。

### 1.2 3-Tab 信息架构

Web 端已将早期多套页面收敛为 **3 个核心目的地**（移动端底部悬浮 `.pm-tabbar`），小程序直接按此结构落地：

| Tab 顺序 | 名称 | Web 路由 key | 核心职责 |
|---|---|---|---|
| Tab 1 | **观察** | `today` | 猫咪头部切换 + 今日肖像 + 单一核心拍照入口 + 内联质检 → 分析中（零闪烁）→ 结果页 |
| Tab 2 | **记录** | `records` | 月相日记横幅（7日 / 30日 / 90日 / 全部）+ 三项概览 + 疼痛风险趋势图 + 个体基线进度 + 历史列表（筛选 + 游标分页） |
| Tab 3 | **我的** | `me` | 猫咪画册（唯一增删改入口，跳 `profile` 页）+ 账号/微信身份 + 试用邀请 + 本周有效观察 + 模型与服务状态 + 隐私授权/删库 + 医疗免责声明 |

```mermaid
flowchart TB
  subgraph TabBar["底部自定义 TabBar（3 列）"]
    T1["观察 (observe)"]
    T2["记录 (records)"]
    T3["我的 (me)"]
  end
  T1 --> P1["今日观察页<br/>问候 + 今日肖像 + 拍照卡 + 今日状态 + 照护灵感 + 最近观察"]
  T2 --> P2["记录中心<br/>月相日记(7/30/90/全部) + 概览 + 趋势 + 基线 + 历史列表"]
  T3 --> P3["个人与设置<br/>猫咪画册 + 账户 + 试用 + 本周统计 + 模型状态 + 隐私 + 免责声明"]
  P3 -->|添加/编辑| PF["分包：猫咪档案编辑 (profile)"]
  P1 -->|分析完成| R["分包：观察结果页 (result)"]
  P2 -->|点击历史记录| R
```

### 1.3 核心端到端流程

#### A. 冷启动与建档流程

```mermaid
stateDiagram-v2
  [*] --> Boot: 启动并恢复本地会话 / wx.login
  Boot --> BootSlow: 超过 6s 提示「连接比平时慢一点点…」
  Boot --> Recovery: 超过 20s 展示断网恢复卡 + 一键重试
  Boot --> QuickCreate: cats 列表为空
  Boot --> Observe: 已有猫咪档案
  QuickCreate --> Observe: 仅填名字 + 年龄（附人类年龄小惊喜）保存
  Recovery --> Boot: 点击重新连接
```

- `GET /api/v1/capabilities` 不阻塞首屏渲染（Web 端设 `1200ms` 窗口，返回后静默补绘模型状态）。
- 当前选中猫咪 ID 持久化在本地存储（Web 为 `petmind-selected-cat`）。

#### B. 拍照 → 质检 → 上传 → 异步分析 → 结果

```mermaid
flowchart TD
  A["观察页点击「拍照观察」或「实时取景」"] --> B{"客户端预检"}
  B -- "非 JPG/PNG/WebP 或 > 8 MiB" --> B1["轻提示拦截"]
  B -- 通过 --> C["POST /api/v1/media/quality-check<br/>8 项画质与五官预检"]
  C --> D{"质量分 quality_score"}
  D -- "≥ 80 (pass)" --> E1["通过条：8 项检查合格，可直接分析"]
  D -- "60–79 (caution)" --> E2["琥珀提示：可继续分析但可信度略降"]
  D -- "< 60 (reject)" --> E3["温和重拍小贴士（最多 4 条），仅给「重新拍摄」"]
  E1 & E2 --> F["必选单次分析授权 + 可选匿名改善 AI 授权"]
  F --> G["进入暮色分析中卡片 (data-mood=twilight)<br/>1. POST /media/reservations<br/>2. PUT /media/{id}/content?upload_token=<br/>3. POST /media/{id}/complete<br/>4. POST /analyses (202)<br/>5. 轮询 GET /analyses/{id}"]
  G --> H{"终态 status"}
  H -- succeeded --> R1["结果页：风险 Hero + 照护便签 + 48点画布 + FGS 五项 + 反馈"]
  H -- unable --> R2["结果页：本次无法判断 + 温和留白便签 + 重拍入口"]
  H -- "failed / cancelled" --> R3["任务失败页：刷新状态 / 重新分析 / 删除记录"]
```

---

## 2. 代码仓库、分支状态与模型权重交接

### 2.1 Git 仓库现状

| 项目 | 核验结果 |
|---|---|
| 远端地址 | `https://github.com/AINJUT/PetMind.git` |
| 最新交付分支 | `feat/petmind-complete-v1`（已推送至 `origin/feat/petmind-complete-v1`） |
| 相对 `dev` 改动规模 | 66+ files changed（包含完整 3-Tab UI、吉普赛多色 14 立绘版、`LocalVisionProvider`、`pain-v3` 集成模型、Plan A 边界处理、同源代理与 Docker 部署） |
| 相对 `origin/main` | 745+ files changed（注：本地无 `main` 分支，对比请以 `origin/main` 或 `dev` 为基准） |
| 敏感文件核查 | 已验证分支历史及受跟踪文件不含 `.db` 数据库、个人测试照片、cpolar/NATAPP 密钥或 GitHub/API 令牌；本地运行产生的 `backend/petmind.db-wal` / `backend/petmind.db-shm` 未入库（接任开发时切勿 `git add -A` 误提交）。 |

### 2.2 仓库目录职责

| 路径 | 职责说明 |
|---|---|
| `index.html`、`app.js`、`ui-kit.js`、`api-client.js`、`face-box.js`、`style.css`、`design-tokens.css` | 当前最新版 Web 完全体前端（无框架原生 JS，所有交互与设计以此为准） |
| `assets/gypsy/` | 14 张原创吉普赛水彩金线猫咪立绘与摩洛哥花砖带（总计 2.27 MB） |
| `assets/brand/`、`assets/fgs/`、`assets/icons/`、`assets/illustrations/` | 品牌 Logo、FGS 五项图标及辅助 SVG |
| `miniprogram/` | **旧版微信原型**（仍连旧 `/predict` 接口与旧配色，仅作配置参考，需按本文档重写） |
| `backend/petmind/` | FastAPI 后端：`api.py`（路由）、`schemas.py`（Pydantic 契约）、`models.py`（ORM）、`worker.py`（异步队列与心跳）、`storage.py`（存储抽象）、`security.py`（认证与限流）、`quality_gate.py`（画质门控）、`observation.py` / `automatic_localization.py`、`ai/local_vision.py`（本地 `pain-v3` 推理） |
| `backend/migrations/versions/` | Alembic 顺序迁移脚本 `0001` ～ `0011` |
| `backend/requirements.txt`、`requirements-vision.txt` | API 基础依赖与本地 PyTorch 视觉依赖 |
| `backend/Dockerfile`、`backend/docker-compose.yml` | 生产容器与 API / Web / PostgreSQL / Redis 编排 |
| `scripts/run_dev.py`、`serve_web.py` | 一键本地/局域网开发启动器与同源 `/api` 代理 |
| `research/coco-v1/` | SSD 检测器、48 点关键点与 `pain-v3` 集成模型推理代码及权重目录 |
| `tests/`、`backend/tests/`、`scripts/e2e_commercial_gate.py` | 前端 `node --test`、后端 `pytest` 与 34 项商业红队 CDP E2E 门禁 |
| `docs/` | 项目文档与本交接文档（`docs/WECHAT_MINIPROGRAM_HANDOVER.md`） |

### 2.3 模型权重与 Manifest 清单（全部 Git Tracked）

生产推理必需的 **5 个核心权重/清单文件** 已全部随 Git 追踪，克隆分支即可直接离线运行，**无须额外拷贝 `.torch-cache` 或 `backend/data/`**：

| 相对路径 | 大小 (MB) | 是否推理必需 | 用途 |
|---|---:|---|---|
| `research/coco-v1/weights/pain-v3/manifest.json` | 0.003 | **必需** | `pain-v3` 集成配置、校准参数、风险与灰区阈值（必须与两个成员权重成套交付） |
| `research/coco-v1/weights/pain-v3/pain_v3_dinov2_s_reg4_fp16.pt` | 42.744 | **必需** | DINOv2-S TorchScript 回归成员（融合权重 0.85） |
| `research/coco-v1/weights/pain-v3/pain_v3_effnetv2_s_fp16.pt` | 42.211 | **必需** | EfficientNetV2-S TorchScript 回归成员（融合权重 0.15） |
| `research/coco-v1/weights/ssd-detector/selected-gated.pt` | 18.514 | **必需** | SSD 猫脸检测器 |
| `research/coco-v1/weights/multiscale/best.pt` | 6.721 | **必需** | 48 点猫脸关键点定位模型 |
| `research/coco-v1/face_crop_*.pt`（4 个）& `research/lia-cat-pain/*.npz`（4 个） | 约 150 MB | 历史研究 | 历史训练与对照产物，线上推理默认不依赖 |

> 默认路径常量：`DEFAULT_SSD_WEIGHTS = research/coco-v1/weights/ssd-detector/selected-gated.pt`、`DEFAULT_LANDMARK_WEIGHTS = research/coco-v1/weights/multiscale/best.pt`、`DEFAULT_PAIN_V3_MANIFEST = research/coco-v1/weights/pain-v3/manifest.json`。`Dockerfile` 会原样复制 `research/coco-v1/weights` 到 `/app/research/coco-v1/weights`，部署时勿改动目录层级，切勿将权重迁入 `backend/data/`。

---

## 3. 后端服务架构与全量 API 契约

### 3.1 拓扑、认证与状态码公共约定

- **入口与前缀**：对外公开 API 前缀为 `/api/v1`；内部运维/worker/provider 回调前缀为 `/internal/v1`（**严禁暴露到公网或微信小程序合法域名**）。开发态由 `scripts/run_dev.py` / `serve_web.py` 在单端口托管静态页并将 `/api` 同源反代至 FastAPI（默认 8000）；生产态应通过单一 HTTPS 网关对外。
- **鉴权方式**：除探针/能力、游客建会、注册/登录/刷新令牌及携带 `upload_token` 的媒体直传外，所有公开接口均需携带 `Authorization: Bearer <access_token>`。
  - 服务端仅存令牌哈希；默认 `access_token` 有效期 30 分钟、`refresh_token` 有效期 30 天。
  - 任何令牌不得打印到日志、上报埋点或写入截屏/导出文件。
- **通用 HTTP 状态码**：
  - 成功：创建资源 `201`、提交异步分析 `202`、删除成功 `204`、常规查询/更新 `200`。
  - 异常：`detail` 返回业务错误说明；字段校验失败为 `422`。

| 状态码 / 终态 | 含义与前端处理建议 |
|---|---|
| `400` | `invalid_cursor` 或上传摘要/状态不一致 |
| `401` / `403` / `404` | 会话过期（触发 `sessions/refresh` 后重试）、非本人资源/缺少同意、或资源不可见 |
| `409` | 媒体未完成上传、重复 `client_request_id`、非法状态迁移、或不可读图像 |
| `410` | 预留上传链接或媒体对象已过期 |
| `413` / `415` | 超过 **8 MiB** 硬上限 / MIME 非 `image/jpeg`、`image/png`、`image/webp` |
| `422` / `429` / `503` | Schema 校验失败 / 限流 / 依赖（DB、存储或推理）未就绪 |
| `status: "unable"` | 真实画质/检测不通过：`face_not_present`、`face_angle_invalid`、`image_blurry`、`brightness_invalid`、`face_occluded`、`eyes_not_visible`、`ears_not_visible`、`muzzle_not_visible`、`storage_unavailable`（`pain_score`/`confidence`/`fgs` 必为 `null`） |
| `status: "succeeded"`（低置信） | **Plan A 边界/模型分歧**：画质合格，返回正常风险等级与 48 点/五项观察，但 `confidence` 降至 `0.48..0.65` 且限制写入 `observation.limitations` |

### 3.2 健康检查与能力探针

| 方法与路径 | 鉴权 | 成功响应 |
|---|---|---|
| `GET /api/v1/health` | 无 | `200` `{"status":"ok","service":"petmind-api"}` |
| `GET /api/v1/health/live` | 无 | `200` 存活探针 |
| `GET /api/v1/health/ready` | 无 | `200` 依赖就绪；`503` 表示 DB/存储未就绪 |
| `GET /api/v1/capabilities` | 无 | `200` 字段：`api_version`, `browse_only`, `environment`, `provider`, `simulated`, `model`, `dataset`, `device`, `detector_loaded`, `landmark_loaded`, `pain_model_loaded`, `tier`, `summary`, `face_analysis`, `medical_boundary` |

脱敏 `capabilities` 示例：
```json
{
  "api_version": "v1",
  "browse_only": false,
  "provider": "local",
  "simulated": false,
  "model": "pain-v3-dinov2_s_reg4-effnetv2_s-ensemble",
  "device": "cuda",
  "detector_loaded": true,
  "landmark_loaded": true,
  "pain_model_loaded": true,
  "medical_boundary": "非医疗诊断"
}
```

### 3.3 账号、会话与隐私同意

| 方法与路径 | 请求与校验 | 响应 |
|---|---|---|
| `POST /api/v1/sessions/guest` | 空 JSON 对象即可 | `201` `SessionTokensOut`（受 `auth_rate` 限流） |
| `POST /api/v1/auth/register` | `RegisterIn`: `email`(5..254), `password`(8..128), 可选 `invite_code`(16..200) | `201` `SessionTokensOut` |
| `POST /api/v1/auth/login` | `LoginIn`: `email`, `password`（可选 `invite_code`） | `200` `SessionTokensOut` |
| `POST /api/v1/auth/upgrade` | Bearer + `RegisterIn`（将游客升级为正式账号） | `201` `SessionTokensOut` |
| `POST /api/v1/sessions/refresh` | `{"refresh_token": "..."}` | `200` 新 `SessionTokensOut` |
| `GET /api/v1/sessions` | Bearer | `200` `SessionOut[]` |
| `DELETE /api/v1/sessions/current` | Bearer | `204` |
| `DELETE /api/v1/sessions/{session_id}` | Bearer + UUID（仅可撤销本人会话） | `204` |
| `GET /api/v1/me/consents` | Bearer | `200` `ConsentOut` |
| `PATCH /api/v1/me/consents` | Bearer + `ConsentUpdate`（如 `training_consent` 开关） | `200` `ConsentOut` |
| `DELETE /api/v1/me` | Bearer + 请求头 `X-Confirm-Delete: DELETE`（必须精确匹配） | `204`（级联删除全部个人数据） |

- `SessionTokensOut` 精确字段：`access_token`, `refresh_token`, `token_type` (`"bearer"`), `access_expires_at`, `refresh_expires_at`, `user_id`, `user_kind` (`"guest" | "registered"`), `email` (nullable)。
- `SessionOut` 精确字段：`id`, `expires_at`, `refresh_expires_at`, `user_agent`, `last_used_at`, `created_at`。

### 3.4 猫咪档案、埋点事件与试点

| 方法与路径 | 请求与校验 | 响应 |
|---|---|---|
| `POST /api/v1/cats` | Bearer + `CatCreate`（见下方字段规则） | `201` `CatOut` |
| `GET /api/v1/cats` | Bearer（自动按当前 `user_id` 隔离） | `200` `CatOut[]` |
| `GET /api/v1/cats/{cat_id}` | Bearer + UUID | `200` `CatOut` |
| `PATCH /api/v1/cats/{cat_id}` | Bearer + `CatUpdate`（局部更新） | `200` `CatOut` |
| `DELETE /api/v1/cats/{cat_id}` | Bearer + UUID | `204` |
| `POST /api/v1/events` | Bearer + `TelemetryEventIn`（允许的 16 个 `event_name` 见下注），可附 `cat_id`/`analysis_id`/`metadata` | `201` `TelemetryEventOut` |
| `GET /api/v1/events/summary` | Bearer | `200` `TelemetrySummaryOut` |
| `POST /api/v1/pilot/claim` | Bearer + `PilotClaimIn` | `200` `{"claimed": true}` |
| `GET /api/v1/pilot` | Bearer | `200` 试点额度状态 |

- **Cat 字段约束**：`name`（1..80 字符，必填）；`sex`（`male | female | unknown`）；`birth_date`（不得晚于今天）与 `age_months`（0..360）**创建时至少填一项**；`breed`（≤100）；`coat_color`（≤60）；`coat_length`（`short | long | unknown`）；`neutered`（bool）；`weight_kg`（`> 0` 且 `≤ 30`）；`chronic_conditions` / `recent_surgery`（≤2000）。`CatOut` 额外包含 `id`, `created_at`, `updated_at`。
- **允许的 `event_name` 枚举**：`app_open`, `create_cat`, `start_scan`, `take_photo`, `quality_fail`, `quality_pass`, `analysis_start`, `analysis_success`, `analysis_uncertain`, `risk_low`, `risk_medium`, `risk_high`, `result_feedback_agree`, `result_feedback_disagree`, `open_history`, `open_trend`。

### 3.5 媒体预留上传、画质检查与关键点预览

| 方法与路径 | 请求与校验 | 响应 |
|---|---|---|
| `POST /api/v1/media/reservations` | Bearer + `MediaReserveIn`：`cat_id`(UUID), `content_type`(`image/jpeg`\|`image/png`\|`image/webp`), `byte_size`(`1..8388608`), `sha256`(64位hex), `usage_scope`(`analysis_only`\|`training_opt_in`), `consent_granted`(`true`), `policy_version`(`P0-2026-09`\|`vision-external-v1`), `consent_source`(`web`\|`native`\|`api`), 可选 `training_policy_version`(`pilot-training-v1`) | `201` `MediaOut`（含 `upload` 字典及 `expires_at`，预留有效 900s） |
| `PUT /api/v1/media/{media_id}/content?upload_token=...` | **不带 Bearer**；原始图片二进制 Body；`Content-Type`、字节数、SHA-256、图像解码均须与预留一致 | `200 MediaOut`（传完后仍须调用 `complete`） |
| `POST /api/v1/media/{media_id}/complete` | Bearer，无 JSON Body | `200` `MediaOut`（`status="uploaded"`） |
| `GET /api/v1/media/{media_id}` | Bearer | `200` `MediaOut` |
| `GET /api/v1/media/{media_id}/image` | Bearer | `200` 原图二进制流（响应含 `no-store`/`nosniff`，读取时重验 SHA/大小） |
| `POST /api/v1/media/quality-check` | Bearer；支持原始图片 Body、`{"media_id"}` 或 `{"image_base64"}`；上限 8 MiB | `200` `QualityGateOut` |
| `POST /api/v1/media/{media_id}/landmarks` | Bearer（媒体须为 `uploaded`） | `200` `LandmarkPreviewOut` |
| `POST /api/v1/landmarks/preview` | Bearer + `LandmarkPreviewIn`（含 4 元有限 float 人脸 `box`） | `200` 48 点（`coordinate_space: "face_box_normalized"`） |
| `DELETE /api/v1/media/{media_id}` | Bearer | `204` |

- `MediaOut` 精确字段：`id`, `cat_id`, `object_key`, `content_type`, `byte_size`, `sha256`, `usage_scope`, `status` (`reserved | uploaded | deleted`), `upload`, `expires_at`, `created_at`（不要依赖未声明的 `storage_key` 或 `uploaded_at`）。
- `QualityGateOut` 精确形状：
```json
{
  "quality_score": 86,
  "tier": "pass",
  "quality_checks": {
    "face_present": true,
    "face_angle": true,
    "blur": true,
    "brightness": true,
    "occlusion": true,
    "eyes_visible": true,
    "ears_visible": true,
    "muzzle_visible": true
  },
  "guidance": [],
  "diagnostics": {},
  "cat_present": true
}
```

### 3.6 异步分析、反馈、趋势与首页汇总

| 方法与路径 | 请求与校验 | 响应 |
|---|---|---|
| `POST /api/v1/analyses` | Bearer + `AnalysisCreate`：`cat_id`, `media_id`, `client_request_id`(8..100 幂等键), `force_reanalysis`(严格 bool)；仅开发/测试 demo 允许传 `demo_scenario`(`low`\|`medium`\|`high`\|`unable`) | `202` `AnalysisOut` |
| `GET /api/v1/analyses` | Bearer；可选 `cat_id`, `status`, `cursor`, `limit`(1..100) | `200` `AnalysisPage`（非法 cursor 返回 `400`） |
| `GET /api/v1/analyses/{analysis_id}` | Bearer + UUID | `200` `AnalysisOut` |
| `GET /api/v1/analyses/{analysis_id}/export` | Bearer + UUID | `200` 完整观察导出 JSON |
| `DELETE /api/v1/analyses/{analysis_id}` | Bearer + UUID | `204` |
| `PUT /api/v1/analyses/{analysis_id}/feedback` | Bearer + `FeedbackIn`：`agreement`(`agree`\|`disagree`\|`unsure`\|`uncertain`), `vet_visit`(`no`\|`yes`\|`skip`\|`undisclosed`), `understands_result`(bool\|null), `note`(≤1000) | `200` `FeedbackOut` |
| `GET /api/v1/cats/{cat_id}/trends` | Bearer；`days` 仅允许 `0`（全部）、`7`、`30`、`90`（其他值返回 `422`） | `200` `TrendOut` |
| `GET /api/v1/cats/{cat_id}/trend` | 同上（兼容别名） | `200` `TrendOut` |
| `GET /api/v1/home-summary` | Bearer | `200` `HomeSummaryListOut` |
| `GET /api/v1/cats/{cat_id}/home-summary` | Bearer + UUID | `200` `HomeSummaryOut` |

#### `AnalysisOut` 精确字段核对（【源码实况】）

**注意**：`AnalysisOut` 顶层**不存在** `landmarks_48`、`quality_gate`、`care_notes` 这三个字段名，实际顶层字段为：
- 基础与状态：`id`, `cat_id`, `media_id`, `client_request_id`, `status`, `provider`, `provider_job_id`, `attempt_count`, `simulated`, `created_at`, `completed_at`
- 生命周期与规则：`image_expired`, `records_expire_at`, `deadline_at`, `cache_source_id`, `source_completed_at`, `marker_rule_version`
- 结果与评分：`quality_score` (0..100), `pain_score` (Decimal 字符串 `0..1`), `risk_level` (`low | medium | high | unable | null`), `confidence` (Decimal 字符串 `0..1`), `quality_checks` (8 项 bool), `explanation`, `observation` (JSON), `failure_code`
- 追踪与扩展：`model_version`, `dataset_version`, `contract_version`, `provider_trace_id`, `inference_ms`, `fgs`, `feedback`
- 计算字段（适用状态时出现）：`observation_summary`, `fgs_summary`, `automatic_localization`, `visual_cues`

脱敏 `AnalysisOut`（`succeeded`）核心示例：
```json
{
  "id": "a1b2c3d4-...",
  "cat_id": "c1d2e3f4-...",
  "media_id": "m1n2o3p4-...",
  "status": "succeeded",
  "simulated": false,
  "risk_level": "medium",
  "pain_score": "0.27000",
  "confidence": "0.61000",
  "quality_score": 86,
  "quality_checks": {
    "face_present": true, "face_angle": true, "blur": true, "brightness": true,
    "occlusion": true, "eyes_visible": true, "ears_visible": true, "muzzle_visible": true
  },
  "fgs": {
    "ear_score": 1, "orbital_score": 1, "muzzle_score": 1, "whisker_score": 0, "head_score": 1,
    "units": {
      "ear":     { "score": 1, "label": "耳朵姿态", "status": "轻度异常", "evidence": "..." },
      "orbital": { "score": 1, "label": "眼眶收紧", "status": "轻度异常", "evidence": "..." },
      "muzzle":  { "score": 1, "label": "口鼻紧张", "status": "轻度异常", "evidence": "..." },
      "whisker": { "score": 0, "label": "胡须变化", "status": "未发现明显异常", "evidence": "..." },
      "head":    { "score": 1, "label": "头部位置", "status": "轻度异常", "evidence": "..." }
    }
  },
  "fgs_summary": {
    "total": 4, "max_score": 10, "normalized_score": 0.4,
    "action": "contact_vet", "interpretation": "...",
    "source": "provider_fgs", "rule_version": "fgs-five-units-v1"
  },
  "automatic_localization": {
    "status": "landmarks_ready",
    "image_width": 1280, "image_height": 960,
    "boxes": [[412.0, 210.5, 880.3, 690.2]],
    "box": [412.0, 210.5, 880.3, 690.2],
    "points": [[0.31, 0.42], "...共 48 对..."],
    "coordinate_space": "face_box_normalized",
    "detection_source": "local_ssd_catface",
    "landmark_source": "local_multiscale_48"
  },
  "explanation": "...",
  "observation": { "next_steps": ["..."], "limitations": ["..."], "localization": { "...": "..." } },
  "failure_code": null
}
```

> **重要提醒**：
> 1. `pain_score`、`confidence` 为 Decimal，前端禁止用 JS 浮点做严格等值比较（`===`）。
> 2. `fgs_summary.total >= 4` 对应 `action: "contact_vet"`，仅作联系兽医参考阈值，绝非诊断。
> 3. **异步轮询策略**：状态依次经过 `queued → dispatching → awaiting_provider / processing → succeeded / unable / failed / cancelled`。后端 worker 默认 1s 轮询、最多重试 3 次（`2^attempt` 退避）、处理预算 `120s`（异步回调 `300s`）。前端轮询节奏：前 8 次 `700ms`，9～28 次 `1200ms`，之后 `2000ms`，上限 80 次（约 2.5 分钟）。网络重试时务必复用同一个 `client_request_id`（`force_reanalysis=false` 保持幂等）。

### 3.7 内部接口（严禁暴露给小程序或公网）

所有 `/internal/v1/*` 路由仅限内网 worker 与运营管理使用，除媒体临时签名下载与 provider 回调外，均强制校验 `X-Internal-Token`：
- `GET /internal/v1/workers`、`GET /internal/v1/metrics`（Prometheus）
- `GET /internal/v1/analyses/{analysis_id}/input`、`POST /internal/v1/analyses/{analysis_id}/result`（生产回调校验 `X-Provider-Id/Key-Id/Timestamp/Delivery/Signature` 与交付去重）
- `GET /internal/v1/media/{media_id}/content?expires=&download_token=`
- `POST /internal/v1/pilot/setup`、`POST /internal/v1/pilot/invites`、`POST /internal/v1/pilot/pause`、`POST /internal/v1/pilot/reconcile`、`POST /internal/v1/pilot/retention-run`、`GET /internal/v1/pilot/report`

---

## 4. 数据库 Schema 与媒体存储架构

### 4.1 SQLAlchemy / Alembic 完整表结构（迁移 0001 ～ 0011）

所有主键均为 UUID 字符串（`String(36)`），时间字段均为 timezone-aware `DateTime`。

| 表名 | 核心列、外键与约束 |
|---|---|
| `users` | `id`(PK), `kind`(`guest`\|`registered`), `email`(254, unique, nullable), `password_hash`(256, nullable), `training_consent`(bool, false), `training_consent_at`, `created_at`, `deleted_at` |
| `sessions` | `id`(PK), `user_id`(FK users CASCADE), `token_hash`(64, unique), `refresh_token_hash`(64, unique), `expires_at`, `refresh_expires_at`, `user_agent`(300), `last_used_at`, `created_at`, `revoked_at` |
| `cats` | `id`(PK), `user_id`(FK CASCADE), `name`(80), `sex`(20), `birth_date`, `age_months`, `breed`(100), `coat_color`(60), `coat_length`(20), `neutered`(bool), `weight_kg`(Numeric 5,2, >0), `chronic_conditions`(Text), `recent_surgery`(Text), `created_at`, `updated_at` |
| `media_assets` | `id`(PK), `user_id`(FK), `cat_id`(FK), `object_key`(300, unique), `content_type`(80), `byte_size`(1..8388608), `sha256`(64), `upload_token_hash`(64, unique), `usage_scope`(`analysis_only`\|`training_opt_in`), `status`(`reserved`\|`uploaded`\|`deleted`), `expires_at`, `training_policy_version`(40), `created_at`, `uploaded_at`, `deleted_at` |
| `analysis_consents` | `id`(PK), `user_id`, `cat_id`, `media_id`(unique), `analysis_id`(FK SET NULL, unique), `purpose`(`analysis`), `policy_version`(40), `source`(40), `granted_at`, `consumed_at`, `revoked_at` |
| `analyses` | `id`(PK), `user_id`, `cat_id`, `media_id`, `client_request_id`(与 `user_id` 联合唯一), `status`, `provider`, `provider_job_id`, `attempt_count`, `next_attempt_at`, `lease_owner`/`lease_expires_at`, `simulated`, `quality_score`(0..100), `pain_score`(Numeric 6,5, 0..1), `risk_level`(`low`\|`medium`\|`high`\|`unable`), `confidence`(Numeric 6,5, 0..1), `quality_checks`(JSON), `explanation`(Text), `observation`(JSON), `failure_code`(80), `model_version`, `dataset_version`, `contract_version`, `provider_trace_id`, `inference_ms`, `records_expire_at`, `image_expired`, `deadline_at`, `cache_source_id`, `force_reanalysis`, `created_at`, `completed_at`；索引 `ix_analysis_cat_created(cat_id, created_at)` |
| `fgs_results` | `analysis_id`(PK/FK CASCADE), `ear_score`, `orbital_score`, `muzzle_score`, `whisker_score`, `head_score`（均 `BETWEEN 0 AND 2`） |
| `feedback` | `analysis_id`(PK/FK CASCADE), `agreement`, `vet_visit`, `note`, `understands_result`(bool), `created_at`, `updated_at` |
| `provider_deliveries` | `id`(PK), `analysis_id`(FK), `provider`, `delivery_id`, `payload_sha256`, `received_at`；`unique(provider, delivery_id)` |
| `telemetry_events` | `id`(PK), `user_id`, `cat_id`, `analysis_id`, `event_name`(64), `metadata`(JSON), `created_at` |
| `storage_deletion_jobs` | `id`(PK), `object_key`(unique), `attempt_count`, `next_attempt_at`, `status`(`pending`), `last_error`, `created_at`, `completed_at` |
| `worker_heartbeats` | `worker_id`(PK), `role`, `started_at`, `last_seen_at`, `details`(JSON) |
| 试点与训练闭环表 | `pilot_campaigns`, `pilot_invites`, `pilot_quota_reservations`, `pilot_budget_reservations`, `pilot_attempts`, `training_samples`, `training_batch_memberships` |

> **升级规范**：数据库升级必须顺序执行 Alembic 迁移（`0001` ～ `0011`），禁止手工拷贝 `.db` 文件或跳过迁移。

### 4.2 媒体存储、EXIF 与小程序生产云存储迁移

- **当前实现**：`LocalStorageProvider` 按 `object_key` 落盘，数据库仅存元数据与生命周期；上传预留 900 秒过期；图像视觉阶段执行 `ImageOps.exif_transpose` 转正，而上传校验始终基于原始字节的 SHA-256 与大小；删除由 `storage_deletion_jobs` 异步重试保证物理清理；当前无持久化缩略图派生表。
- **【小程序建议】生产迁移清单**：
  1. **数据库**：SQLite 切换至 **PostgreSQL 或 MySQL**（Alembic 0010 已做 MySQL 状态兼容），统一 UTF-8/UTC，压测 `(user_id, cat_id, status, created_at)` 索引查询。
  2. **对象存储**：`LocalStorageProvider` 切换至 **腾讯云 COS 或阿里云 OSS**，使用**私有读 Bucket** + 服务端加密 + 仅针对单 `object_key` 的短时签名 URL（禁止通配 Bucket，DB 中只存 `object_key` 不存永久公开链接）。
  3. **域名分离**：14 张吉普赛立绘放**公共读 CDN 域**，用户上传猫咪照片放**私有读签名域**，两者域名均须配置至微信小程序后台白名单。

---

## 5. AI 痛觉识别管线（pain-v3）与 Plan A 策略

### 5.1 端到端推理链路（`LocalVisionProvider`）

1. **安全解码与 EXIF 转正**：解码上传图像并做 `exif_transpose`，记录转正后的 `image_width` / `image_height`。
2. **SSD 猫脸检测**：运行 `selected-gated.pt` 检测候选框并通过类别 verifier 过滤。
3. **48 点面部关键点定位**：在主猫脸框内运行 `multiscale/best.pt`，输出 48 个 `face_box_normalized` 相对坐标。
4. **8 项质量门控（Quality Gate）**：校验 `face_present`, `face_angle`, `blur`, `brightness`, `occlusion`, `eyes_visible`, `ears_visible`, `muzzle_visible`。像素兜底规则：最小 48×48、宽高比 0.4..2.5、亮度 35..225、梯度清晰度阈值 12（通用 fallback 5）；分档为 `pass ≥ 80`、`caution 60..79`、`reject < 60`。`quality_score < 60` 或任一检查不通过时返回真正的 `unable`。
5. **`pain-v3` 双模型集成推理**：DINOv2-S + EfficientNetV2-S，均启用水平翻转 TTA（`tta_flip=true`）与 48 点几何特征（`uses_geom=true`），加权融合后经 Platt 校准输出最终 `pain_score`。
6. **风险分级、Plan A 边界处理与 FGS 生成**：输出 5 项 FGS 评分（0/1/2）、非诊断中文观察说明与自动定位数据，由 worker 持久化。

### 5.2 Manifest 运行时核心参数（以 `manifest.json` 为唯一真源）

- `model_version`: `pain-v3-dinov2_s_reg4-effnetv2_s-ensemble`
- `dataset_version`: `cat-pain-coco-v1-family-grouped`

| 成员模型 | 权重占比 | 输入与归一化 | TTA / 几何 |
|---|---:|---|---|
| `pain_v3_dinov2_s_reg4` (`pain_v3_dinov2_s_reg4_fp16.pt`) | **0.85** | `252×252`，ImageNet mean/std `[0.485,0.456,0.406] / [0.229,0.224,0.225]` | `tta_flip=true`, `uses_geom=true` |
| `pain_v3_effnetv2_s` (`pain_v3_effnetv2_s_fp16.pt`) | **0.15** | `256×256`，mean/std 均为 `[0.5,0.5,0.5]` | `tta_flip=true`, `uses_geom=true` |

- **Platt 校准**：`a = 1.367329`, `b = -1.369983`
- **决策与风险分段阈值**：
  - 疼痛决策阈值：`decision_threshold = 0.20`
  - `low`: `pain_score < 0.13`
  - `medium`: `0.13 <= pain_score < 0.603`
  - `high`: `pain_score >= 0.603`
- **Plan A 减半边界灰区（`abstain_band`）**：
  - `min_margin = 0.03`（即 `|pain_score - 0.20| < 0.03`）
  - `max_model_disagreement = 0.38`（两成员预测分歧 `> 0.38`）
  - **触发行为**：当照片通过画质门控但落入灰区时，**不拒判为 `unable`**，而是返回 `status = "succeeded"` 与正常风险等级、48 点和五项观察，同时将参考置信度钳位至 **`0.48 .. 0.65`**（`max(0.48, min(0.65, 0.65 - 0.17 * uncertainty))`），并在 `explanation`、`next_steps`、`limitations` 中诚实附加温和的自然光复拍对比建议。

> **【源码实况 · 前后端对齐必读】**：目前 `boundary_uncertain`、`abstain_band_triggered`、`base_confidence`、`reference_confidence` 仅保存在本地 provider 内部诊断字典中，**尚未持久化到 `analyses` 表和 `AnalysisOut` 返回体**。小程序若要按 `boundary_uncertain === true` 渲染醒目的“把握度有限”琥珀横幅，需同步做一次小规模后端迁移将该布尔字段透出到 `AnalysisOut`；过渡期可结合 `confidence <= 0.65` 与 `observation.limitations` 提示文案辅助判断。

### 5.3 硬件要求与无 GPU 联调

- **运行环境**：Python 3.12（Docker 基础镜像 `python:3.12-slim`）；`backend/requirements-vision.txt` 声明 `torch==2.14.1`、`torchvision==0.29.1`、`numpy==2.5.3`。
- **设备选择与 OOM 保护**：`LocalVisionProvider` 自动优先 `cuda → mps → cpu`；仅在发生 CUDA OOM 时释放显存并对当前请求单次降级 CPU 重试。
- **实测参考性能**（历史验证机 RTX 3060 Laptop 6 GB VRAM / AMP fp16，仅分类器 warm 耗时，不含 HTTP/检测/关键点）：CUDA 约 **68.8 ms/face**，CPU 约 **391.4 ms/face**。生产 GPU 部署建议至少预留 **6 GB+ 显存**；纯 CPU 仅适合低并发开发。
- **无 GPU 前端/小程序联调**：设置 `contract-demo` provider 即可零 GPU 跑通完整接口契约（返回 `simulated: true` 样例）。

---

## 6. 前端交互与吉普赛多色视觉设计体系

### 6.1 美学核心原则（v3.1 "Bohemian Cat Caravan · Tarot Botanical Journal"）

1. **多色莫兰迪水彩宝石底，丰富绝不眼花**：每个页面拥有独立的低饱和水彩宝石渐变画布（`data-mood`），卡片底色和谐区分；**宝石色仅用于背景与卡底，绝不做正文色**。
2. **高对比墨色阅读体验**：正文统一深森林墨 `--pm-ink: #1D2A26`，在所有宝石底色上均达 WCAG AA 对比度。
3. **焦点立绘克制**：每屏 **2～3 个焦点立绘**，其余以圆形小贴纸 `.pm-gypsy-sticker` 点缀；摩洛哥花砖带仅作 **6～10 px** 细饰边。
4. **统一装饰语言**：古铜黄铜双线边框 + 虚线内框 + 新月双星徽饰 + 衬线手记标题 + 横格线照护便签。
5. **100% 系统字体栈**：零 Webfont 下载阻塞，首屏冷启动极快。

### 6.2 精确颜色 Token（摘自 `design-tokens.css`）

#### 基础画布、品牌与墨色

| 分类 | Token | 色值 | 用途 |
|---|---|---|---|
| 画布与表面 | `--pm-bg` / `--pm-surface` / `--pm-surface-subtle` / `--pm-surface-sunken` | `#F7EFE2` / `#FDF9F2` / `#F3E8D6` / `#E9DBC4` | 羊皮纸底 / 象牙卡面 / 输入框 / 骨架屏 |
| 品牌主色 | `--pm-primary` / `-hover` / `-press` / `-wash` | `#1D5652` / `#154440` / `#0F3532` / `#E3EEEA` | 深孔雀绿主按钮与高亮态 |
| 品牌辅色 | `--pm-accent` / `-hover` / `-wash` | `#C66A48` / `#A5522F` / `#F9E8DC` | 温暖赤陶点缀 |
| 墨色层级 | `--pm-ink` / `-secondary` / `-muted` / `-faint` | `#1D2A26` / `#3D4C47` / `#66675E` / `#B3BAB6` | 主文 / 次文 / 辅助说明 / 禁用态 |
| 吉普赛金属与点缀 | `--pm-brass` / `--pm-brass-deep` / `--pm-forest` / `--pm-saffron` / `--pm-mulberry` / `--pm-rose` | `#C49245` / `#9C7030` / `#173F3C` / `#D69A42` / `#7B3E54` / `#C98A86` | 黄铜框线 / 衬线标题 / 藏红花 / 梅紫 / 干玫瑰 |
| 临床 4 态风险色 | low / medium / high / unable（主色 / 底色 / 边线） | low `#3A7A63/#E8F5EF/#BFE0D2`；medium `#B5721E/#FDF3E1/#F1D5A6`；high `#BE483E/#FBEBE9/#F0C3BE`；unable `#5C6975/#EEF1F4/#CDD4DB` | 风险药丸、Hero、质检状态 |
| 取景器 | `--pm-viewfinder` / `--pm-viewfinder-ink` | `#1B231F` / `#F4F1EA` | 48 点叠加画布深色底 |

#### 页面级多色宝石画布（`data-mood`）

每页由 `linear-gradient(172deg, mood-a 0%, mood-base 34%, mood-b 66%, mood-c 100%)` 叠加柔和四角光晕构成：

| `data-mood` | 对应页面 | `mood-a` | `mood-base` | `mood-b` | `mood-c` | 视觉意象 |
|---|---|---|---|---|---|---|
| `saffron` | 观察（默认） | `#F7E3C2` | `#F9EFE1` | `#D7ECE8` | `#F4DDD3` | 暖阳藏红花 + 绿松石绿洲 + 赤陶 |
| `peacock` | 记录 | `#DDEDE8` | `#EEF2EA` | `#F3EAD8` | `#E8DFEE` | 孔雀鼠尾草 → 羊皮纸 → 星夜薰衣草 |
| `rose` | 我的、档案编辑 | `#F5E2DE` | `#F8EEE6` | `#F7EBDA` | `#ECE0EB` | 摩洛哥玫瑰 → 琥珀 → 梅紫庭院 |
| `twilight` | 观察页分析中 | `#D6E8E5` | `#EEF0EA` | `#F3E6CB` | `#DFE6EC` | 天体孔雀暮色（分析卡片顶部深孔雀夜空 `#1C4744 → #FAF6EE`） |
| `result-low` | 结果 · 低信号 | `#DCEFE6` | `#F4F1E4` | `#F8E8C6` | `#E4F0EA` | 暖阳安稳绿金 |
| `result-medium` | 结果 · 中等信号 | `#F9E6C2` | `#FAF0E2` | `#F5DED2` | `#F8EAD3` | 柔光琥珀杏橘 |
| `result-high` | 结果 · 较高信号（【源码实况】当前 `unable` 也复用此色） | `#ECE0EA` | `#F6EEE8` | `#F7E6C9` | `#EFE2EC` | 沉稳梅紫黄铜（【小程序建议】为 `unable` 单独增加中性石板 `result-unable`） |

#### 人类年龄生命阶段色卡（`data-age-mood`）

| 阶段 | 月龄 | 渐变背景 | 边框 | 贴纸 |
|---|---|---|---|---|
| `turquoise` | `< 36 月` | `140deg, #DDEFEB → #FCEEDB` | `rgba(29,86,82,0.3)` | `kitten` |
| `saffron` | `36–83 月` | `140deg, #FBEBCB → #F7DED3` | `rgba(198,106,72,0.34)` | `grooming` |
| `plum` | `≥ 84 月` | `140deg, #EEE1EC → #F6EAD2` | `rgba(123,62,84,0.3)` | `senior` |

### 6.3 字体体系（含 `57edb1c` 字号放大 16px → 17px）

- **字体栈**：
  - 正文无衬线：`"PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans SC", -apple-system, sans-serif`
  - 标题/手记衬线：`"Songti SC", "STSong", "Noto Serif CJK SC", "Source Han Serif SC", Georgia, serif`
  - 品牌/大数字：`Georgia, "Times New Roman", serif`
- **字号阶梯**（`57edb1c` 将根字号由 `16px` 调整为 `106.25% = 17px`，body 为 `0.875rem = 14.88px`）：

| Token | Web rem | 实际渲染 px（根 17px） | **【小程序建议】px** | 对应 750rpx |
|---|---:|---:|---:|---:|
| `--pm-text-2xs` | 0.6875 | 11.69 | **12px** | 24rpx |
| `--pm-text-xs` | 0.75 | 12.75 | **13px** | 26rpx |
| `--pm-text-sm` | 0.8125 | 13.81 | **14px** | 28rpx |
| body 正文 | 0.875 | 14.88 | **15px** | 30rpx |
| `--pm-text-md` | 0.9375 | 15.94 | **16px** | 32rpx |
| `--pm-text-lg` | 1.0625 | 18.06 | **18px** | 36rpx |
| `--pm-text-xl` | 1.25 | 21.25 | **21px** | 42rpx |
| `--pm-text-2xl` | 1.5 | 25.50 | **25px** | 50rpx |
| `--pm-text-3xl` | 1.875 | 31.88 | **32px** | 64rpx |
| `--pm-text-4xl` | 2.375 | 40.38 | **40px** | 80rpx |

- **【源码实况】硬编码 px 衬线字号**（未随 `106.25%` 缩放，小程序移植需按需对齐）：顶栏斜体标题 `19px`、主标题 `34px`、主按钮 `--hero` `18px`、结果标题 `24px`、便签/手记段落 `14.5px`（行高 `1.8～2.0`）、Tab 标签 `11px`、质检仪表数字 `50px`。
- **【小程序建议】**：在 `app.wxss` 的 `page {}` 定义 `--pm-*` 变量；**字号优先使用 `px`（防止大屏机过度放大及与微信字体设置双重叠加），间距/圆角/卡片宽使用 `rpx`（基线 390px 宽：`1px ≈ 1.923rpx`，按 375 设计稿则 `1px = 2rpx`）；禁止在 WXSS 中依赖 `rem`**。

### 6.4 标志性组件与反闪烁 `setData` 规范

- **组件兼容注意**：
  - **塔罗拱门画框**：`border-radius: 999px 999px 14px 14px` + 黄铜外框 + 多层 `box-shadow` 实现双线效果；Skyline 渲染器不支持伪元素虚线时改用嵌套 `<view>`。
  - **风险药丸与 CSS 兼容**：Web 端使用了 `color-mix()`、`:has()`、`mask-image`、`backdrop-filter`；小程序 iOS 旧版 WebView 与 Skyline 均可能失效，**须提前替换为预计算 `rgba` 与显式 class 名**。
  - **底部悬浮 TabBar**：必须采用 `app.json` `"custom": true` + `custom-tab-bar/`，距离底部 `calc(12px + env(safe-area-inset-bottom))`，高 `64px`，圆角 `22px`，激活态配孔雀绿高光与底部 `✦` 黄铜星。
- **反闪烁状态更新（核心性能护栏）**：
  - Web 端分析轮询时绝不重建 `#app`，仅原地更新 4 步状态文本与进度条宽度（分析全程 DOM remount = 0）。
  - 小程序必须使用**精确路径 `setData`**，严禁整对象覆盖，且分析卡与拍照卡用 `hidden` 切换而非 `wx:if` 销毁重建：

```js
// 推荐：仅更新变化字段，静态星光动画节点与图片节点完全不参与 diff
const patch = {}
if (prev.step !== next.step)   patch['analyzing.step'] = next.step
if (prev.story !== next.story) patch['analyzing.story'] = next.story
if (prev.pct !== next.pct)     patch['analyzing.pct'] = next.pct
next.steps.forEach((s, i) => {
  if (prev.steps[i].state !== s.state) patch[`analyzing.steps[${i}].state`] = s.state
})
if (Object.keys(patch).length) this.setData(patch)
```

---

## 7. 14 幅原创吉普赛立绘清单与 2MB 主包拆分方案

### 7.1 资产全量盘点（`assets/gypsy/`，已实测尺寸与字节数）

| # | key | 文件名 | 尺寸 W×H | 大小 (KB) | 画面内容 | 出现位置 | 框型 |
|---:|---|---|---|---:|---|---|---|
| 1 | `hero` | `hero-caravan-cat.jpg` | 960×720 | 128.0 | 流苏围巾虎斑猫与摩洛哥灯 | 观察页「今日肖像」（首屏高优） | arch |
| 2 | `onboard` | `onboard-oracle-cat.jpg` | 960×960 | 125.9 | 藤篮蓝眼小猫与新月星星 | 无猫快速建档引导 | arch |
| 3 | `capture` | `capture-frame-cat.jpg` | 960×960 | 182.5 | 月相花环中端坐银虎斑猫 | 观察页拍照引导小模特 | bare |
| 4 | `analyzing` | `analyzing-celestial-cat.jpg` | 960×960 | 149.4 | 月相拱门下闭眼蓝灰猫 | 分析中暮色仪式卡片 | bare |
| 5 | `calm` | `result-calm-cat.jpg` | 960×720 | 201.3 | 阳光刺绣垫安睡橘猫与茶杯 | 结果页 `low` 照护便签头图 | wide |
| 6 | `watch` | `result-watch-cat.jpg` | 960×720 | 88.1 | 新月下裹织毯灰白猫 | 结果页 `medium/high/unable` 头图 | wide |
| 7 | `records` | `records-journal-cat.jpg` | 960×540 | 122.4 | 趴在手记与星盘旁的三花猫 | 记录页「月相日记」横幅 | wide |
| 8 | `gallery` | `me-gallery-cat.jpg` | 960×540 | 159.4 | 摩洛哥阳台布偶与橘猫 | 我的页「猫咪画册」横幅 | wide |
| 9 | `tea` | `sticker-tea-cat.jpg` | 960×960 | 205.9 | 穿孔雀绿马甲捧茶胖橘猫 | 观察页「今日照护灵感」贴纸 (76px) | sticker |
| 10 | `kitten` | `sticker-kitten-play.jpg` | 960×960 | 163.3 | 扑毛线球小奶猫 | 人类年龄卡(<36月) & 画册角标 | sticker |
| 11 | `senior` | `sticker-senior-sage.jpg` | 960×960 | 215.1 | 戴黄铜圆眼镜梅紫披肩老猫 | 人类年龄卡(≥84月) & 画册角标 | sticker |
| 12 | `grooming` | `sticker-grooming-cat.jpg` | 960×960 | 178.6 | 戴野花花冠三花猫 | 今日旅车小签(40px) & 壮年年龄卡 | sticker |
| 13 | `hammock` | `empty-hammock-cat.jpg` | 960×540 | 179.3 | 橄榄树彩色吊床睡猫 | 今日小憩条 & 记录空态 | wide |
| 14 | `tiles` | `tapestry-tile-band.jpg` | 960×540 | 229.8 | 摩洛哥花砖与基里姆织纹带 | 顶栏/卡片 6–8px 细饰边 | CSS 背景 |
| | | **合计** | | **2,329.2 KB (≈ 2.27 MB)** | | | |

> 另有轻量 SVG：`assets/brand/logo-mark.svg`、`assets/fgs/fgs-{ear,head,muzzle,orbital,whisker}.svg`、`assets/icons/*.svg`（37 个）。注意 WXML **不支持直接内联 `<svg>`**，图标需转为 PNG/SVG 文件或 `data:image/svg+xml;base64` 交由 `<image>` 渲染。

### 7.2 微信小程序 2 MB 主包拆分策略（【小程序建议】）

由于 14 张立绘总计 **2.27 MB**（直接超主包上限）且 WXSS **禁止本地路径 `background-image`**，推荐如下 3 层落地方案：

1. **全量上 CDN/COS（HTTPS + 版本哈希）**：全部 14 张原图转为 WebP/渐进 JPG 托管在 CDN，所有 `<image>` 配 `lazy-load` + 固定宽高比羊皮纸底占位（`#F6EEE1` / `#FBF4E7`），并在 `binderror` 时优雅降级隐藏立绘、保留文字不崩布局。
2. **花砖饰带专项处理**：`tapestry-tile-band.jpg` 在界面中仅露出顶部 8px 细条，建议裁切一条 `160×8` 或 `320×16` 的极小横向切片（仅数 KB）转 Base64 写入 WXSS，或直接使用 CDN URL。
3. **4 张贴纸专用缩略图**：`tea`/`kitten`/`senior`/`grooming` 实际渲染仅 34～76px，额外导出 `192×192`（3x 屏）WebP 缩略图（单张约十余 KB），可大幅加速加载或按需放回主包；`analyzing` 立绘在点击“开始分析”前预先调用 `wx.getImageInfo` 预热缓存。

---

## 8. 48 点面部关键点叠加层（Web → 小程序 Canvas 2D）

### 8.1 坐标协议与分组规范

- **数据读取路径**：依次回退 `row.observation.localization` → `row.automatic_localization` → `row.localization`。
- **坐标换算公式**：`box = [x1, y1, x2, y2]` 为原图（已 EXIF 转正）像素坐标；`points` 为 48 对 `[px, py]`，取值 `[0..1]`（`coordinate_space: "face_box_normalized"`）：
  $$\text{origX} = x_1 + p_x \cdot (x_2 - x_1), \qquad \text{origY} = y_1 + p_y \cdot (y_2 - y_1)$$
- **3 组配色（CatFLW 48 点）**：
  - **眼部（16 点）**：索引 `1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 36, 37, 38, 39, 40, 41` → 杏色 `#F4CDA5`
  - **耳部（10 点）**：索引 `22–31` → 香槟金 `#E9B872`
  - **口鼻/胡须/其余（22 点）**：其余索引 → 赤陶 `#E08A62`
- **人脸框视觉**：框外柔和暗角 `rgba(20,28,24,0.16)` + 象牙白外描边 `rgba(255,250,240,0.92)` + 深绿主框 `#2F6B57` + 四角黄铜 L 形角标 `#C8A26A`（角长 `min(bw, bh) * 0.16`）；每个关键点带深色投影与白色 1.2px 细描边。
- **【源码实况】**：Web 源码**只画点与人脸框，不画骨架连线，且当前无隐藏/显示开关**。小程序【建议】增加「显示/隐藏 48 点」切换按钮；若产品未来希望增加连线，须先与算法确认 CatFLW 拓扑边表。

### 8.2 小程序 `<canvas type="2d">` 零偏移实现要点

**核心铁律**：严禁使用 `<image mode="aspectFit">` + 绝对定位圆点叠加（屏幕留白和 iOS/Android EXIF 方向差异会导致严重错位），必须使用 `<canvas type="2d">` 同画布合成：

1. **图片来源**：刚拍完用本地 `tempFilePath`；历史结果页用 `wx.downloadFile({ url: '/api/v1/media/{id}/image', header: { Authorization } })` 拉取服务端已 EXIF 转正的图，彻底消除各机型相机方向差异。
2. **DPR 高清缩放**：`canvas.width = Math.round(cssW * dpr)`、`canvas.height = Math.round(cssH * dpr)`、`ctx.scale(dpr, dpr)`，后续线宽与点半径直接用 CSS px（点半径 `3.4`、白描边 `1.2`、框主线 `1.5`、黄铜角标 `2.2`）。
3. **缩放系数换算**（同时适配本地图与后端 `image_width/height` 尺寸差异）：
   ```js
   const s  = Math.min(cssW / info.width, cssH / info.height)
   const ox = (cssW - info.width * s) / 2
   const oy = (cssH - info.height * s) / 2
   const kx = (info.width  / loc.image_width)  * s
   const ky = (info.height / loc.image_height) * s
   const X  = x => ox + x * kx
   const Y  = y => oy + y * ky
   ```
4. **同层渲染与分享导出**：`type="2d"` 支持同层滚动，**禁用已废弃的 `canvas-id` 接口**。如支持保存分享卡，须在同画布追加“仅供日常观察参考，不是诊断”字样，且避免放大突出风险等级。

---

## 9. 文案、「人类年龄小惊喜」与情感化设计指南

### 9.1 「人类年龄小惊喜」算法与阶段文案

源自 AAHA/AAFP 猫龄换算表（`ui-kit.js` 中 `catHumanAge` / `LIFE_STAGES` 可直接作为纯函数移植）：
- `0–12 月`：按锚点 `[[0,0],[1,1],[2,3],[3,4],[4,6],[5,8],[6,10],[9,13],[12,15]]` 分段线性插值；
- `12–24 月`：`15 + (m - 12) * 9 / 12`；
- `> 24 月`：`24 + (m / 12 - 2) * 4`（四舍五入，且 `m > 0` 时至少为 1）。

| 月龄 | 阶段标题 | 徽章 | 对应贴纸/主题 | 温暖文案模板（`{name}` 替猫名） |
|---|---|---|---|---|
| 0–5 | 奶猫期 | 奶呼呼 | `kitten` / `turquoise` | `{name} 还是奶呼呼的幼儿园小团子，对世界充满好奇，每次呼噜都在向你撒娇呀。` |
| 6–11 | 幼猫成长期 | 小机灵鬼 | `kitten` / `turquoise` | `相当于人类初中生，{name} 正是爱探险、爱黏人、精力旺盛的小机灵鬼~` |
| 12–35 | 活力青年期 | 青春正好 | `kitten` / `turquoise` | `活力满满的大学生年纪！{name} 跑酷、巡逻、霸占键盘，都是青春正当时的证明。` |
| 36–83 | 优雅壮年期 | 沉稳可靠 | `grooming` / `saffron` | `稳重体面的职场精英猫，{name} 外表偶尔高冷，心里其实把你当成全世界最靠谱的依靠。` |
| 84–131 | 温柔熟龄期 | 从容温柔 | `senior` / `plum` | `{name} 步入从容温和的熟龄时光，更偏爱安静晒太阳和陪在你身边，定期记录日常变化会很安心哦。` |
| ≥ 132 | 珍贵老年期 | 老宝贝 | `senior` / `plum` | `{name} 已经陪你走过相当于人类 {humanAge} 岁的温柔岁月，是值得捧在手心的老宝贝，平时多留意关节、食欲和舒适度吧。` |

### 9.2 语气护栏与现存待修文案

- **坚持原则**：温暖真诚、克制自然、落地可执行（结合猫名、生命阶段与真正得分 `>=1` 的面部部位）；“看不清不是坏消息，只是这一页先留白”；高风险便签结尾不忘关怀主人“也请记得照顾好你自己”。
- **严格禁止**：
  - 冰冷机器报错（如 `检测结果：等级3`、`500`）→ 全部映射为友好人话；
  - 矫情抒情与感叹号轰炸（吉普赛意象仅放 eyebrow/立绘字幕，不侵入结论正文；结论句一律句号收尾）；
  - 医学诊断措辞（“确诊/患有/疼痛概率 87%”）；
  - 冷硬审判词（“拒判/拒绝分析”）。
- **【源码实况 · 小程序顺手修正】**：
  1. Web 端 `app.js` 试用说明中残留两处「合理拒判」字样，小程序应统一改为「照片看不清、暂不评分也会计一次，技术故障不扣次」。
  2. 眼眶部位在结果页写「眼眶收紧」、在 `ui-kit.js` 写「眼眶收缩」，小程序请统一为「眼眶收紧」。

### 9.3 FGS 五项日常观察对照表

| 部位 | 0 · 放松 | 1 · 轻微 | 2 · 明显 |
|---|---|---|---|
| 耳朵位置 | 耳朵像两片竖起的小帆，安静地朝向前方。 | 耳朵稍稍向两侧打开，像在分神听远处的声音。 | 耳朵向两侧压低、贴平，整个人都在用力。 |
| 眼眶收紧 | 眼睛圆润放松，眼周没有用力。 | 眼睛半眯着，像午后有些犯困。 | 眼睛眯成一道细缝，眼周明显绷着劲。 |
| 口鼻紧张 | 口鼻圆润柔软，嘴角自然放松。 | 口鼻轮廓变得略平，像轻轻抿着嘴。 | 口鼻被拉长绷紧，脸颊显得僵硬。 |
| 胡须变化 | 胡须柔软地向两侧弯垂。 | 胡须稍稍变直，微微向前探。 | 胡须僵直地朝前方聚拢。 |
| 头部位置 | 头抬得比肩膀高，姿态舒展。 | 头和肩膀差不多齐平，有些提不起精神。 | 头垂到肩线以下，身体向内收拢。 |

> **未拍清项处理**：日常说明固定为「这个部位这次没有拍清楚，本项先留白。」，严禁按 0 分计入。

---

## 10. 微信小程序架构、API 迁移、登录与审核避坑手册

### 10.1 技术栈选型与目录建议

| 方案 | 优势 | 劣势 | 推荐度 |
|---|---|---|---|
| **原生 WXML/WXSS + TypeScript** | 零框架运行时，最省 2MB 主包空间；Canvas 2D / 自定义 TabBar / 隐私 API 一手支持；`setData` 路径更新完全可控；可直接复用 `ui-kit.js` 全部纯函数 | 仅限微信生态 | **强烈推荐** |
| uni-app (Vue 3) | 支持多端打包、Vue 团队易上手 | 运行时占包体，Canvas/隐私需条件编译 | 备选（仅有多端需求时） |
| Taro (React) | React 生态成熟 | 运行时最重，2MB 主包与低端机性能压力最大 | 不推荐 |

推荐开启 `"lazyCodeLoading": "requiredComponents"`，并采用「3 个 Tab 在主包 + 结果页/档案编辑/隐私全文放分包」结构：
```text
miniprogram/
├─ app.ts / app.json / app.wxss        # page{} 定义全部 --pm-* 变量（展开为 px/rpx）
├─ config.ts                           # 备案 HTTPS apiBaseUrl 与 cdnBase
├─ custom-tab-bar/                     # 悬浮羊皮纸 3-Tab 栏
├─ core/                               # api.ts / upload.ts / poller.ts / store.ts / privacy.ts
├─ kit/                                # 直接移植自 ui-kit.js 的纯函数与文案常量
├─ components/                         # gypsy-art / human-age-card / quality-gate / analyzing-card / risk-hero / care-note / fgs-card / landmark-canvas / trend-chart / disclaimer
├─ pages/{observe,records,me}/         # 3 个主包 Tab 页
└─ subpackages/{result,profile,legal}/ # 分包页面
```

### 10.2 Web → 微信小程序 API 迁移对照表

| Web 实现 | 微信小程序对应方案 | 关键坑点与注意事项 |
|---|---|---|
| `fetch` + `AbortController` | `wx.request`（返回 `RequestTask.abort()`） | 显式设置 `timeout`（建议 20000ms），所有业务异常映射友好中文 |
| `<input type="file">` | `wx.chooseMedia({ count:1, mediaType:['image'], sizeType:['compressed'] })` | 校验 `size <= 8 * 1024 * 1024`（8 MiB）及 JPG/PNG/WebP 后缀 |
| `getUserMedia` 实时取景 | `<camera device-position="back">` + `CameraContext.takePhoto` | 须声明 `scope.camera` 与隐私协议 |
| 预签名 `PUT` 原始二进制上传 | **方式 A**：`FileSystemManager.readFile` 读出 `ArrayBuffer` + `wx.request({ method:'PUT', data: arrayBuffer, header:{'Content-Type': mime} })`<br>**方式 B**：后端增加 multipart `POST` 上传端点或 COS POST policy 后使用 `wx.uploadFile` | **`wx.uploadFile` 只能发 multipart POST，不能直接调当前 `PUT /media/{id}/content`**；所选方式对应的域名须加入对应微信白名单 |
| 鉴权读取原图 `Blob` | `wx.downloadFile({ url, header:{Authorization} })` → `tempFilePath` | 需配置 `downloadFile` 合法域名 |
| `localStorage` | `wx.getStorageSync` / `setStorageSync` | 单 key ≤ 1MB、总计 ≤ 10MB，仅存 token 与轻量 UI 缓存，猫档案与历史必须走服务端 |
| `setTimeout` 轮询 | 放入 `core/poller.ts` 全局单例 | **小程序切后台约 5s 后 JS 定时器挂起**，务必在页面 `onShow` 时立即补拉一次 `GET /analyses/{id}` |
| `<canvas>` / 内联 SVG 图表 | `<canvas type="2d">`（48 点与趋势图）；小图标用文件或 `data:image/svg+xml;base64` | 禁用旧版 `canvas-id`；WXML 不支持内联 `<svg>` |
| 底部安全区 | WXSS `env(safe-area-inset-bottom)` 或 `wx.getWindowInfo().safeArea` | 悬浮 TabBar 底部必须留出安全区与内容底边距 |

### 10.3 微信身份（`wx.login`）与多租户改造顺序

1. **后端新增微信登录接口**（例如 `POST /api/v1/auth/wechat`）：接收小程序 `wx.login()` 拿到的临时 `code`，由后端通过 HTTPS 调用微信 `code2Session` 换取 `openid`（`openid` 与 `session_key` **绝不回传前端、不落日志、不进埋点**）。
2. **数据库迁移**：新增 Alembic 迁移 `0012`，为 `users` 表增加唯一索引列 `wechat_openid`。
3. **复用现有会话与隔离**：根据 `wechat_openid` 查找或创建 `User`（支持将已有 `guest` 游客记录无缝绑定升级），直接复用现有 `SessionTokensOut`（Bearer access/refresh token）与全部 `user_id` 级联隔离逻辑；严禁信任客户端传入的 `user_id`。
4. **退出与销号清理**：用户退出登录或执行 `DELETE /api/v1/me`（带 `X-Confirm-Delete: DELETE`）时，彻底清空小程序本地存储的 token 与缓存。

### 10.4 微信审核、域名与隐私合规避坑清单

1. **类目与文案红线（防驳回）**：
   - 选择**非医疗**类目（如「工具 > 信息查询/效率」「生活服务 > 宠物（非医疗）」「教育/科普」等，以 MP 后台实时可选为准）；**严禁**勾选宠物医疗类目，或在小程序名称、简介、提审截图中出现“医疗、诊断、诊疗、问诊、处方”。
   - 提审截图优先展示「观察页」「低风险结果页」「人类年龄小惊喜」及清晰的「医疗免责声明」。
2. **隐私保护指引（防接口直接报错 errno 112）**：
   - 在微信公众平台配置《用户隐私保护指引》，如实申报：**相册选图**、**摄像头**、**微信登录信息**、以及（若做分享卡）**保存到相册**。
   - 接入 `wx.requirePrivacyAuthorize` 与 `wx.onNeedPrivacyAuthorization` 自定义弹窗，提供 `<button open-type="agreePrivacyAuthorization">` 与 `wx.openPrivacyContract`。
   - 保留应用内「单次分析授权（必选）」+「匿名改善 AI（默认关闭）」+「删除单条/删猫/删除全部个人数据」完整闭环。
3. **域名与内容安全**：
   - 生产环境必须使用 **中国大陆已完成 ICP 备案的正式 HTTPS 域名**（TLS 1.2+、完整证书链、默认 443 端口），并在 MP 后台配置 `request`、`uploadFile`、`downloadFile` 合法域名。**严禁在正式版写入 IP、`localhost` 或 cpolar/NATAPP 临时隧道地址**。
   - **【小程序建议】**：后端在接收用户上传图片和猫名/备注时，接入微信内容安全接口 `security.mediaCheckAsync` 与 `msgSecCheck`，命中违规内容直接拒绝入库。

### 10.5 推荐分阶段交付路线

- **Phase 1（MVP 闭环）**：原生 TS 骨架 + `app.wxss` 精确 Token + 自定义 3-Tab + 移植 `kit/` 纯函数 + 观察页（快速建档/拍照/8 项质检/零闪烁分析中）+ 分包结果页（48 点 Canvas 2D / FGS 五项 / 照护便签 / 反馈 / 免责声明）+ 14 立绘 CDN 化；对接 `/api/v1/*` 真后端。
- **Phase 2（云端与多用户）**：上线 `wx.login` + `code2Session` + 备案 HTTPS 域名 + PostgreSQL/MySQL + COS 私有存储；补齐记录页（趋势图 Canvas 2D、基线进度、筛选、游标分页、下拉刷新）与我的页（多猫画册、档案分包编辑、数据删除）。
- **Phase 3（打磨与提审）**：iOS/Android 真机矩阵与弱网超时测试、隐私弹窗与内容安全联调、类目与免责声明自查、体验版灰度并提审发布。

---

## 11. 本地开发、生产部署与上线验收门禁

### 11.1 本地联调与容器化部署

- **一键开发启动**（同时拉起 API 8000 与同源 Web/代理 5173）：
  ```bash
  python scripts/run_dev.py --lan
  ```
  可选 `--api-port 8000`、`--web-port 5173`；`--browse-only` 模式仅允许浏览并拒绝新分析。
- **生产 Docker Compose**：使用 `backend/Dockerfile` 与 `backend/docker-compose.yml` 编排 API、Web、PostgreSQL、Redis 内网通信，仅暴露单一 HTTPS 网关；环境变量均由部署平台注入，禁止把含值 `.env` 提交进仓库。
- **GPU 容器提示**：Docker Compose 不会自动启用 GPU，宿主机须安装匹配驱动与 NVIDIA Container Toolkit，显式声明 GPU device reservation 后通过 `GET /api/v1/capabilities` 验证 `device: "cuda"` 与真实推理成功。
- **cpolar / NATAPP 定位**：仅限开发演示，不可用于微信小程序正式发布。

### 11.2 自动化测试与上线终验门禁

| 套件 | 执行命令 | 历史已验证基线 |
|---|---|---|
| 后端单测与集成 | `pytest`（在 `backend/` 虚拟环境） | 191～193 passed（交付前须在干净环境全量重跑全绿） |
| 前端纯逻辑单测 | `node --test tests/*.test.js` | 127 passed |
| 商业红队 E2E 门禁 | `python scripts/e2e_commercial_gate.py` | 34/34 PASS（390×844 与 1440×900 双端，分析等待预算 120s） |

**微信小程序上线前强制门禁**：
1. **包体门禁**：小程序主包严格 `< 2 MB`，14 张立绘全走 HTTPS CDN，无加载破图或布局抖动。
2. **安全与脱敏门禁**：Git 索引、镜像层、前端包与日志中零令牌、零 `.db` 文件、零个人隐私路径。
3. **真机全链路门禁**：iOS / Android 真机连接备案 HTTPS 正式域名，完整跑通 `wx.login` → 建猫（人类年龄卡片）→ 选图/拍照（8 MiB & MIME 校验）→ 质检（pass/caution/reject）→ 预留上传 → 后台切换后轮询恢复 → 结果页（48 点零偏移、Plan A 低置信展示、`unable` 温和留白、反馈）→ 历史/趋势 → `DELETE /api/v1/me` 账户删除。
4. **合规门禁**：隐私弹窗可正常触发与拒绝，非医疗定位贯穿全站，无“拒判/确诊”等禁词。

---

## 12. 关键风险登记表（前后端联合盘点）

| 编号 | 风险点 | 影响 | 缓解方案 |
|---|---|---|---|
| **R1** | 14 张立绘共 2.27 MB 超过主包 2 MB 上限 | 小程序无法打包上传 | 全量迁移至 HTTPS CDN；4 张贴纸导出 192×192 缩略图；花砖带裁 160×8 切片转 Base64 |
| **R2** | 现有 `miniprogram/` 原型调旧 `/predict`、限 15MB、存本地缓存 | 与当前 `/api/v1` 完全不兼容 | 彻底按本文档重写，仅参考 `project.config.json` 并更换正式 AppID |
| **R3** | 预留上传为原始二进制 `PUT`，与 `wx.uploadFile`（multipart POST）不兼容 | 上传直接失败 | 用 `readFile(ArrayBuffer)` + `wx.request(PUT)`，或后端新增 multipart/COS POST 上传接口 |
| **R4** | Plan A 的 `boundary_uncertain` 目前未透出到 `AnalysisOut` | 小程序无法直接据此弹显式横幅 | 优先扩展后端 `models/schemas` 迁移透出该字段，或过渡期结合 `confidence <= 0.65` + `limitations` 展示 |
| **R5** | 微信切后台约 5s 后挂起 JS 定时器 | 轮询分析进度停滞 | 使用全局单例轮询器，并在页面 `onShow` 时立即补查 `GET /analyses/{id}` |
| **R6** | 48 点用 `<image>` + 绝对定位叠加 | `aspectFit` 留白与 EXIF 旋转导致点位漂移 | 强制采用 `<canvas type="2d">` 单画布先绘服务端转正图再绘点（§8.2） |
| **R7** | 轮询中整对象 `setData` | 分析中卡片反复闪烁、星光动画重启 | 严格路径局部 `setData` + `hidden` 保持节点（§6.4） |
| **R8** | WXSS 不支持本地 `background-image`、`color-mix()`、`:has()`、`mask-image` | 花砖饰带消失或 iOS/Skyline 样式异常 | 改用 CDN/Base64、预计算 `rgba`、显式 class 切换 |
| **R9** | 大量硬编码 `px` 衬线字号不随 `106.25%` 缩放，且 `rpx` 字号易过度缩放 | 各机型字号层级错乱 | 按 §6.3 表统一在 `app.wxss` 中以 `px` 定义字号变量、以 `rpx` 定义间距 |
| **R10** | `unable` 页复用 `result-high` 梅紫画布、残留「合理拒判」及「眼眶收紧/收缩」不统一 | 情绪偏重或口径不一致 | 新增中性 `result-unable` 主题，统一为「暂不评分」与「眼眶收紧」 |
| **R11** | 未配置隐私协议或误选医疗类目 / 含“诊断”措辞 | 相机相册接口报错（errno 112）或审核驳回 | 按 §10.4 配齐隐私弹窗、非医疗类目、ICP 备案 HTTPS 与内容安全检查 |
| **R12** | 本地开发遗留未跟踪 `backend/petmind.db-wal` / `-shm` | 误用 `git add -A` 可能污染仓库 | `.gitignore` 补齐 `*.db-wal`/`*.db-shm`，提交前必查 `git status --short` |

---

*本文档基于 `PetMind` 分支 `feat/petmind-complete-v1`（`57edb1c`）全栈代码核对生成，可直接作为微信小程序接任开发、UI 还原、后端对接与上线提审的唯一基准参考。*
