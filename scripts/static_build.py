#!/usr/bin/env python3
"""Static export of the local Studio fixture. No crawler, PHP runtime or proxy in preview."""
import argparse
import hashlib
import html
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
from urllib.parse import parse_qs, unquote, urljoin, urlsplit
import urllib.error
import urllib.request
from xml.sax.saxutils import escape

from prototype import Prototype, ROOT

ASSET_TYPES = {'.css', '.js', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.avif', '.woff', '.woff2', '.ttf', '.ico'}
MIME_TYPES = {'.css': {'text/css'}, '.js': {'text/javascript', 'application/javascript'},
              '.png': {'image/png'}, '.jpg': {'image/jpeg'}, '.jpeg': {'image/jpeg'},
              '.gif': {'image/gif'}, '.webp': {'image/webp'}, '.avif': {'image/avif'},
              '.ico': {'image/x-icon', 'image/vnd.microsoft.icon'},
              '.woff': {'font/woff', 'application/font-woff'}, '.woff2': {'font/woff2'},
              '.ttf': {'font/ttf', 'application/x-font-ttf'}}
MEDIA_PATH = re.compile(r'/media/([0-9a-f]{64})\.(png|jpe?g|webp|avif|gif)')
URL_CSS = re.compile(r'url\(\s*([\'"]?)(.*?)\1\s*\)', re.I)
PRIVATE_MARKERS = [b'STUDIO_DRAFT_SENTINEL', b'STUDIO_PRIVATE_SENTINEL', b'<?php',
                   b'DB_PASSWORD', b'AUTH_KEY', b'CREATE TABLE', b'INSERT INTO']


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode()


def safe_path(path):
    decoded = unquote(path)
    require(bool(re.fullmatch(r'/[A-Za-z0-9_./-]*', decoded)) and '//' not in decoded
            and all(part not in {'.', '..'} for part in decoded.split('/')), 'Chemin non pris en charge : ' + path)
    return decoded


def page_file(route):
    path = safe_path(route)
    require(path.endswith('/'), 'Route de page sans slash final : ' + path)
    return path.lstrip('/') + 'index.html'


def public_origin(value):
    url = urlsplit(value)
    require(url.scheme == 'https' and url.hostname and not url.username and not url.password
            and url.path in {'', '/'} and not url.query and not url.fragment
            and url.hostname not in {'localhost', '127.0.0.1', '::1'} and not url.hostname.endswith('.code'),
            'L’origine publique doit être une origine HTTPS sans chemin ni identifiants.')
    return value.rstrip('/')


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch(url, expected=200):
    request = urllib.request.Request(url, headers={'X-Studio-Static': 'fixture-v1', 'User-Agent': 'WP-Studio-Fixture-Export/0.1'})
    try:
        response = urllib.request.build_opener(NoRedirect).open(request, timeout=20)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        require(response.code == expected, f'HTTP {response.code}, attendu {expected} : {url}')
        require(not response.headers.get('Set-Cookie'), 'Cookie inattendu : ' + url)
        data = response.read(10 * 1024 * 1024 + 1)
        require(len(data) <= 10 * 1024 * 1024, 'Ressource trop volumineuse : ' + url)
        return data, response.headers.get_content_type()


def css_rewrite(text, callback):
    # Quoted @import requires a real CSS parser; fail instead of silently missing it.
    require(not re.search(r'@import\s+[\'"]', text, re.I), 'CSS @import entre guillemets non pris en charge.')
    return URL_CSS.sub(lambda match: 'url("' + callback(match.group(2)) + '")', text)


class Document(HTMLParser):
    """Strict fixture HTML rewriter; unsupported active content fails explicitly."""
    def __init__(self, callback, canonical=None):
        super().__init__(convert_charrefs=False)
        self.callback = callback
        self.canonical = canonical
        self.output = []
        self.in_style = False

    def handle_starttag(self, tag, attrs):
        require(tag not in {'form', 'iframe', 'object', 'embed', 'base'}, 'Élément dynamique non pris en charge : ' + tag)
        values = dict(attrs)
        require(not any(key.startswith('on') or key == 'nonce' for key in values), 'Handler ou nonce inline non pris en charge.')
        if tag == 'script':
            require(bool(values.get('src')), 'Script inline non pris en charge.')
        if tag == 'link':
            rel = (values.get('rel') or '').lower()
            require(rel in {'stylesheet', 'icon', 'canonical'}, 'Lien technique non pris en charge : ' + rel)
            if rel == 'canonical':
                # Canonicals are handled separately; never fetched as assets.
                require(values.get('href', '').startswith(self.callback.public_origin + '/'), 'Canonical invalide.')
                self.output.append(self.get_starttag_text())
                return
        result = []
        for key, value in attrs:
            if value is not None:
                if key in {'href', 'src', 'poster'}:
                    value = self.callback(value, asset=not (tag == 'a' and key == 'href'))
                elif key == 'srcset':
                    require('data:' not in value, 'srcset data: non pris en charge.')
                    entries = []
                    for entry in value.split(','):
                        parts = entry.strip().split()
                        require(1 <= len(parts) <= 2, 'srcset invalide.')
                        if len(parts) == 2:
                            require(bool(re.fullmatch(r'\d+(?:\.\d+)?[wx]', parts[1])), 'Descripteur srcset invalide.')
                        entries.append(' '.join([self.callback(parts[0], asset=True), *parts[1:]]))
                    value = ', '.join(entries)
                elif key == 'style':
                    value = css_rewrite(value, lambda url: self.callback(url, asset=True))
            result.append(key if value is None else key + '="' + html.escape(value, quote=True) + '"')
        self.output.append('<' + tag + (' ' if result else '') + ' '.join(result) + '>')
        self.in_style = tag == 'style'

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == 'head' and self.canonical:
            self.output.append('<link rel="canonical" href="' + html.escape(self.canonical, quote=True) + '">\n')
        self.output.append('</' + tag + '>')
        if tag == 'style':
            self.in_style = False

    def handle_data(self, data):
        self.output.append(css_rewrite(data, lambda url: self.callback(url, asset=True)) if self.in_style else data)

    def handle_entityref(self, name):
        self.output.append('&' + name + ';')

    def handle_charref(self, name):
        self.output.append('&#' + name + ';')

    def handle_decl(self, decl):
        self.output.append('<!' + decl + '>')

    def handle_comment(self, data):
        self.output.append('<!--' + data + '-->')


class References:
    def __init__(self, source_origin, public, page, routes, assets=None, files=None):
        self.source_origin = source_origin
        self.public_origin = public
        self.page = page
        self.routes = routes
        self.assets = assets
        self.files = files

    def __call__(self, value, asset=False):
        if value.startswith('#'):
            return value
        if value.startswith('data:'):
            require(asset and value.startswith('data:image/'), 'URL data non prise en charge.')
            return value
        absolute = urljoin(self.source_origin + self.page, html.unescape(value))
        url = urlsplit(absolute)
        origin = url.scheme + '://' + url.netloc
        require(origin == self.source_origin and not url.username and not url.password,
                'URL externe ou schéma non pris en charge : ' + value)
        path = safe_path(url.path)
        if asset:
            require(Path(path).suffix.lower() in ASSET_TYPES and (path.startswith(('/wp-content/uploads/', '/wp-content/themes/studio-fixture/', '/wp-includes/')) or MEDIA_PATH.fullmatch(path)),
                    'Asset non autorisé : ' + path)
            require(set(parse_qs(url.query, keep_blank_values=True)) <= {'ver'}, 'Paramètres d’asset non pris en charge.')
            if self.assets is not None:
                self.assets.add(path)
            if self.files is not None:
                require(path.lstrip('/') in self.files, 'Asset absent : ' + path)
        else:
            require(not url.query and path in self.routes, 'Route non exportée ou dynamique : ' + value)
        return path + ('#' + url.fragment if url.fragment else '')


def inventory(prototype):
    result = json.loads(prototype.wp('eval-file', '/opt/fixture/inventory.php').stdout)
    require(result['version'] == 1 and result['origin'] == prototype.url, 'Inventaire invalide.')
    require(0 < len(result['routes']) <= 200, 'Limite de 200 routes dépassée ou inventaire vide.')
    return result


def technical_revision():
    files = sorted((ROOT / 'prototype/wordpress').rglob('*'))
    files += [ROOT / 'prototype/compose.yaml', ROOT / 'prototype/dependencies.json', Path(__file__)]
    return digest(json_bytes({str(path.relative_to(ROOT)): digest(path.read_bytes()) for path in files if path.is_file()}))


def scan_bytes(data, secrets_to_check=()):
    for marker in PRIVATE_MARKERS:
        require(marker not in data, 'Marqueur privé ou code serveur détecté.')
    for secret in secrets_to_check:
        require(not secret or secret not in data, 'Secret local détecté.')
    require(not re.search(rb'(?:127\.0\.0\.1|localhost|host\.docker\.internal|https?:[^\s"<>]*\.code\b)', data, re.I), 'Adresse locale détectée.')
    require(not re.search(rb'(?:/wp-admin\b|/wp-json\b|/xmlrpc\.php|/[^\s"<>?]*\.php\b)', data, re.I), 'Dépendance PHP/API non exportée détectée.')


def audit(public_dir, manifest, secrets_to_check=(), media_dir=None):
    require(public_dir.is_dir() and not public_dir.is_symlink(), 'Dossier public invalide.')
    paths = list(public_dir.rglob('*'))
    require(not any(path.is_symlink() for path in paths), 'Lien symbolique refusé dans le build.')
    files = {path.relative_to(public_dir).as_posix(): path for path in paths if path.is_file()}
    require(set(files) == set(manifest['files']), 'Fichier ajouté ou manquant dans la release.')
    allowed = {page_file(route) for route in manifest['routes']} | {'404.html', 'robots.txt', 'sitemap.xml'}
    external = manifest.get('external_assets', {})
    require(set(external) <= set(manifest['assets']), 'Média externe absent de l’inventaire.')
    if external:
        require(media_dir is not None and media_dir.is_dir() and not media_dir.is_symlink(), 'Dossier média requis.')
        media_files = list(media_dir.rglob('*'))
        require(not any(path.is_symlink() for path in media_files), 'Lien symbolique refusé dans les médias.')
        require({path.relative_to(media_dir).as_posix() for path in media_files if path.is_file()} == {Path(path).name for path in external}, 'Média manquant ou supplémentaire.')
        for path, metadata in external.items():
            match = MEDIA_PATH.fullmatch(path)
            require(bool(match), 'URL média externe invalide.')
            data = (media_dir / Path(path).name).read_bytes()
            if path.endswith('.png'):
                require(data.startswith(b'\x89PNG\r\n\x1a\n'), 'Signature PNG externe invalide.')
            require(metadata == {'sha256': digest(data), 'size': len(data), 'content_type': mimetypes.guess_type(path)[0]}
                    and match[1] == digest(data), 'Hash, taille ou type de média invalide.')
            scan_bytes(data, secrets_to_check)
    allowed |= {path.lstrip('/') for path in manifest['assets'] if path not in external}
    require(set(files) == allowed, 'Fichier hors liste publique autorisée.')
    for asset in manifest['assets']:
        require(safe_path(asset) == asset and Path(asset).suffix.lower() in ASSET_TYPES
                and (asset.startswith(('/wp-content/uploads/', '/wp-content/themes/studio-fixture/', '/wp-includes/')) or MEDIA_PATH.fullmatch(asset)),
                'Asset non autorisé dans le manifeste.')
    for name, path in files.items():
        require(not any(part.startswith('.') for part in path.relative_to(public_dir).parts), 'Fichier caché refusé.')
        data = path.read_bytes()
        require(manifest['files'][name] == {'sha256': digest(data), 'size': len(data)}, 'Hash ou taille invalide : ' + name)
        scan_bytes(data, secrets_to_check)
        route = '/' + name.removesuffix('index.html') if name.endswith('index.html') else '/' + name
        refs = References(manifest['public_origin'], manifest['public_origin'], route, manifest['routes'], files=set(files) | {path.lstrip('/') for path in external})
        if path.suffix == '.html':
            parser = Document(refs)
            parser.feed(data.decode())
            parser.close()
        elif path.suffix == '.css':
            css_rewrite(data.decode(), lambda url: refs(url, asset=True))
    return {'passed': True, 'files': len(files), 'routes': len(manifest['routes']),
            'bytes': sum(path.stat().st_size for path in files.values())}


def build(prototype, public):
    before = inventory(prototype)
    technical_before = technical_revision()
    routes = sorted(item['path'] for item in before['routes'])
    assets = set()
    files = {}
    for route in routes + ['/404.html']:
        is_404 = route == '/404.html'
        source = '/studio-export-missing-page/' if is_404 else route
        data, content_type = fetch(prototype.url + source, 404 if is_404 else 200)
        require(content_type == 'text/html', 'Page non HTML : ' + route)
        refs = References(prototype.url, public, source, routes, assets=assets)
        parser = Document(refs, canonical=None if is_404 else public + route)
        parser.feed(data.decode())
        parser.close()
        files['404.html' if is_404 else page_file(route)] = ''.join(parser.output).encode()
    pending = assets.copy()
    while pending:
        path = sorted(pending)[0]
        data, content_type = fetch(prototype.url + path)
        suffix = Path(path).suffix.lower()
        require(content_type in MIME_TYPES[suffix], 'Type MIME invalide : ' + path)
        if suffix == '.css':
            refs = References(prototype.url, public, path, routes, assets=assets)
            data = css_rewrite(data.decode(), lambda url: refs(url, asset=True)).encode()
        files[path.lstrip('/')] = data
        require(len(assets) <= 200, 'Limite de 200 assets dépassée.')
        pending = {item for item in assets if item.lstrip('/') not in files}
    files['robots.txt'] = ('User-agent: *\n' + ('Disallow: /\n' if before['noindex'] else 'Allow: /\n')
                           + '\nSitemap: ' + public + '/sitemap.xml\n').encode()
    files['sitemap.xml'] = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
                            + ''.join('<url><loc>' + escape(public + route) + '</loc></url>\n' for route in routes)
                            + '</urlset>\n').encode()
    require(before == inventory(prototype) and technical_before == technical_revision(),
            'Le site ou ses sources ont changé pendant le build. Aucun build activé ; réessayer sans édition concurrente.')
    manifest = {'format_version': 1, 'source_revision': before['source_revision'],
                'technical_revision': technical_before, 'public_origin': public,
                'routes': routes, 'assets': sorted(assets), 'noindex': before['noindex'],
                'endpoints': [], 'files': {name: {'sha256': digest(data), 'size': len(data)}
                                          for name, data in sorted(files.items())}}
    manifest['release_id'] = 'static-' + digest(json_bytes(manifest))[:20]
    releases = prototype.state / 'releases'
    releases.mkdir(exist_ok=True)
    release = releases / manifest['release_id']
    secret_values = [(prototype.state / name).read_bytes() for name in ['admin-password', 'database-password', 'root-password']]
    with tempfile.TemporaryDirectory(prefix='.build-', dir=releases) as directory:
        staging = Path(directory)
        public_dir = staging / 'public'
        public_dir.mkdir()
        for name, data in files.items():
            path = public_dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        report = audit(public_dir, manifest, secret_values)
        (staging / 'manifest.json').write_bytes(json_bytes(manifest))
        (staging / 'audit.json').write_bytes(json_bytes(report))
        if release.exists():
            require((release / 'manifest.json').read_bytes() == json_bytes(manifest), 'Collision de release.')
            audit(release / 'public', manifest, secret_values)
        else:
            staging.rename(release)
    # Activation only after complete validation; previous immutable release retained.
    temporary_pointer = prototype.state / 'static-current.tmp'
    temporary_pointer.write_text(manifest['release_id'] + '\n')
    temporary_pointer.replace(prototype.state / 'static-current')
    print('Release : ' + manifest['release_id'])
    print(f'Audit OK : {report["routes"]} routes, {report["files"]} fichiers, {report["bytes"]} octets')
    print('Dossier public : ' + str(release / 'public'))
    return release


