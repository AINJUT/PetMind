# PetMind 中国大陆随时随地免 VPN 访问与部署

PetMind 的网页、脚本、图标和模型都随应用部署；浏览器只请求同源的
`/api/v1/*`。只要入口是中国大陆用户可直连的 HTTPS/HTTP 地址，电脑、Wi‑Fi 和
4G/5G 手机都不需要 VPN。

| 路径 | 适用情况 | 计算位置 | 电脑可否关闭 |
| --- | --- | --- | --- |
| **A：国内隧道** | 现在就用、本机有 RTX 3060 | 这台电脑 | **不可以** |
| **B：国内云 Docker** | 24/7 常驻、稳定域名 | 云服务器 | **可以** |

> 公网地址会使任何拿到地址的人能打开服务。请只分享给受信任的人；不用时按
> `Ctrl+C`（路径 A）或停止云服务（路径 B）。中国大陆域名、端口和内网穿透也须
> 遵守当地法律、云厂商和隧道服务的实名/备案要求。

## 1. 本机直连实测（2026-12-11）

测试机器有 Clash Meta TUN。只写 `--noproxy '*'` 只能绕开
`HTTP_PROXY`/`HTTPS_PROXY`，**不能**绕开操作系统层的 TUN 默认路由：第一次
探测仍得到 `198.18.*` Fake-IP。为得到真实物理出口结果，后续测试采用真实 DNS、
WLAN 源地址和不使用环境代理：

```powershell
# <REAL_IP> 由阿里 DNS over HTTPS 223.5.5.5 获得。
curl.exe --noproxy '*' --interface 192.168.10.114 `
  --resolve <host>:443:<REAL_IP> -L -s -o NUL `
  -w "http=%{http_code} total=%{time_total}s remote=%{remote_ip}" https://<host>/
```

下表测试的是官网入口的可达性；没有使用账户 token 创建第三方隧道，因此不把
“官网 200”冒充成“已验证某个用户的公网转发”。真正的数据面验证由下文脚本自动
执行：它会对最终分配 URL 用 `httpx.Client(trust_env=False)` 请求
`/api/v1/capabilities`，不是只看客户端日志。

| 候选 | 真实直连 A 记录 | 请求结果 | 结论 |
| --- | --- | --- | --- |
| NATAPP `natapp.cn` | `112.82.179.46`、`112.82.179.13` | HTTPS 200，460.5 / 461.0 ms | 路径 A 首选；需账户/隧道 token |
| cpolar `www.cpolar.com` | `122.193.131.52` | HTTPS 200，143.5 ms | 路径 A 备选；免费地址通常临时 |
| SakuraFRP `www.natfrp.com` | `123.6.90.108` | HTTPS 200，128.1 ms | 官网直连良好；本启动器不自动配置其客户端 |
| ngrok `ngrok.com` | `18.178.30.28`、`13.231.22.181` | 两个节点均在 10.0 s 连接超时 | 不作为中国大陆免 VPN 主路径 |
| localtunnel 文档站 | `185.199.110.153`、`.111` | HTTPS 404，719.7 / 535.6 ms | 只证明文档站可达，不证明隧道；不推荐 |
| pinggy `pinggy.io` | `75.2.60.5` | HTTPS 10.0 s 连接超时 | 不推荐 |

这些数值是这台机器在该时刻的预检，不是 SLA。最终质量以脚本打印的实际公共 URL
验证延迟为准。

## 2. 路径 A：立即免费、保留本机 RTX 3060

`scripts/start_public_china.py` 会依次：启动 `scripts/run_dev.py --lan`、启动
NATAPP/cpolar/现有 `frpc`、取得公网 URL、禁用环境代理验证
`GET <public-url>/api/v1/capabilities`，然后打印可分享的地址。客户端只会在显式
传入 `--download-client` 时下载到 `$env:TEMP\petmind-china-tunnel\...`，绝不会
写入仓库。token 不会打印或保存到 Git。

### A1. NATAPP（账户已准备好时约 1 分钟）

