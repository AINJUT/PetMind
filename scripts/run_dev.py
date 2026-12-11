"""Run the SQLite development application and its workers as one supervised stack."""
import argparse
import ipaddress
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'backend'


def find_preferred_python() -> Path | None:
    """Locate the project backend virtualenv (Windows or POSIX, including shared git worktree root)."""
    candidates: list[Path] = [
        BACKEND / '.venv' / 'Scripts' / 'python.exe',
        BACKEND / '.venv' / 'bin' / 'python',
        BACKEND / '.venv-vision' / 'Scripts' / 'python.exe',
        BACKEND / '.venv-vision' / 'bin' / 'python',
    ]
    git_file = ROOT / '.git'
    if git_file.is_file():
        try:
            text = git_file.read_text(encoding='utf-8').strip()
            if text.startswith('gitdir:'):
                git_dir = Path(text.split(':', 1)[1].strip())
                if not git_dir.is_absolute():
                    git_dir = (ROOT / git_dir).resolve()
                common_dir_file = git_dir / 'commondir'
                if common_dir_file.is_file():
                    common_dir = (git_dir / common_dir_file.read_text(encoding='utf-8').strip()).resolve()
                    main_repo = common_dir.parent
                    candidates.extend([
                        main_repo / 'backend' / '.venv' / 'Scripts' / 'python.exe',
                        main_repo / 'backend' / '.venv' / 'bin' / 'python',
                    ])
        except OSError:
            pass
    for candidate in candidates:
        if candidate.is_file():
            return candidate.resolve()
    return None


def _maybe_reexec_in_venv() -> None:
    if os.environ.get('PETMIND_SKIP_VENV_REEXEC') == '1':
        return
    preferred = find_preferred_python()
    if preferred is None:
        return
    current = Path(sys.executable).resolve()
    if current == preferred:
        return
    env = dict(os.environ)
    env['PETMIND_SKIP_VENV_REEXEC'] = '1'
    raise SystemExit(subprocess.call([str(preferred), str(Path(__file__).resolve()), *sys.argv[1:]], env=env))


def require_free_ports(ports, host='127.0.0.1'):
    sockets = []
    try:
        for port in ports:
            server = socket.socket()
            sockets.append(server)
            try:
                server.bind((host, port))
            except OSError:
                raise RuntimeError(f'端口 {port} 已被占用。请先确认已有服务，不会自动终止其他进程。') from None
    finally:
        for server in sockets:
            server.close()


