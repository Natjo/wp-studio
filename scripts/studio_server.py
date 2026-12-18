#!/usr/bin/env python3
"""Loopback-only browser development host for the same desktop bridge."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
from urllib.parse import urlsplit
from studio_bridge import request, ROOT, stage_for_active, MAX_TOTAL
import zipfile
import site_install
import studio_bridge

STATIC = ROOT / 'src'
FILES = {'/notification.js': ('notification.js', 'text/javascript; charset=utf-8'),
         '/notification.css': ('notification.css', 'text/css; charset=utf-8'), '/': ('index.html', 'text/html; charset=utf-8'), '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
         '/publication-state.mjs': ('publication-state.mjs', 'text/javascript; charset=utf-8'),
         '/style.css': ('style.css', 'text/css; charset=utf-8')}


class Server(ThreadingHTTPServer):
    daemon_threads = True
    def __init__(self, port):
        super().__init__(('127.0.0.1', port), Handler)
        self.origin = 'http://127.0.0.1:' + str(self.server_address[1])
        self.token = secrets.token_urlsafe(32)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args): pass
    def reply(self, body, status=200, kind='application/json; charset=utf-8'):
        raw = json.dumps(body, ensure_ascii=False).encode() if isinstance(body, (dict, list)) else body
        self.send_response(status)
        self.send_header('Content-Type', kind); self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store'); self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer'); self.send_header('X-Frame-Options', 'DENY')
        self.send_header('Content-Security-Policy', "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers(); self.wfile.write(raw)
    def allowed(self):
        return self.headers.get('Host') == urlsplit(self.server.origin).netloc and self.headers.get('Origin') in {None, self.server.origin}
    def do_GET(self):
        if not self.allowed(): return self.reply({'error': 'Origine refusée.'}, 403)
        if self.path in FILES:
            name, kind = FILES[self.path]; return self.reply((STATIC / name).read_bytes(), kind=kind)
        if self.path == '/api/session': return self.reply({'token': self.server.token})
        if self.path in {'/api/state', '/api/job'}:
            try: return self.reply({'ok': True, 'data': request(self.path.removeprefix('/api/'))})
            except (ValueError, RuntimeError, OSError): return self.reply({'ok': False, 'error': 'Le projet est indisponible.'}, 503)
        self.reply({'error': 'Introuvable.'}, 404)
    def do_POST(self):
        if not self.allowed() or self.headers.get('Origin') != self.server.origin or not secrets.compare_digest(self.headers.get('X-Studio-Token', ''), self.server.token):
            return self.reply({'error': 'Origine ou session refusée.'}, 403)
        if self.path in {'/api/technical-package','/api/site-package'}:
            if self.headers.get('Content-Type') != 'application/octet-stream': return self.reply({'error': 'Format refusé.'}, 415)
            try:
                length = int(self.headers.get('Content-Length', '-1'))
                if not 0 < length <= MAX_TOTAL: return self.reply({'ok': False, 'error': 'Paquet vide ou trop volumineux.'}, 413)
                self.connection.settimeout(60)
                result=site_install.stage(studio_bridge.STORE,self.rfile,length) if self.path == '/api/site-package' else stage_for_active(self.rfile,length,self.headers.get('X-Studio-Site'))
                return self.reply({'ok':True,'data':result})
            except site_install.InstallError as error:
                return self.reply({'ok':False,'error':str(error)},400)
            except (ValueError, RuntimeError, OSError, zipfile.BadZipFile, KeyError, TypeError):
                return self.reply({'ok': False, 'error': 'Paquet incompatible ou non signé par l’agence du projet.'}, 400)
        if self.path != '/api/action': return self.reply({'error': 'Introuvable.'}, 404)
        if self.headers.get('Content-Type') != 'application/json': return self.reply({'error': 'Format refusé.'}, 415)
        try:
            length = int(self.headers.get('Content-Length', '-1'))
            if not 0 < length <= 4096: raise ValueError()
            value = json.loads(self.rfile.read(length))
            if not isinstance(value, dict) or set(value) != {'action', 'payload'}: raise ValueError()
            result = request(value['action'], value['payload'])
        except site_install.InstallError as error: return self.reply({'ok':False,'error':str(error)},409)
        except (ValueError, KeyError, TypeError): return self.reply({'ok': False, 'error': 'Action indisponible ou opération déjà en cours.'}, 409)
        except (RuntimeError, OSError): return self.reply({'ok': False, 'error': 'Le projet est indisponible.'}, 503)
        self.reply({'ok': True, 'data': result})
    def do_OPTIONS(self): self.reply({'error': 'Origine refusée.'}, 403)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--port', type=int, default=8793)
    args = parser.parse_args()
    with Server(args.port) as server:
        print('WP Static Studio : ' + server.origin, flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
