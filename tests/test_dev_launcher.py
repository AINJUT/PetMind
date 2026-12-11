import importlib.util
from pathlib import Path
import socket
import pytest

spec=importlib.util.spec_from_file_location('run_dev',Path(__file__).resolve().parents[1]/'scripts/run_dev.py')
launcher=importlib.util.module_from_spec(spec);spec.loader.exec_module(launcher)


def test_occupied_port_fails_without_terminating_existing_service():
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0));listener.listen()
        with pytest.raises(RuntimeError,match='已被占用'):launcher.require_free_ports([listener.getsockname()[1]])
        assert listener.fileno()>=0


def test_partial_startup_cleanup_stops_owned_children_only():
    class Child:
        def __init__(self,running):self.running=running;self.stopped=False
        def poll(self):return None if self.running else 0
        def terminate(self):self.stopped=True;self.running=False
        def wait(self,timeout=None):return 0
    alive,exited=Child(True),Child(False)
    launcher.stop_children([alive,exited]);assert alive.stopped and not exited.stopped


def test_web_server_injects_actual_api_port_and_never_serves_private_files():
    import threading
    from urllib.request import urlopen
    from urllib.error import HTTPError
    from http.server import ThreadingHTTPServer
    spec=importlib.util.spec_from_file_location('serve_web',Path(__file__).resolve().parents[1]/'scripts/serve_web.py')
    web=importlib.util.module_from_spec(spec);spec.loader.exec_module(web)
    server=ThreadingHTTPServer(('127.0.0.1',0),web.make_handler(8123))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        root=f'http://127.0.0.1:{server.server_port}'
        with urlopen(root) as response:
            assert b'location.hostname+":8123"' in response.read()
            assert response.headers['Cache-Control']=='no-store'
        for path in ('/.env','/backend/.env','/../.env','/petmind.db','/api-key.txt'):
            with pytest.raises(HTTPError) as error:urlopen(root+path)
            assert error.value.code==404
    finally:server.shutdown();server.server_close();thread.join()