1. 打开 [NATAPP 官方下载/新手页](https://natapp.cn/download)，注册并按其要求
   创建 **Web/HTTP** 隧道，目标为 `127.0.0.1:5173`，复制该条隧道的 `authtoken`。
2. 在 PowerShell 运行：

```powershell
$env:NATAPP_AUTHTOKEN = "粘贴 NATAPP 隧道 token"
python scripts/start_public_china.py --provider natapp `
  --authtoken $env:NATAPP_AUTHTOKEN --download-client
```

首次 `--download-client` 调用 NATAPP 官方 Windows 引导脚本，但工作目录是 TEMP，
不是项目目录。成功时只分享下列第一行：

```text
Public URL (China direct): https://example.natappfree.cc
Verified without proxy: GET https://example.natappfree.cc/api/v1/capabilities -> HTTP 200 in 123 ms
```

### A2. cpolar（临时免费地址）

1. 在 [cpolar 官方下载页](https://www.cpolar.com/download) 注册并在控制台复制 auth
   token。
2. 运行：

```powershell
$env:CPOLAR_AUTHTOKEN = "粘贴 cpolar token"
python scripts/start_public_china.py --provider cpolar `
  --authtoken $env:CPOLAR_AUTHTOKEN --download-client
```

脚本从官网当前下载页动态定位系统对应客户端，解压到 TEMP，随后执行
`cpolar authtoken …` 和 `cpolar http 5173`。若套餐日志不便解析 URL，显式提供它：

```powershell
python scripts/start_public_china.py --provider cpolar `
  --authtoken $env:CPOLAR_AUTHTOKEN --public-url https://控制台显示的地址
```

免费随机域名的有效期、带宽和实名要求由当前套餐决定；不要把它当作永久生产域名。

### A3. 自建国内 FRP（最可控的本机 GPU 路径）

在阿里云/腾讯云国内轻量服务器部署 `frps` + 已备案域名/TLS，电脑上准备官方
`frpc`。典型 HTTP 配置如下（域名和 token 仅为示例）：

```toml
serverAddr = "frps.example.cn"
serverPort = 7000

[auth]
method = "token"
token = "替换为长随机 token"

[[proxies]]
name = "petmind"
type = "http"
localIP = "127.0.0.1"
localPort = 5173
customDomains = ["petmind.example.cn"]
```

```powershell
python scripts/start_public_china.py --provider frpc `
  --client C:\frp\frpc.exe --config C:\frp\frpc.toml `
  --public-url https://petmind.example.cn
```

`--public-url` 对 `frpc` 必填，因为 FRP 配置决定最终域名，客户端日志未必包含可
分享的 HTTP(S) URL。

## 3. 路径 B：国内云 24/7 永久部署（电脑可关闭）

`docker-compose.yml` 已按单入口设计：

- 只暴露 `5173`；`serve_web.py` 与 API 共享网络命名空间，手机上传图片和 API
  调用始终回到同一个域名/端口。
- 镜像完整复制 `ui-kit.js`、`design-tokens.css`、`face-box.js`、全部 `assets/`。
- 复制 `research/coco-v1/weights/`（包括 `pain-v3/`、SSD、48 点权重），默认
  `PETMIND_ANALYSIS_PROVIDER=auto` 优先采用可用的本地视觉模型。
- PostgreSQL、Redis、媒体卷均持久化；媒体使用本地持久卷，避免向手机泄露
  `minio:9000`/`localhost` 的预签名地址。
- 构建默认使用清华 PyPI；Docker 基础/服务镜像可通过 Docker daemon 镜像加速或
  `PETMIND_*_IMAGE`、`PETMIND_PYTHON_IMAGE` 覆盖为获批准的国内镜像。

### B1. 设置秘密

从仓库根目录，用 URL-safe 随机字符串设置变量。不要提交 `.env` 或 Git：

```powershell
$env:POSTGRES_PASSWORD = -join ((1..48) | ForEach-Object { '{0:x}' -f (Get-Random -Maximum 16) })
$env:PETMIND_INTERNAL_API_TOKEN = -join ((1..64) | ForEach-Object { '{0:x}' -f (Get-Random -Maximum 16) })
$env:PETMIND_PROVIDER_CALLBACK_SECRET = -join ((1..64) | ForEach-Object { '{0:x}' -f (Get-Random -Maximum 16) })
$env:PETMIND_PROVIDER_CALLBACK_KEYS = '{"reserved":{"current":"' + $env:PETMIND_PROVIDER_CALLBACK_SECRET + '"},"contract-demo":{"current":"' + $env:PETMIND_PROVIDER_CALLBACK_SECRET + '"}}'
$env:PETMIND_ANALYSIS_PROVIDER = 'auto'
$env:PETMIND_PUBLIC_PORT = '5173'
```

在主机直接用 80 映射容器端口时设 `PETMIND_PUBLIC_PORT='80'`（需要系统权限）。
Sealos/阿里云/腾讯云容器入口通常将平台 HTTPS 域名转发到容器端口 `5173`。

### B2. 配置国内 Docker 镜像加速（云主机场景）

管理员可在 `/etc/docker/daemon.json` 配置当前获批准的加速器后重启 Docker：

```json
{
  "registry-mirrors": [
    "https://docker.m.daocloud.io",
    "https://mirror.ccs.tencentyun.com"
  ]
}
```

无法修改 daemon 时可覆盖 Python 基础镜像：

```powershell
$env:PETMIND_PYTHON_IMAGE = 'docker.m.daocloud.io/library/python:3.12-slim'
```

### B3. 构建、启动、验收

```powershell
docker compose config
docker compose up -d --build
docker compose ps
curl.exe --noproxy '*' http://127.0.0.1:5173/api/v1/health/ready
```

在 Sealos 中，从仓库根目录构建、Dockerfile 设为 `backend/Dockerfile`、暴露容器
端口 `5173`，再用平台域名/已备案域名开启 HTTPS。阿里云或腾讯云主机则在安全组
放行 80/443（或临时验证的 5173），让 Nginx/负载均衡在 443 终止 TLS 后反代到
`127.0.0.1:5173`。

部署完成后用 4G/5G 手机打开最终 HTTPS 域名，并验证：

```powershell
curl.exe --noproxy '*' https://你的域名/api/v1/capabilities
```

返回 HTTP 200 后，网页、上传和分析请求全部经过同一公网入口。GPU 云实例可将
`PETMIND_VISION_DEVICE` 设为 `cuda`；普通 CPU 云主机保留 `auto`。

## 4. 交付前检查

```powershell
python scripts/e2e_commercial_gate.py --base-url http://127.0.0.1:5173
python -m py_compile scripts/e2e_commercial_gate.py scripts/start_public_china.py
curl.exe --noproxy '*' https://你的公网地址/api/v1/capabilities
```

E2E 的 Check 4c 不只看截图：它在点击“开始 AI 分析”前安装 `MutationObserver`，
统计实际 `GET /api/v1/analyses/<id>` 轮询期间 `.pm-analyzing-card` 的 mount、
remount 和 node replacement；重复拆除/重建会使门禁失败。
