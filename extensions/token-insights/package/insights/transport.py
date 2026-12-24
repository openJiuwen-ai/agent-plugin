"""Authenticated data access for the sandboxed WebUI frame. No HTML server."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import secrets
import threading
import weakref

from .usage import Report


def handler_for(report: Report, key: str):
    class UsageHandler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *args):
            pass

        def valid(self):
            origin = self.headers.get('Origin', '')
            return (self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'
                    and self.path in ('/api/usage', '/api/business')
                    and (origin in ('null', '') or re.fullmatch(
                        r'https?://(?:127\.0\.0\.1|localhost)(?::[0-9]{1,5})?', origin)))

        def respond(self, status, payload=None):
            data = b'' if payload is None else json.dumps(
                payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8', 'replace')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Vary', 'Origin')
            if self.valid():
                self.send_header('Access-Control-Allow-Origin', self.headers.get('Origin') or 'null')
                self.send_header('Access-Control-Allow-Methods', 'POST, OPTIONS')
                self.send_header('Access-Control-Allow-Headers', 'Content-Type, X-Insights')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            if data:
                self.wfile.write(data)

        def do_OPTIONS(self):
            self.respond(204 if self.valid() else 403)

        def do_POST(self):
            secret = self.headers.get('X-Insights', '')
            if not self.valid() or not secret.isascii() or not secrets.compare_digest(secret, key):
                return self.respond(403, {'error': '请在侧栏重新打开看板。'})
            length = self.headers.get('Content-Length', '')
            if (self.headers.get_content_type() != 'application/json' or 'Transfer-Encoding' in self.headers
                    or not re.fullmatch('[0-9]{1,4}', length) or not 2 <= int(length) <= 2048):
                return self.respond(400, {'error': '请求格式有误。'})
            try:
                params = json.loads(self.rfile.read(int(length)))
                if not isinstance(params, dict):
                    raise ValueError()
            except (ValueError, RecursionError):
                return self.respond(400, {'error': '请求格式有误。'})
            try:
                if self.path == '/api/usage':
                    result = report.snapshot()
                else:
                    try:
                        label = report.rename(params.get('id'), params.get('label'))
                    except ValueError as exc:
                        return self.respond(400, {'error': str(exc)})
                    result = {'label': label}
            except FileNotFoundError:
                return self.respond(404, {'error': '未找到本机会话目录，请先在 WorkSwarm 创建会话。'})
            except Exception:
                return self.respond(500, {'error': '无法访问本机用量数据，请稍后刷新。'})
            return self.respond(200, result)

    return UsageHandler


def _close(server):
    server.shutdown()
    server.server_close()


class UsageChannel:
    """One loopback endpoint per extension activation, released with the owner."""
    def __init__(self, owner, report):
        key = secrets.token_urlsafe(32)
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler_for(report, key))
        self.fragment = f'#port={server.server_port}&key={key}'
        threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True,
                         name='token-insights-data').start()
        weakref.finalize(owner, _close, server)

