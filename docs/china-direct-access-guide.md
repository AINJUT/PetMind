# PetMind 中国大陆免 VPN 直连访问与部署指南（实测版）

> **零水分说明**：本指南中的所有网络结论均基于 **2026-12-11** 在真实中国大陆宽带环境（**中国江苏南京 · 中国联通 `122.96.14.224`**）下的实测数据。测试已显式绕过本机 HTTP 代理（`127.0.0.1:7897`）与 Clash Meta TUN（`198.18.0.1`），通过源网卡绑定（`--interface 192.168.10.114`）+ 阿里云 DoH（`223.5.5.5`）完成。**任何直连超时或丢包严重的海外方案，本指南均明确标注为不推荐。**

---

## 0. 前端免 VPN 审查结论

已对前端全部资源（`index.html`、`style.css`、`design-tokens.css`、`ui-kit.js`、`app.js`、`api-client.js`）进行外链扫描：

- **0 个 Google Fonts 字体外链**（全部使用系统本地字体栈）
- **0 个海外 CDN 脚本 / 样式 / 图标库**（全部采用本地文件与内联 SVG）
- **0 个境外统计或遥测 SDK**
- 页面运行期间的唯一网络通信是访问自身同源 API（`/api/v1/*`）。只要入口地址在国内直连可达，中国大陆手机与电脑打开即为秒开，完全不需要 VPN。

---

## 1. 方案一（最推荐 · 零费用 · 零延迟）：同 Wi-Fi 手机扫码直连

适用场景：电脑与手机连在同一个家庭 / 办公室 Wi-Fi 下，手机无需任何 VPN，直接享受电脑本机 NVIDIA CUDA GPU 跑 `pain-v3` 实机推理。

### 第一步：以局域网同源代理模式启动 PetMind

```powershell
python scripts/run_dev.py --lan
```

> 同源模式通过单端口 `5173` 同时托管静态网页与 `/api/v1/*` 反向代理，手机只需访问一个端口，不触发跨域问题。

### 第二步：放行 Windows 防火墙入站 TCP `5173`（头号拦路虎！）

> **本机实测发现**：当前 Windows 机器的 `WLAN`（`192.168.10.114`）与 `以太网`（`192.168.10.226`）均处于 **`Public`（公用）** 网络配置，Windows Defender 防火墙（Domain / Private / Public）全部为 **ON** 且默认阻止入站 TCP `5173`。这是手机在同 Wi-Fi 下访问 `http://<LAN_IP>:5173` 超时打不开的最常见原因。
> 仅放行 `Private`（专用）在公用 Wi-Fi 配置下仍然会超时！

请以**管理员身份**打开 PowerShell，执行以下**一行命令**放行入站 TCP `5173`：

```powershell
New-NetFirewallRule -DisplayName "PetMind LAN Web (TCP 5173)" -Direction Inbound -Protocol TCP -LocalPort 5173 -Action Allow -Profile Private,Public
```

（若日后不再需要，可一键清理该规则：`Remove-NetFirewallRule -DisplayName "PetMind LAN Web (TCP 5173)"`）

### 第三步：运行扫码助手，手机相机直接扫屏打开

```powershell
python scripts/lan_access_helper.py
```

该纯标准库助手会自动完成：
1. 识别真实局域网 IPv4 地址（如 `WLAN 192.168.10.114`），自动剔除 `127.*`、`169.254.*`、Clash/Mihomo TUN（`198.18.0.1`）以及断开的虚拟/VPN 网卡（如 Sangfor SSL VPN）。
2. 自动检查 Windows 防火墙对当前网卡配置（Private/Public）是否放行 TCP `5173`。
3. 绕过系统代理直连检测 `http://127.0.0.1:5173/`、`http://<LAN_IP>:5173/` 与 `http://<LAN_IP>:5173/api/v1/capabilities`。
4. 在终端直接打印标准 ISO/IEC 18004 二维码，手机自带相机或微信扫一扫即可直接打开。

---

## 2. 方案二：4G/5G 公网免 VPN 访问（实测对比表）

以下全部数据均在**严格绕过代理与 Clash TUN** 的中国大陆联通直连出口（`122.96.14.224`）下实测：

