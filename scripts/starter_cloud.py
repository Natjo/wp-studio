#!/usr/bin/env python3
"""Bounded public exporter for the pinned Lonsdale starter. Private packages stay local."""
import argparse
import base64
import hashlib
import html
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
import time
from urllib.parse import urljoin, urlsplit
import urllib.request

from starter import StarterRuntime, THEME, LOCK
from prototype import ROOT
from static_build import require, digest, json_bytes, public_origin, page_file, safe_path, fetch, URL_CSS, scan_bytes
from cloudflare import wrangler, http
import export_options
import asset_version
import site_config

# Legacy aliases remain for historical fixtures; operations resolve their site.
NAME = site_config.DEFAULT.worker_name
PUBLIC = site_config.DEFAULT.public_origin
ACCOUNT = site_config.DEFAULT.account_id
BUCKET = site_config.DEFAULT.media_bucket
WORKER = ROOT / 'cloud/starter-worker/src/index.ts'
COMPATIBILITY = '2026-09-08'
MEDIA_CACHE = 'workers-cache-v1'
PREFIX = '/wp-content/themes/' + THEME + '/assets/'
ASSETS = {'.css', '.js', '.mjs', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.avif', '.svg', '.ico', '.woff', '.woff2', '.json', '.webmanifest'}
MEDIA_TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.avif': 'image/avif', '.gif': 'image/gif'}
BACKEND = re.compile(r'(?:wp-admin|wp-login\.php|admin-ajax\.php|wp-json|rest_route|ParamsData|STUDIO_(?:STARTER_)?(?:DRAFT|PRIVATE)_SENTINEL)', re.I)
SCRIPT = re.compile(r'<script\b([^>]*)>(.*?)</script\s*>', re.I | re.S)
STYLE = re.compile(r'<style\b[^>]*>(.*?)</style\s*>', re.I | re.S)


def entry_source(media_cache=False):
    if not media_cache:
        return 'import { createWorker } from "./worker";\nimport data from "./release-data.json";\nexport default createWorker(data);\n'
    return '''import { WorkerEntrypoint } from "cloudflare:workers";
import { createWorker, cacheableMediaRequest, conditionalMediaResponse } from "./worker";
import data from "./release-data.json";
const worker = createWorker(data);
export class PublicMediaCache extends WorkerEntrypoint {
  async fetch(request) {
    if (!cacheableMediaRequest(request)) return new Response(null, { status: 404, headers: { "Cache-Control": "no-store" } });
    return worker.fetch(request, this.env);
  }
}
export default {
  async fetch(request, env, ctx) {
    if (cacheableMediaRequest(request)) {
      const headers = new Headers(request.headers);
      headers.delete("If-None-Match");
      const response = await ctx.exports.PublicMediaCache.fetch(new Request(request, { headers }));
      return conditionalMediaResponse(request, response);
    }
    return worker.fetch(request, env);
  }
};
'''


def legacy_entry_source():
    return 'import { createWorker } from ' + json.dumps(str(WORKER)) + ';\nimport data from "./release-data.json";\nexport default createWorker(data);\n'


def configuration(bundle, media_cache=False, site=None):
    site = site or site_config.DEFAULT
    require(not site.managed, 'La publication de ce site passe par le service agence, sans Wrangler local.')
    config = {'name': site.worker_name, 'account_id': site.account_id, 'main': str(bundle / 'entry.ts'), 'compatibility_date': COMPATIBILITY,
            'workers_dev': True, 'preview_urls': False, 'send_metrics': False,
            'assets': {'directory': str(bundle / 'public'), 'binding': 'ASSETS', 'run_worker_first': True, 'html_handling': 'none', 'not_found_handling': 'none'},
            'r2_buckets': [{'binding': 'PUBLIC_MEDIA', 'bucket_name': site.media_bucket}]}
    if media_cache:
        config['cache'] = {'enabled': False, 'cross_version_cache': False}
        config['exports'] = {'PublicMediaCache': {'type': 'worker', 'cache': {'enabled': True}}}
    return config


def strip_localization(document, source):
    def replace(match):
        attrs, body = match.groups()
        if re.search(r'\bsrc\s*=', attrs, re.I):
            require(not body.strip(), 'Corps de script externe inattendu.')
            return match.group()
        if re.search(r'\btype=[\'"]application/ld\+json[\'"]', attrs, re.I):
            require(isinstance(json.loads(body), (dict, list)), 'Données JSON-LD invalides.')
            return match.group()
        require(re.search(r'\bid=[\'"]app-js-js-extra[\'"]', attrs), 'Script inline inconnu.')
        clean = body.strip().removeprefix('/* <![CDATA[ */').removesuffix('/* ]]> */').strip()
        parsed = re.fullmatch(r'var ParamsData\s*=\s*(\{.*\});\s*', clean, re.S)
        require(parsed, 'Localisation WordPress inattendue.')
        value = json.loads(parsed.group(1))
        require(set(value) == {'ajaxUrl', 'nonce'} and value['ajaxUrl'] == source + '/wp-admin/admin-ajax.php'
                and re.fullmatch(r'[a-zA-Z0-9]{10}', value['nonce']), 'Localisation hors contrat.')
        return ''
    return SCRIPT.sub(replace, document)


def csp(document):
    hashes = ["'sha256-" + base64.b64encode(hashlib.sha256(body.encode()).digest()).decode() + "'" for body in STYLE.findall(document)]
    scripts = ["'sha256-" + base64.b64encode(hashlib.sha256(body.encode()).digest()).decode() + "'" for attrs, body in SCRIPT.findall(document) if not re.search(r'\bsrc\s*=', attrs, re.I)]
    return "; ".join(["default-src 'none'", "script-src 'self'" + ((' ' + ' '.join(sorted(set(scripts)))) if scripts else ''), "script-src-attr 'none'",
        "style-src 'self' " + ' '.join(sorted(set(hashes))), "style-src-attr 'unsafe-inline'",
        "img-src 'self' data:", "font-src 'self' data:", "connect-src 'self'", "media-src 'self'",
        "form-action 'self'", "base-uri 'none'", "frame-ancestors 'none'", "object-src 'none'"])


def preload_links(document, base, files):
    """Bounded hints from the final HTML; never guess font weights or responsive images."""
    class Hints(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.head = False; self.styles = []; self.fonts = []

        def handle_starttag(self, tag, attrs):
            if tag == 'head': self.head = True
            if tag != 'link' or not self.head: return
            a = dict(attrs); rel = a.get('rel', '').lower().split()
            if any(key in a for key in ['disabled', 'data-do-not-generate-a-link-header']): return
            if a.get('media', '').strip().lower() not in {'', 'all'}: return
            url = urlsplit(urljoin(base, a.get('href', '')))
            origin = urlsplit(base)
            if (url.scheme, url.netloc) != (origin.scheme, origin.netloc) or url.fragment: return
            if url.path not in files: return
            href = url.path + ('?' + url.query if url.query else '')
            if not re.fullmatch(r'/[A-Za-z0-9/_.~%?=&:+@!-]*', href): return
            if 'stylesheet' in rel and 'alternate' not in rel and url.path.endswith('.css'):
                value = '<' + href + '>; rel=preload; as=style'
                if value not in self.styles and len(self.styles) < 2: self.styles.append(value)
            elif 'preload' in rel and a.get('as') == 'font' and (a.get('crossorigin') or '').lower() != 'use-credentials':
                kind = {'.woff2': 'font/woff2', '.woff': 'font/woff'}.get(Path(url.path).suffix)
                if not kind or a.get('type', kind) != kind: return
                value = '<' + href + '>; rel=preload; as=font; type="' + kind + '"; crossorigin'
                if value not in self.fonts and len(self.fonts) < 2: self.fonts.append(value)

        def handle_endtag(self, tag):
            if tag == 'head': self.head = False

    parser = Hints(); parser.feed(document)
    result = []
    for hint in parser.styles + parser.fonts:
        if len(', '.join(result + [hint]).encode()) <= 2048: result.append(hint)
    return result


class Inspect(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []
        self.runtime_links = []
        self.resources = []
        self.main_text = []
        self.main = False
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        require(tag not in {'base', 'iframe', 'object', 'embed'}, 'Élément dynamique inconnu : ' + tag)
        require(not any(k.startswith('on') or k == 'nonce' for k in a), 'Attribut actif inattendu.')
        if tag == 'script': require(bool(a.get('src')) or a.get('type') == 'application/ld+json', 'Script inline restant.')
        if tag == 'form':
            require(a.get('action') == '/recherche/' and a.get('method', '').lower() == 'get', 'Formulaire hors contrat.')
        if tag == 'main': self.main = True
        if tag in {'script', 'style'}: self.skip += 1
        for key in ['src', 'poster', 'data-src', 'data-poster', 'xlink:href']:
            if a.get(key): self.resources.append(a[key])
        if a.get('href'):
            rel = (a.get('rel') or '').lower().split()
            seo_link = tag == 'link' and ('canonical' in rel or ('alternate' in rel and a.get('hreflang')))
            (self.links if tag == 'a' or seo_link else self.resources).append(a['href'])
            if tag == 'a': self.runtime_links.append(a['href'])
        for value in a.get('srcset', '').split(','):
            if value.strip(): self.resources.append(value.strip().split()[0])
        if a.get('style'):
            self.resources.extend(match.group(2) for match in URL_CSS.finditer(a['style']))

    def handle_endtag(self, tag):
        if tag in {'script', 'style'}: self.skip = max(0, self.skip - 1)
        if tag == 'main': self.main = False

    def handle_data(self, data):
        if self.main and not self.skip: self.main_text.append(data)


def rewrite(document, source, public, media):
    document = strip_localization(document, source)
    # This pinned theme deliberately returns 404 for RSS; remove its stale discovery tags.
    document = re.sub(r'<link\b(?=[^>]*\btype=[\'"]application/(?:rss|atom)\+xml[\'"])[^>]*>', '', document, flags=re.I)
    document = document.replace(source, public).replace(source.replace('/', r'\/'), public.replace('/', r'\/'))
    for old, new in sorted(media.items(), key=lambda item: -len(item[0])):
        document = document.replace(public + old, public + new).replace(old, new)
    def search_form(match):
        tag = match.group()
        classes = re.search(r'\bclass=[\'"]([^\'"]*)[\'"]', tag, re.I)
        require(classes and {'search-form', 'header-search'} <= set(classes.group(1).split()), 'Formulaire inconnu à adapter.')
        require(re.search(r'\bmethod=[\'"]get[\'"]', tag, re.I), 'Méthode de formulaire inconnue.')
        return re.sub(r'(\baction=)[\'"][^\'"]*[\'"]', r'\1"/recherche/"', tag, flags=re.I)
    document = re.sub(r'<form\b[^>]*>', search_form, document, flags=re.I)
    document = re.sub(r'/page/1/(?=[\'"?#])', '/', document)
    require(not BACKEND.search(document), 'Référence backend ou contenu privé dans le HTML public.')
    require('127.0.0.1' not in document and 'localhost' not in document and source not in document, 'Origine locale restante.')
    return document


def dependency(value, base, public, files, media, routes, resource=True):
    value = html.unescape(value.strip())
    if not value or value.startswith('#') or (resource and value.startswith('data:')): return
    url = urlsplit(urljoin(base, value))
    if url.scheme in {'mailto', 'tel'} and not resource: return
    require(url.scheme in {'https', 'http'}, 'Schéma non pris en charge : ' + value[:100])
    if url.scheme + '://' + url.netloc != public:
        require(not resource, 'Ressource distante : ' + value[:150])
        return
    path = safe_path(url.path or '/')
    if resource:
        require(path in files or path in media, 'Ressource manquante : ' + path)
    else:
        require(path in routes or path in files or path in media, 'Lien interne absent de l’export : ' + path)


def relative_documents(documents, public):
    result = subprocess.run(['node', str(ROOT / 'scripts/relative_urls.mjs')],
        input=json_bytes({'documents': documents, 'public_origin': public}), capture_output=True, timeout=120, cwd=ROOT)
    require(result.returncode == 0, 'Conversion des URL publiques échouée ; export interrompu.')
    converted = json.loads(result.stdout)
    require(isinstance(converted, dict) and set(converted) == set(documents)
            and all(isinstance(value, str) for value in converted.values()), 'Résultat de conversion des URL invalide.')
    return converted


def require_relative(value, public):
    value = html.unescape(value.strip())
    if re.match(r'^(?:https?:)?//', value, re.I):
        parsed = urlsplit(urljoin(public, value))
        require(parsed.scheme + '://' + parsed.netloc != public, 'URL interne absolue dans une référence de navigation ou de ressource.')


def audit(bundle):
    data = json.loads((bundle / 'release-data.json').read_text())
    unsigned = {k: v for k, v in data.items() if k != 'release_id'}
    require(data['release_id'] == 'starter-' + digest(json_bytes(unsigned))[:20], 'Identifiant de release incohérent.')
    require(data.get('media_cache') in {None, MEDIA_CACHE}, 'Politique de cache non approuvée.')
    media_cache = data.get('media_cache') == MEDIA_CACHE
    require(json.loads((bundle / 'wrangler.json').read_text()) == configuration(bundle, media_cache, site_config.for_release(data)), 'Configuration Cloudflare non approuvée.')
    entries = {entry_source(True)} if media_cache else {entry_source(), legacy_entry_source()}
    require((bundle / 'entry.ts').read_text() in entries, 'Entrée Worker modifiée.')
    public = data['public_origin']
    require(data.get('url_policy') in {None, 'root-relative-v1'}, 'Politique d’URL inconnue.')
    if data.get('url_policy'):
        require(re.fullmatch(r'[0-9a-f]{64}', data.get('url_rewriter_hash', '')), 'Empreinte de conversion des URL invalide.')
    if 'export_options' in data:
        options = data['export_options']; sizes = data.get('html_sizes', {})
        require(isinstance(options, dict) and set(options) == {'minify_html'} and type(options['minify_html']) is bool,
                'Options d’export non approuvées.')
        require(set(sizes) == {'input_bytes', 'output_bytes'} and all(type(value) is int and value >= 0 for value in sizes.values()),
                'Tailles HTML invalides.')
        if options['minify_html']:
            engine = data.get('html_minifier') or {}
            require(set(engine) == {'engine', 'profile', 'script_hash'} and engine['engine'] == 'html-minifier-terser@7.2.0'
                    and engine['profile'] == 'studio-conservative-v1' and re.fullmatch(r'[0-9a-f]{64}', engine['script_hash']),
                    'Profil de minification non approuvé.')
        else: require(data.get('html_minifier') is None, 'Minification inattendue.')
    expected = {page['file']: data['page_hashes'][path] for path, page in data['pages'].items()}
    expected.update({name.lstrip('/'): sha for name, sha in data['files'].items()})
    actual = {p.relative_to(bundle / 'public').as_posix() for p in (bundle / 'public').rglob('*') if p.is_file()}
    require(actual == set(expected), 'Artefact public inattendu ou manquant.')
    for name, sha in expected.items():
        path = bundle / 'public' / name
        require(not path.is_symlink() and digest(path.read_bytes()) == sha, 'Artefact modifié : ' + name)
        content = path.read_bytes()
        scan_bytes(content)
        if path.suffix in {'.html', '.js', '.mjs', '.css', '.json', '.svg', '.webmanifest'}:
            text = content.decode()
            require(not BACKEND.search(text), 'Référence backend dans ' + name)
            require(not re.search(r'(?:https?:)?//(?:127\.0\.0\.1|localhost)(?=[:/])', text), 'Origine locale dans ' + name)
            if path.suffix == '.css':
                for match in URL_CSS.finditer(text): dependency(match.group(2), public + '/' + name, public, data['files'], data['media'], data['pages'])
    for route, page in data['pages'].items():
        document = (bundle / 'public' / page['file']).read_text()
        require(page['csp'] == csp(document), 'CSP différente du HTML.')
        if 'preload_links' in page:
            require(page['preload_links'] == (preload_links(document, public + route, data['files']) if page['status'] == 200 else []),
                    'Preloads différents des ressources prioritaires du HTML.')
        parser = Inspect(); parser.feed(document)
        if data.get('url_policy') == 'root-relative-v1':
            for value in parser.resources + parser.runtime_links: require_relative(value, public)
        for value in parser.resources: dependency(value, public + route, public, data['files'], data['media'], data['pages'])
        for value in parser.links: dependency(value, public + route, public, data['files'], data['media'], data['pages'], False)
        for body in STYLE.findall(document):
            for match in URL_CSS.finditer(body):
                dependency(match.group(2), public + route, public, data['files'], data['media'], data['pages'])
                if data.get('url_policy') == 'root-relative-v1': require_relative(match.group(2), public)
    for route, item in data['media'].items():
        content = (bundle / route.lstrip('/')).read_bytes()
        require(len(content) == item['size'] and digest(content) == item['sha256'], 'Média modifié.')
    if 'html_sizes' in data:
        require(data['html_sizes']['output_bytes'] == sum(len((bundle / 'public' / page['file']).read_bytes()) for page in data['pages'].values()),
                'Taille finale du HTML différente du manifeste.')
    frozen = bundle / 'worker.ts'
    require(frozen.is_file() and not frozen.is_symlink() and digest(frozen.read_bytes()) == data['worker_hash'], 'Snapshot Worker absent ou modifié.')
    asset_version.audit(data, bundle, PREFIX)
    return data


def require_technical_ready(runtime):
    pending = runtime.state / 'technical-updates/pending.json'
    if pending.exists():
        journal = json.loads(pending.read_text())
        require(journal.get('state') in {'applied', 'rolled_back', 'recovered', 'aborted'},
                'Rétablir la mise à jour technique interrompue avant de publier.')


def optimize_documents(documents, enabled):
    before = sum(len(doc.encode()) for doc in documents.values())
    if enabled:
        result = subprocess.run(['node', str(ROOT / 'scripts/html_minify.mjs')], input=json_bytes(documents),
            capture_output=True, timeout=120, cwd=ROOT)
        require(result.returncode == 0, 'La minification HTML a échoué ; export interrompu.')
        optimized = json.loads(result.stdout)
        require(isinstance(optimized, dict) and set(optimized) == set(documents)
                and all(isinstance(doc, str) for doc in optimized.values()), 'Résultat de minification invalide.')
        documents = optimized
    return documents, {'input_bytes': before, 'output_bytes': sum(len(doc.encode()) for doc in documents.values())}


def render_documents(origin, routes, public, mapping, asset_prefix, workers=4):
    """Render independent routes with bounded concurrency and stable output order."""
    cases = [(route, route, 200) for route in sorted(routes)]
    cases.append(('/__404/', '/__studio_public_missing__/', 404))
    def render(case):
        target, source, expected = case
        body, kind = fetch(origin + source, expected=expected)
        require(kind == 'text/html', 'Type HTML manquant : ' + source)
        return target, asset_version.reference(rewrite(body.decode(), origin, public, mapping), PREFIX, asset_prefix)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return dict(pool.map(render, cases))


def build(runtime, public=None):
    site = site_config.load(runtime)
    require(not site.managed, 'Le service de publication agence doit être raccordé avant cet export.')
    require(public is None or public == site.public_origin, 'Origine différente de la configuration du site.')
    public = site.public_origin
    require_technical_ready(runtime)
    options = export_options.read(runtime)
    public = public_origin(public)
    before = runtime.report()
    require(before['runtime']['wordpress'] == LOCK['wordpress'], 'Version WordPress différente.')
    inventory = json.loads(runtime.wp('eval-file', '/opt/studio-starter/public-routes.php').stdout)
    routes = set()
    for url in inventory['urls']:
        parts = urlsplit(url)
        require(url.startswith(runtime.url + '/') and not parts.query and not parts.fragment, 'Route source hors contrat.')
        if parts.path != '/wp-static/error/404/': routes.add(safe_path(parts.path))
    require(0 < len(routes) <= 100, 'Inventaire hors limite.')
    # Technical sources remain in the authenticated package. Publish frontend files only.
    files = {}
    assets = runtime.content / 'themes' / THEME / 'assets'
    for path in sorted(assets.rglob('*')):
        if not path.is_file(): continue
        require(not path.is_symlink(), 'Lien symbolique dans les assets.')
        name = path.relative_to(assets).as_posix()
        if path.suffix not in ASSETS or any(part.startswith('.') for part in Path(name).parts) or re.search(r'(?:^|/)admin(?:[.-]|/)', name): continue
        content = path.read_bytes()
        if path.suffix in {'.js', '.mjs', '.css'}:
            text = content.decode()
            text = re.sub(r'/\*[#@]\s*sourceMappingURL=.*?\*/|//[#@]\s*sourceMappingURL=[^\n]*', '', text, flags=re.S)
            require('ParamsData' not in text, 'Le JS utilise désormais ParamsData : adaptation requise.')
            content = text.encode()
        if path.suffix == '.svg':
            require(not re.search(rb'<script\b|\bon[a-z]+\s*=|<foreignObject\b', content, re.I), 'SVG actif non pris en charge.')
        files[PREFIX + name] = content
    files, assets_version = asset_version.version(files, PREFIX)
    media = {}; media_content = {}; mapping = {}
    for relative, expected in before['content']['media_files'].items():
        path = runtime.content / 'uploads' / relative
        require(path.suffix in MEDIA_TYPES and not path.is_symlink(), 'Média hors contrat.')
        content = path.read_bytes(); sha = digest(content); route = '/media/' + sha + path.suffix
        require(sha == expected, 'Média modifié pendant le build.')
        mapping['/wp-content/uploads/' + relative] = route
        media[route] = {'key': 'starter' + route, 'type': MEDIA_TYPES[path.suffix], 'size': len(content), 'sha256': sha}
        media_content[route] = content
    render_started = time.monotonic()
    documents = render_documents(runtime.url, routes, public, mapping, assets_version['prefix'])
    render_seconds = round(time.monotonic() - render_started, 3)
    print(f'Export — rendu HTML : {render_seconds:.3f} s ({len(documents)} routes, 4 requêtes maximum).', flush=True)
    # Uploads may also belong to drafts/private content: expose only files referenced by public HTML.
    used_media = {route for route in media if any(route in document for document in documents.values())}
    media = {route: item for route, item in media.items() if route in used_media}
    media_content = {route: content for route, content in media_content.items() if route in used_media}
    search = []
    for post in inventory['search']:
        route = urlsplit(post['url']).path
        require(route in documents, 'Page de recherche non exportée.')
        parser = Inspect(); parser.feed(documents[route])
        search.append({'title': post['title'], 'url': route, 'text': ' '.join(' '.join(parser.main_text).split())})
    shell = re.sub(r'<main\b[^>]*>.*?</main\s*>', '<!--STUDIO_SEARCH_MAIN-->', documents['/'], count=1, flags=re.S | re.I)
    require(shell != documents['/'] and shell.count('<!--STUDIO_SEARCH_MAIN-->') == 1, 'Gabarit de recherche introuvable.')
    shell = re.sub(r'<link rel="canonical"[^>]*>', '<link rel="canonical" href="' + public + '/recherche/">', shell)
    shell = shell.replace('</head>', '<style>.studio-search{max-width:70rem;margin:10rem auto 4rem;padding:0 1.5rem}.studio-search form{display:flex;gap:1rem;flex-wrap:wrap;margin:2rem 0}.studio-search ul{display:grid;gap:2rem;margin:2rem 0}.studio-search input,.studio-search button{padding:.75rem;border:1px solid currentColor}.studio-search h1{font-size:2rem}.studio-search h2{font-size:1.4rem}</style></head>')
    documents['/recherche/'] = shell
    documents = relative_documents(documents, public)
    documents, html_sizes = optimize_documents(documents, options['minify_html'])
    files['/robots.txt'] = ('User-agent: *\nDisallow: /\nSitemap: ' + public + '/sitemap.xml\n').encode()
    files['/sitemap.xml'] = ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + ''.join('<url><loc>' + html.escape(public + route) + '</loc></url>' for route in sorted(routes)) + '</urlset>\n').encode()
    files['/favicon.ico'] = files[PREFIX + 'favicon/favicon.ico']
    pages = {route: {'file': '404.html' if route == '/__404/' else page_file(route), 'csp': csp(doc),
                     'preload_links': preload_links(doc, public + route, files) if route != '/__404/' else [],
                     'status': 404 if route == '/__404/' else 200} for route, doc in documents.items()}
    data = {'public_origin': public, 'pages': pages, 'files': {path: digest(content) for path, content in files.items()},
            'page_hashes': {path: digest(doc.encode()) for path, doc in documents.items()}, 'media': media, 'search': search,
            'site_config': site.as_dict(), 'source_revision': before['content_revision'], 'git_commit': LOCK['commit'], 'worker_hash': digest(WORKER.read_bytes()),
            'asset_version': assets_version,
            'url_policy': 'root-relative-v1', 'url_rewriter_hash': digest((ROOT / 'scripts/relative_urls.mjs').read_bytes()),
            'compatibility_date': COMPATIBILITY, 'media_cache': MEDIA_CACHE, 'exporter_hash': digest(Path(__file__).read_bytes()),
            'export_options': options, 'html_sizes': html_sizes,
            'html_minifier': {'engine': 'html-minifier-terser@7.2.0', 'profile': 'studio-conservative-v1',
                'script_hash': digest((ROOT / 'scripts/html_minify.mjs').read_bytes())} if options['minify_html'] else None,
            'routes_helper_hash': digest((ROOT / 'prototype/starter/public-routes.php').read_bytes())}
    release = 'starter-' + digest(json_bytes(data))[:20]; data['release_id'] = release
    require(runtime.report()['content_revision'] == before['content_revision'], 'Contenu modifié pendant le build.')
    require(export_options.read(runtime) == options, 'Les options d’export ont changé pendant le build ; relancez la publication.')
    secrets = [(runtime.state / name).read_bytes() for name in ['admin-password', 'database-password', 'root-password']]
    for content in [*files.values(), *media_content.values(), *[doc.encode() for doc in documents.values()], json_bytes(search)]: scan_bytes(content, secrets)
    bundle = runtime.state / 'starter-cloud/releases' / release
    if bundle.exists():
        require(audit(bundle) == data, 'Release existante différente.')
        return bundle
    bundle.mkdir(parents=True)
    for path, content in files.items():
        target = bundle / 'public' / path.lstrip('/'); target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(content)
    for route, page in pages.items():
        target = bundle / 'public' / page['file']; target.parent.mkdir(parents=True, exist_ok=True); target.write_text(documents[route])
    for route, content in media_content.items():
        target = bundle / route.lstrip('/'); target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(content)
    (bundle / 'release-data.json').write_bytes(json_bytes(data))
    (bundle / 'worker.ts').write_bytes(WORKER.read_bytes())
    (bundle / 'entry.ts').write_text(entry_source(True))
    (bundle / 'wrangler.json').write_bytes(json_bytes(configuration(bundle, True, site)))
    audit(bundle)
    (runtime.state / 'starter-cloud/latest.json').write_bytes(json_bytes({'release_id': release, 'bundle': str(bundle)}))
    return bundle


def checked_response(origin, path, release, expected_status, expected_hash=None, extra_headers=None, expected_etag=None, immutable=False):
    require(not immutable or (expected_status == 200 and expected_hash is not None)
            or (expected_status == 304 and expected_etag is not None), 'Preuve de contenu immuable requise.')
    last = 'aucune réponse'
    for attempt in range(30):
        try:
            status, body, headers = http(origin + path, extra_headers=extra_headers)
            last = 'HTTP ' + str(status) + ', release ' + str(headers.get('X-Studio-Release'))
            valid = status == expected_status and (immutable or headers.get('X-Studio-Release') == release)
            if expected_hash is not None: valid = valid and digest(body) == expected_hash
            if expected_status == 304:
                valid = valid and not body
                if expected_etag:
                    valid = valid and headers.get('ETag', '').removeprefix('W/') == expected_etag.removeprefix('W/')
            if valid: return status, body, headers
        except OSError:
            last = 'erreur réseau transitoire'
        if attempt < 29: time.sleep(1)
    raise RuntimeError('Réponse distante non confirmée pour ' + path + ' : ' + last)


def verify_behaviour(origin, workers=8, public=PUBLIC):
    """Independent security and search checks; never skip a probe."""
    private = ['/absent/', '/wp-admin/', '/wp-login.php', '/wp-json/wp/v2/users', '/wp-config.php',
               '/database/wordpress.sql', '/release-data.json', '/?preview=true', '/?rest_route=/wp/v2/users',
               '/media/' + '0' * 64 + '.png']
    cases = [('private', path) for path in private]
    cases += [('post', '/'), ('search', '/recherche/?s=Actualit%C3%A9'),
              ('escaped', '/recherche/?s=%3Cscript%3Ealert%281%29%3C%2Fscript%3E')]
    cases += [('invalid', '/recherche/' + query) for query in ['?s=a&s=b', '?s=' + 'a' * 121, '?other=1']]
    cases.append(('head', '/'))
    def check(case):
        kind, path = case
        method = 'POST' if kind == 'post' else 'HEAD' if kind == 'head' else 'GET'
        status, body, headers = http(origin + path, method=method)
        if kind == 'private':
            edge_blocked = origin == public and path == '/wp-config.php' and status == 403 and headers.get('Server') == 'cloudflare' and not headers.get('X-Studio-Release')
            require((status == 404 or edge_blocked) and not headers.get('Set-Cookie'), 'Route privée ou inconnue accessible : ' + path)
            require(not headers.get('Link'), 'Preload sur une route privée ou inconnue.')
            return path if edge_blocked else None
        if kind == 'post': require(status == 405 and headers.get('Allow') == 'GET, HEAD', 'Écriture publique autorisée.')
        elif kind == 'search': require(status == 200 and 'Actualité Studio 5' in body.decode() and 'STUDIO_STARTER_' not in body.decode(), 'Recherche publique incorrecte.')
        elif kind == 'escaped': require(status == 200 and b'<script>alert(1)</script>' not in body and b'&lt;script&gt;' in body, 'Échappement de recherche incorrect.')
        elif kind == 'invalid': require(status == 400, 'Recherche invalide acceptée.')
        elif kind == 'head': require(status == 200 and not body, 'HEAD incorrect.')
    with ThreadPoolExecutor(max_workers=workers) as pool:
        return [path for path in pool.map(check, cases) if path]


def verify(bundle, origin):
    data = audit(bundle)
    cases = [(route, page['status'], data['page_hashes'][route]) for route, page in data['pages'].items() if route not in {'/recherche/', '/__404/'}]
    cases += [(path, 200, sha) for path, sha in data['files'].items()]
    cases += [(path, 200, item['sha256']) for path, item in data['media'].items()]
    def check(case):
        path, expected_status, expected_hash = case
        immutable = path in data['media'] or bool(data.get('asset_version') and path.startswith(data['asset_version']['prefix']))
        status, body, headers = checked_response(origin, path, data['release_id'], expected_status, expected_hash, immutable=immutable)
        require(not headers.get('Set-Cookie'), 'Cookie public inattendu.')
        if not immutable: require(headers.get('X-Studio-Release') == data['release_id'], 'Version publique différente.')
        else: require(headers.get('Cache-Control') == 'public, max-age=31536000, immutable', 'Cache long immuable absent.')
        if path in data['pages']:
            page = data['pages'][path]
            require(headers.get('Content-Security-Policy') == page['csp'], 'CSP distante différente.')
            if 'preload_links' in page:
                require(headers.get('Link') == (', '.join(page['preload_links']) or None), 'Preloads HTTP différents : ' + path)
        if path in data['media']:
            require(headers.get_content_type() == data['media'][path]['type'], 'Type média différent.')
            checked_response(origin, path, data['release_id'], 304,
                extra_headers={'If-None-Match': headers['ETag']}, expected_etag=headers['ETag'], immutable=True)
        if data.get('asset_version') and path.startswith(data['asset_version']['prefix']):
            require(headers.get('Cache-Control') == 'public, max-age=31536000, immutable', 'Cache long des assets absent.')
            checked_response(origin, path, data['release_id'], 304,
                extra_headers={'If-None-Match': headers['ETag']}, expected_etag=headers['ETag'], immutable=True)
    with ThreadPoolExecutor(max_workers=8) as pool: list(pool.map(check, cases))
    edge_refusals = verify_behaviour(origin, public=data['public_origin'])
    result = {'release_id': data['release_id'], 'origin': origin, 'pages': len(data['pages']) - 2,
              'assets': len(data['files']), 'r2_media': len(data['media']), 'edge_refusals': edge_refusals, 'status': 'verified'}
    print(json.dumps(result, ensure_ascii=False))
    (bundle / ('remote-verification.json' if origin == data['public_origin'] else 'local-verification.json')).write_bytes(json_bytes(result))
    # Only the locked release manager may activate a version. Standalone verification
    # must not overwrite an in-progress publication/rollback record.
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['build', 'audit', 'dev', 'publish', 'verify'])
    parser.add_argument('--instance', default=site_config.DEFAULT.instance)
    parser.add_argument('--bundle', type=Path)
    parser.add_argument('--origin')
    args = parser.parse_args(); runtime = StarterRuntime(args.instance)
    site = site_config.load(runtime)
    args.origin = args.origin or site.public_origin
    if args.command == 'build':
        print(build(runtime, args.origin)); return
    require(args.bundle is not None, '--bundle requis.'); bundle = args.bundle.resolve(); data = audit(bundle)
    if args.command == 'audit': print(data['release_id']); return
    if args.command == 'verify': verify(bundle, args.origin); return
    if args.command == 'dev':
        require((bundle / 'entry.ts').read_text() == entry_source(), 'Release historique : utiliser son rollback distant sans recompiler.')
        for path, item in data['media'].items():
            wrangler('r2', 'object', 'put', site.media_bucket + '/' + item['key'], '--file', bundle / path.lstrip('/'), '--content-type', item['type'], '--local', '--persist-to', bundle / 'state', '-c', bundle / 'wrangler.json', capture=True)
        subprocess.run([str(ROOT / 'node_modules/.bin/wrangler'), 'dev', '--local', '-c', str(bundle / 'wrangler.json'), '--port', '8791', '--ip', '127.0.0.1', '--inspector-port', '0', '--persist-to', str(bundle / 'state'), '--show-interactive-dev-session=false'], cwd=ROOT, check=True); return
    require(args.origin == site.public_origin, 'Origine différente du site configuré.')
    from starter_release import publish
    publish(runtime, bundle)


if __name__ == '__main__':
    try: main()
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
        print('Échec : ' + str(error), file=sys.stderr); sys.exit(1)
