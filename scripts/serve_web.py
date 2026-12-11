"""Serve the public development UI, never the repository or local credentials."""
import argparse
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]
ASSETS={
    '/':'index.html','/index.html':'index.html','/app.js':'app.js',
    '/api-client.js':'api-client.js','/face-box.js':'face-box.js',
    '/ui-kit.js':'ui-kit.js','/style.css':'style.css','/design-tokens.css':'design-tokens.css',
}


def make_handler(api_port):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            route=urlsplit(self.path).path
            if route not in ASSETS:self.send_error(404);return
            data=(ROOT/ASSETS[route]).read_bytes()
            if route in ('/','/index.html'):
                script=f'<script>window.PETMIND_API_BASE="http://"+location.hostname+":{api_port}";</script>'
                data=data.replace(b'</head>',script.encode()+b'</head>')
            self.send_response(200)
            content='text/html; charset=utf-8' if route in ('/','/index.html') else 'text/css' if route.endswith('.css') else 'application/javascript'
            self.send_header('Content-Type',content);self.send_header('Content-Length',str(len(data)))
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
            self.end_headers();self.wfile.write(data)
    return Handler


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=5173);parser.add_argument('--api-port',type=int,default=8000)
    args=parser.parse_args()
    if not all(1024<=p<=65535 for p in (args.port,args.api_port)):parser.error('invalid local port')
    with ThreadingHTTPServer(('127.0.0.1',args.port),make_handler(args.api_port)) as server:server.serve_forever()

if __name__=='__main__':main()