| 候选服务 / 平台 | 归属 | 实测解析 IP（阿里云 DoH） | 免 VPN 直连实测结果 | 结论 |
|---|---|---|---|---|
| **阿里云 (`www.aliyun.com`)** | 中国大陆 | `122.193.246.154` | HTTPS 响应 **70 ms** | **强烈推荐（永久云部署 / FRP 中转）** |
| **Sealos 杭州 (`hzh.sealos.run`)** | 中国大陆 | `223.4.211.186` | HTTPS 200 · **185 ms** | **强烈推荐（国内容器一键部署）** |
| **腾讯云 (`cloud.tencent.com`)** | 中国大陆 | `119.36.225.138` | HTTPS 200 · 1.92 s | **推荐（永久云部署 / FRP 中转）** |
| **DeepSeek API (`api.deepseek.com`)** | 中国大陆 | `61.241.148.62` | HTTPS 响应 **419 ms** | **推荐（若启用云端多模态观察）** |
| **NATAPP (`natapp.cn`)** | 中国大陆 | `112.82.179.18` | HTTPS 200 · 4.31 s | **可用（国内内网穿透）** |
| **SakuraFRP (`www.natfrp.com`)** | 中国大陆 | `123.6.90.108` | HTTPS 200 · 4.60 s | **可用（国内内网穿透）** |
| `www.cpolar.com` | 中国大陆 | `122.193.131.52` | 单次 6.7 s 超时（0 bytes） | 暂不作为首选，使用前请按本地网络自测 |
| `localhost.run` | 海外 (AWS US) | `54.161.197.247` | SSH/22 282 ms；HTTPS 200 但耗时 **5.54 s** | **不推荐主力**（仅应急演示；跨国上传照片慢且不稳定） |
| `pinggy.io` / `a.pinggy.io` | 海外 | `172.236.136.154` | SSH/22 **超时阻断**；SSH/443 1.39 s；HTTPS 2.98 s | **不推荐主力**（免费 60 分钟断线、22 端口不通、延迟高） |
| `api.trycloudflare.com` | 海外 Anycast | `104.16.231.132` | HTTPS 1.74 s | **不推荐主力**（境外 Anycast 晚高峰丢包严重） |
| `serveo.net` | 海外 (DE) | `37.27.37.254` | SSH/22 348 ms；**HTTPS 443 传输 32KB 后超时卡死** | **禁止推荐（直连不可用）** |
| `bore.pub` | 海外 (US) | `159.223.110.159` | **TCP 7835 超时（5s）**；**HTTP 80 超时（6s）** | **禁止推荐（直连被阻断）** |

### 4G/5G 远程访问本机 GPU 的最佳免 VPN 方案

- **推荐组合 A（最稳、可控、低成本）**：租一台最低配国内轻量应用服务器（阿里云 / 腾讯云，年付几十元）运行 `frps` + Nginx HTTPS，本机运行 `python scripts/run_dev.py --lan` + `frpc` 转发本地 `127.0.0.1:5173`。
  - 优点：手机 4G/5G 走国内公网直连（延迟 < 50ms），真正耗算力的 `pain-v3`（DINOv2 + EffNetV2 + SSD + 48点关键点）由本机 NVIDIA CUDA GPU 完成，**无需购买昂贵的云端 GPU**。
- **推荐组合 B（零服务器运维）**：使用国内节点穿透服务 **SakuraFRP (`natfrp.com`)** 或 **NATAPP (`natapp.cn`)** 将本机 `127.0.0.1:5173` 映射为国内可直连的 HTTPS 入口（需按中国法规完成账号实名）。

---

## 3. 方案三：国内云（阿里云 / 腾讯云 / Sealos）Docker 部署实测检查

我们对仓库现有的 `docker-compose.yml`、`backend/Dockerfile` 以及国内直连基础镜像源做了完整审查与网络实测，发现**直接在国内云跑 `docker compose up --build` 会踩以下必现坑**，请按清单处理：

### 3.1 实测确认的两个海外源阻断坑与已验证国内替代源

| 依赖源 | 大陆联通直连实测 | 已实测可用的国内直连替代方案 |
|---|---|---|
| Docker Hub (`registry-1.docker.io`) | **FAIL（6s 连接超时）** | 腾讯云 `ccr.ccs.tencentyun.com`（实测 2.18s 返回标准 OCI v2）、DaoCloud `docker.m.daocloud.io`（实测 3.40s）、阿里云 ACR `registry.cn-hangzhou.aliyuncs.com`（实测 3.93s） |
| 官方 PyPI (`pypi.org`) | **FAIL（7s 超时，0 bytes）** | 清华源 `https://pypi.tuna.tsinghua.edu.cn/simple`（实测 200 OK）、阿里云源 `https://mirrors.aliyun.com/pypi/simple/`（实测 >2 MB/s） |