def current_release(prototype):
    release_id = (prototype.state / 'static-current').read_text().strip()
    require(bool(re.fullmatch(r'static-[0-9a-f]{20}', release_id)), 'Identifiant de release invalide.')
    return prototype.state / 'releases' / release_id


def server_for(release, port):
    manifest = json.loads((release / 'manifest.json').read_text())
    public = release / 'public'
    audit(public, manifest)
    routes = {route: page_file(route) for route in manifest['routes']}
    routes.update({path: path.lstrip('/') for path in manifest['assets']})
    routes.update({'/robots.txt': 'robots.txt', '/sitemap.xml': 'sitemap.xml'})

    class StaticHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            path = unquote(url.path)
            name = routes.get(path) if not url.query else None
            data = (public / (name or '404.html')).read_bytes()
            self.send_response(200 if name else 404)
            content_type = mimetypes.guess_type(name or '404.html')[0] or 'application/octet-stream'
            self.send_header('Content-Type', content_type + ('; charset=utf-8' if content_type.startswith('text/') else ''))
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(data)

        do_HEAD = do_GET

        def log_message(self, format, *args):
            pass

    return ThreadingHTTPServer(('127.0.0.1', port), StaticHandler)


def verify_offline(prototype):
    release = current_release(prototype)
    manifest = json.loads((release / 'manifest.json').read_text())
    running = prototype.compose('ps', '--services', '--status', 'running', capture=True).stdout.split()
    require(set(running) <= {'wordpress', 'database'}, 'Service inattendu dans le projet de fixture.')
    server = None
    try:
        prototype.compose('stop', 'wordpress', 'database')
        require(not prototype.compose('ps', '--services', '--status', 'running', capture=True).stdout.strip(), 'Le backend tourne encore.')
        try:
            urllib.request.urlopen(prototype.url, timeout=2).close()
        except (OSError, urllib.error.URLError):
            pass
        else:
            raise RuntimeError('Le port WordPress répond encore : test hors ligne refusé.')
        server = server_for(release, 0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = 'http://127.0.0.1:' + str(server.server_port)
        for path in manifest['routes'] + manifest['assets'] + ['/robots.txt', '/sitemap.xml']:
            data, _ = fetch(origin + path)
            scan_bytes(data)
        for path in ['/absente/', '/wp-admin/', '/wp-json/wp/v2/news', '/manifest.json', '/.env', '/?s=test']:
            fetch(origin + path, expected=404)
        subprocess.run(['node', str(ROOT / 'tests/prototype-browser.mjs'), origin, '--static'], check=True, timeout=90)
        report = {'passed': True, 'backend_stopped': True, 'release_id': manifest['release_id'],
                  'routes': len(manifest['routes']), 'browser': 'HTML 2 -> 4 -> 5',
                  'audit': audit(release / 'public', manifest)}
        (prototype.state / 'static-test-report.json').write_bytes(json_bytes(report))
        print('OK — Toutes les pages et ressources testées avec WordPress et MariaDB arrêtés.')
    finally:
        if server:
            server.shutdown()
            server.server_close()
        if running:
            prototype.compose('start', '--wait', '--wait-timeout', '90', *running)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['build', 'audit', 'serve', 'verify-offline'])
    parser.add_argument('--instance', default='demo')
    parser.add_argument('--public-origin', default='https://studio-demo.example')
    parser.add_argument('--port', type=int, default=8788)
    args = parser.parse_args()
    require(bool(re.fullmatch(r'[a-z][a-z0-9-]{0,24}', args.instance)), 'Instance invalide.')
    prototype = Prototype(args.instance)
    if args.command == 'build':
        build(prototype, public_origin(args.public_origin))
    elif args.command == 'verify-offline':
        verify_offline(prototype)
    elif args.command == 'audit':
        release = current_release(prototype)
        print(json.dumps(audit(release / 'public', json.loads((release / 'manifest.json').read_text()))))
    else:
        server = server_for(current_release(prototype), args.port)
        print('Aperçu statique : http://127.0.0.1:' + str(server.server_port), flush=True)
        try:
            server.serve_forever()
        finally:
            server.server_close()


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
        print('Échec : ' + str(error), file=sys.stderr)
        sys.exit(1)
