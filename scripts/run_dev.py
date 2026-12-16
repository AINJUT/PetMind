"""Run the SQLite development application and its workers as one supervised stack."""
import argparse
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen

ROOT=Path(__file__).resolve().parents[1]
BACKEND=ROOT/'backend'


def require_free_ports(ports):
    sockets=[]
    try:
        for port in ports:
            server=socket.socket()
            server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sockets.append(server)
            try:server.bind(('127.0.0.1',port))
            except OSError:raise RuntimeError(f'端口 {port} 已被占用。请先确认已有服务，不会自动终止其他进程。') from None
    finally:
        for server in sockets:server.close()


def stop_children(children):
    for child in reversed(children):
        if child.poll() is None:child.terminate()
    for child in children:
        try:child.wait(timeout=8)
        except subprocess.TimeoutExpired:child.kill();child.wait()


def wait_ready(url,children,timeout=30):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        for name,child in children:
            if child.poll() is not None:raise RuntimeError(f'{name} 已退出，请查看启动日志。')
        try:
            with urlopen(url,timeout=1) as response:
                if response.status==200:return
        except (URLError,TimeoutError,OSError):pass
        time.sleep(.2)
    raise RuntimeError('服务未在30秒内就绪，请检查数据库、存储和日志。')


def main():
    parser=argparse.ArgumentParser(description='PetMind SQLite 本机主应用')
    parser.add_argument('--api-port',type=int,default=8000)
    parser.add_argument('--web-port',type=int,default=5173)
    parser.add_argument('--smoke',action='store_true',help='启动并检查就绪后停止，不调用模型')
    parser.add_argument('--browse-only',action='store_true',help='仅启动网页和API，不运行观察或清理Worker')
    args=parser.parse_args()
    if not all(1024<=p<=65535 for p in (args.api_port,args.web_port)) or args.api_port==args.web_port:
        parser.error('请使用两个不同的1024至65535端口')
    children=[]
    def interrupted(_signum,_frame):raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,interrupted)
    try:
        require_free_ports([args.api_port,args.web_port])
        os.chdir(BACKEND);sys.path.insert(0,str(BACKEND))
        from petmind.config import get_settings
        from sqlalchemy.engine import make_url
        settings=get_settings()
        if make_url(settings.database_url).get_backend_name()!='sqlite':
            raise RuntimeError('当前测试约定使用SQLite，请检查 backend/.env 的数据库配置。')
        env=dict(os.environ)
        env.update(PETMIND_DATABASE_URL=settings.database_url,PETMIND_RATE_LIMIT_BACKEND='memory',PETMIND_PUBLIC_API_BASE_URL=f'http://127.0.0.1:{args.api_port}',PETMIND_CORS_ORIGINS=f'http://127.0.0.1:{args.web_port},http://localhost:{args.web_port}')
        env['PETMIND_LOCAL_BROWSE_ONLY']='true' if args.browse_only else 'false'
        # Keep a Windows local stack useful without cloud credentials. The
        # contract demo is explicit about simulation and never claims to be a
        # clinical result.
        using_contract_demo = settings.analysis_provider == 'demo' or (
            settings.analysis_provider == 'multimodal' and not settings.multimodal_ready
        )
        if using_contract_demo:
            env['PETMIND_ANALYSIS_PROVIDER'] = 'demo'
        # A failed migration prevents any service from starting.
        subprocess.run([sys.executable,'-m','alembic','upgrade','head'],cwd=BACKEND,env=env,check=True)
        commands=[('API',[sys.executable,'-m','uvicorn','petmind.main:app','--host','127.0.0.1','--port',str(args.api_port)],BACKEND),
                  ('网页',[sys.executable,str(ROOT/'scripts/serve_web.py'),'--port',str(args.web_port),'--api-port',str(args.api_port)],ROOT),
                  ('观察任务',[sys.executable,'-m','petmind.worker'],BACKEND),
                  ('照片清理',[sys.executable,'-m','petmind.cleanup'],BACKEND)]
        if args.browse_only:commands=commands[:2]
        for name,command,cwd in commands:children.append((name,subprocess.Popen(command,cwd=cwd,env=env)))
        wait_ready(f'http://127.0.0.1:{args.api_port}/api/v1/health/ready',children)
        wait_ready(f'http://127.0.0.1:{args.web_port}/',children)
        print(f'主应用已就绪：http://127.0.0.1:{args.web_port}/',flush=True)
        if args.browse_only:print('当前仅浏览模式，未启动观察与清理Worker，不能处理新的评分任务。',flush=True)
        print('SQLite测试模式。关闭此终端或按Ctrl+C会停止本次启动的全部服务。',flush=True)
        if settings.analysis_provider == "local":
            print("PetMind 本地 V2 分析模式，外部模型已禁用。", flush=True)
        elif not settings.multimodal_ready or settings.analysis_provider!='multimodal':print('AI观察尚未配置，请在后台配置后重启。当前不会生成真实观察评分。',flush=True)
        if using_contract_demo:
            print('Contract-demo provider active: every result is marked simulated=true and is not a clinical observation.',flush=True)
        if args.smoke:return 0
        while True:
            for name,child in children:
                if child.poll() is not None:raise RuntimeError(f'{name} 已停止，正在关闭本次启动的其他服务。')
            time.sleep(.5)
    except KeyboardInterrupt:
        print('正在停止PetMind本机服务。',flush=True);return 0
    except (RuntimeError,subprocess.CalledProcessError) as exc:
        print(str(exc),file=sys.stderr);return 1
    finally:stop_children([child for _,child in children])

if __name__=='__main__':raise SystemExit(main())