在国内云服务器配置 Docker 镜像加速（`/etc/docker/daemon.json`）：

```json
{
  "registry-mirrors": [
    "https://docker.m.daocloud.io",
    "https://mirror.ccs.tencentyun.com"
  ]
}
```

在国内云构建 `backend` 镜像时，需给 `pip` 注入国内源（例如构建参数或 `PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple`），否则 `backend/Dockerfile` 的 `RUN pip install -r requirements.txt` 会直接超时失败。

### 3.2 现有 `docker-compose.yml` 上线国内云前的 4 项必须核对项

检查当前 `docker-compose.yml`（以及 `backend/Dockerfile`）发现其目前仍面向本地 demo 开发：

1. **分析引擎默认为 `demo`**：`api` 与 `worker` 当前环境变量为 `PETMIND_ANALYSIS_PROVIDER: demo`。上线真实推理需改为：
   - `PETMIND_ANALYSIS_PROVIDER: local`（需使用包含 `backend/requirements-vision.txt` 的镜像并挂载 `ml/`、`research/lia-cat-pain/model_v3.npz` 等本地视觉模型权重）；或
   - `PETMIND_ANALYSIS_PROVIDER: multimodal`（接入国内直连可达的视觉多模态服务）。
2. **`web` 容器漏挂载了关键静态文件**：当前 `docker-compose.yml` 的 `web` 服务仅挂载了 5 个文件（`index.html`、`style.css`、`app.js`、`api-client.js`、`face-box.js`），**缺少 `ui-kit.js` 与 `design-tokens.css`**，若直接启动会导致前端 `window.PetMindUI` 缺失白屏！上线前必须补齐挂载这两个文件。
3. **同源反向代理与公网地址**：当前 `PETMIND_CORS_ORIGINS`、`PETMIND_PUBLIC_API_BASE_URL`、`PETMIND_S3_PUBLIC_ENDPOINT_URL` 全部写死为 `localhost`。生产部署推荐由前端 Nginx 统一对外暴露 80/443，将 `/api/` 反向代理到 `http://api:8000`，消除跨域与多端口暴露：
   ```nginx
   server {
       listen 80;
       client_max_body_size 10m;
       root /usr/share/nginx/html;
       index index.html;

       location /api/ {
           proxy_pass http://api:8000;
           proxy_set_header Host $host;
           proxy_set_header X-Real-IP $remote_addr;
           proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
           proxy_set_header X-Forwarded-Proto $scheme;
           proxy_read_timeout 120s;
       }

       location / {
           try_files $uri $uri/ /index.html;
           add_header Cache-Control "no-store";
       }
   }
   ```
4. **安全密钥**：生产环境必须替换 `docker-compose.yml` 中的 `PETMIND_INTERNAL_API_TOKEN`、`POSTGRES_PASSWORD` 与 `MINIO_ROOT_PASSWORD`，并如实完成国内公网域名的 ICP 备案（若使用中国大陆节点绑定域名访问 80/443）。

---

## 4. 一键验收与故障排查命令

### 检查同 Wi-Fi 手机直连状态与二维码

```powershell
python scripts/lan_access_helper.py
```

### 运行商业级真实 Chrome 端到端红队验收（390×844 + 1440×900）

在服务启动后执行（无需额外 pip 依赖，直接调用本机 Chrome 与真实 `pain-v3` 后端）：

```powershell
python scripts/e2e_commercial_gate.py --base-url http://127.0.0.1:5173
```

验收门禁会自动检查：首屏 < 5s 加载、猫咪建档 + 品种快选 + 人类年龄暖心文案与刷新持久化、双猫管理（含 12 岁高龄猫 ~64 岁人类年龄换算）与体重编辑持久化、纯色非猫图被真实 SSD 质量门禁拒判、真实 `no_pain` / `pain` 猫照完成 `pain-v3` 推理并渲染非空 48 点 `#auto-face-canvas`、7/30/90/全部趋势图与按日分组记录、模型状态页零 `—` 占位符，以及双端 **0 控制台错误、0 JS 异常、0 失败/4xx/5xx 请求、0 横向溢出**。