def stop_children(children):
    for child in reversed(children):
        if child.poll() is None:
            child.terminate()
    for child in children:
        try:
            child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def wait_ready(url, children, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for name, child in children:
            if child.poll() is not None:
                raise RuntimeError(f'{name} 已退出，请查看启动日志。')
        try:
            # Ignore HTTP(S)_PROXY here: a local readiness probe must never be
            # sent to Clash/VPN software instead of the process we started.
            with build_opener(ProxyHandler({})).open(url, timeout=1) as response:
                if response.status == 200:
                    return
        except (URLError, TimeoutError, OSError):
            pass
        time.sleep(0.2)
    raise RuntimeError('服务未在30秒内就绪，请检查数据库、存储和日志。')


def _is_real_lan_ipv4(value: str) -> bool:
    """Accept RFC1918 LAN addresses, excluding loopback/link-local/Fake-IP."""
    try:
        address = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError:
        return False
    if address.is_loopback or address.is_link_local or address in ipaddress.IPv4Network('198.18.0.0/15'):
        return False
    return any(address in network for network in (
        ipaddress.IPv4Network('10.0.0.0/8'),
        ipaddress.IPv4Network('172.16.0.0/12'),
        ipaddress.IPv4Network('192.168.0.0/16'),
    ))


def lan_ipv4_addresses() -> list[str]:
    """Best-effort cross-platform discovery without selecting virtual Fake-IP."""
    candidates = set()
    for hostname in {socket.gethostname(), socket.getfqdn()}:
        try:
            candidates.update(item[4][0] for item in socket.getaddrinfo(hostname, None, socket.AF_INET))
        except socket.gaierror:
            pass
    if os.name == 'nt':
        try:
            result = subprocess.run(['ipconfig'], capture_output=True, text=True, encoding='utf-8', errors='ignore', check=False)
            candidates.update(re.findall(r'(?:IPv4[^:]*|IPv4 地址[^:]*):\s*([0-9.]+)', result.stdout, flags=re.IGNORECASE))
        except OSError:
            pass
    else:
        try:
            result = subprocess.run(['hostname', '-I'], capture_output=True, text=True, check=False)
            candidates.update(result.stdout.split())
        except OSError:
            pass
    return sorted((address for address in candidates if _is_real_lan_ipv4(address)), key=lambda value: tuple(map(int, value.split('.'))))


def main():
    _maybe_reexec_in_venv()
    parser = argparse.ArgumentParser(description='PetMind SQLite 本机主应用（默认自动启用本地视觉模型）')
    parser.add_argument('--api-port', type=int, default=8000)
    parser.add_argument('--web-port', type=int, default=5173)
    parser.add_argument('--lan', action='store_true', help='Expose the single web/proxy port on the local Wi-Fi LAN')
    parser.add_argument('--web-host', '--host', dest='web_host', default=None, help='Web/proxy bind address (defaults to 0.0.0.0 with --lan)')
    parser.add_argument('--smoke', action='store_true', help='启动并检查就绪后停止，不调用模型')
    parser.add_argument('--browse-only', action='store_true', help='仅启动网页和API，不运行观察或清理Worker')
    args = parser.parse_args()
    if not all(1024 <= p <= 65535 for p in (args.api_port, args.web_port)) or args.api_port == args.web_port:
        parser.error('请使用两个不同的1024至65535端口')
    web_host = args.web_host or ('0.0.0.0' if args.lan else '127.0.0.1')
    children = []

    def interrupted(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupted)
    try:
        require_free_ports([args.api_port])
        require_free_ports([args.web_port], web_host)
        os.chdir(BACKEND)
        sys.path.insert(0, str(BACKEND))
        from petmind.ai.local_vision import local_vision_capability
        from petmind.config import get_settings, resolve_analysis_provider
        from sqlalchemy.engine import make_url

        settings = get_settings()
        if make_url(settings.database_url).get_backend_name() != 'sqlite':
            raise RuntimeError('当前测试约定使用SQLite，请检查 backend/.env 的数据库配置。')
        env = dict(os.environ)
        env.update(
            PETMIND_DATABASE_URL=settings.database_url,
            PETMIND_RATE_LIMIT_BACKEND='memory',
            PETMIND_AUTH_RATE_LIMIT_PER_MINUTE='1000',
            PETMIND_ANALYSIS_RATE_LIMIT_PER_MINUTE='1000',
            PETMIND_PUBLIC_API_BASE_URL=f'http://127.0.0.1:{args.api_port}',
            PETMIND_CORS_ORIGINS=f'http://127.0.0.1:{args.web_port},http://localhost:{args.web_port}',
        )
        env['PETMIND_LOCAL_BROWSE_ONLY'] = 'true' if args.browse_only else 'false'
        env.setdefault('PETMIND_ANALYSIS_PROVIDER', settings.analysis_provider or 'auto')

        effective = resolve_analysis_provider(settings)
        # If explicitly configured for multimodal without credentials, fall back cleanly to local or demo.
        if effective == 'multimodal' and not settings.multimodal_ready:
            cap = local_vision_capability(manifest_path=settings.local_pain_manifest_path or None)
            if cap.get('available'):
                env['PETMIND_ANALYSIS_PROVIDER'] = 'local'
                effective = 'local'
            else:
                env['PETMIND_ANALYSIS_PROVIDER'] = 'demo'
                effective = 'demo'

        # A failed migration prevents any service from starting.
        subprocess.run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], cwd=BACKEND, env=env, check=True)
        commands = [
            ('API', [sys.executable, '-m', 'uvicorn', 'petmind.main:app', '--host', '127.0.0.1', '--port', str(args.api_port)], BACKEND),
            ('网页', [sys.executable, str(ROOT / 'scripts/serve_web.py'), '--host', web_host, '--port', str(args.web_port), '--api-port', str(args.api_port)], ROOT),
            ('观察任务', [sys.executable, '-m', 'petmind.worker'], BACKEND),
            ('照片清理', [sys.executable, '-m', 'petmind.cleanup'], BACKEND),
        ]
        if args.browse_only:
            commands = commands[:2]
        for name, command, cwd in commands:
            children.append((name, subprocess.Popen(command, cwd=cwd, env=env)))
        wait_ready(f'http://127.0.0.1:{args.api_port}/api/v1/health/ready', children)
        wait_ready(f'http://127.0.0.1:{args.web_port}/', children)
        print(f'主应用已就绪：http://127.0.0.1:{args.web_port}/', flush=True)
        if args.lan or web_host in {'0.0.0.0', '::'}:
            addresses = lan_ipv4_addresses()
            if addresses:
                for address in addresses:
                    print(f'手机（同一 Wi-Fi）：http://{address}:{args.web_port}/', flush=True)
            else:
                print('未找到可用的私有 LAN IPv4 地址；请确认电脑与手机已连接同一 Wi-Fi。', flush=True)
        if args.browse_only:
            print('当前仅浏览模式，未启动观察与清理Worker，不能处理新的评分任务。', flush=True)
        print('SQLite本地模式。关闭此终端或按Ctrl+C会停止本次启动的全部服务。', flush=True)
        if effective == 'local':
            cap = local_vision_capability(manifest_path=settings.local_pain_manifest_path or None)
            print(
                f"本地视觉模型已激活（{cap.get('pain_model_tier')} · {cap.get('device')} · {cap.get('model_version')}）："
                "SSD猫脸检测 + 48点关键点 + 疼痛识别实机推理。",
                flush=True,
            )
        elif effective == 'multimodal':
            print(f'云端多模态观察服务已激活（{settings.multimodal_model}）。', flush=True)
        elif effective == 'demo':
            print('Contract-demo provider active: every result is marked simulated=true and is not a clinical observation.', flush=True)
        if args.smoke:
            return 0
        while True:
            for name, child in children:
                if child.poll() is not None:
                    raise RuntimeError(f'{name} 已停止，正在关闭本次启动的其他服务。')
            time.sleep(0.5)
    except KeyboardInterrupt:
        print('正在停止PetMind本机服务。', flush=True)
        return 0
    except (RuntimeError, subprocess.CalledProcessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        stop_children([child for _, child in children])


if __name__ == '__main__':
    raise SystemExit(main())
