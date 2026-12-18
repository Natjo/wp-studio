#!/usr/bin/env python3
"""Prepare and exercise the public Cloudflare prototype; remote actions are explicit."""
import argparse
from functools import lru_cache
import html
import json
import os
from pathlib import Path
import re
import socket
import sqlite3
import ssl
import subprocess
import sys
import time
from urllib.parse import urlencode
import urllib.error
import urllib.request

from prototype import Prototype, ROOT
from static_build import audit, build, digest, inventory, json_bytes, public_origin, require, scan_bytes, technical_revision
from media_build import derive_public

FIELDS = ['id', 'date', 'date_gmt', 'modified', 'modified_gmt', 'slug', 'status', 'type',
          'link', 'title', 'content', 'excerpt', 'news_topic', 'acf']
WRANGLER = ROOT / 'node_modules/.bin/wrangler'
SCHEMA = ROOT / 'cloud/migrations/0001-public.sql'
WORKER = ROOT / 'cloud/public-worker/src/index.ts'


def wrangler(*args, capture=False, account=None):
    env = {**os.environ, 'WRANGLER_SEND_METRICS': 'false',
           'WRANGLER_LOG_PATH': str(ROOT / '.local/wrangler-logs')}
    if account:
        env['CLOUDFLARE_ACCOUNT_ID'] = account
    result = subprocess.run([str(WRANGLER), *map(str, args)], cwd=ROOT, env=env, text=True,
                            capture_output=capture, timeout=300)
    require(result.returncode == 0, ('Wrangler : ' + result.stderr[-3000:]) if capture else 'Commande Wrangler échouée.')
    return result


def normalized(data, source, public):
    if isinstance(data, str):
        return data.replace(source, public)
    if isinstance(data, list):
        return [normalized(item, source, public) for item in data]
    if isinstance(data, dict):
        return {key: normalized(item, source, public) for key, item in data.items()}
    return data


def validate_projection(projection, secrets_to_check=()):
    require(projection['version'] == 1 and 0 < len(projection['posts']) <= 100, 'Projection invalide.')
    posts = projection['posts']
    ids = {post['id'] for post in posts}
    terms = {term['id'] for term in projection['terms']}
    require(len(ids) == len(posts) and all(type(value) is int and value > 0 for value in ids | terms), 'IDs de projection invalides.')
    require(len(terms) == len(projection['terms']) and all(set(term) == {'id', 'slug', 'name', 'count'}
            for term in projection['terms']), 'Champs de thématique hors contrat.')
    for post in posts:
        require(set(post) == set(FIELDS) and post['status'] == 'publish' and post['type'] == 'news', 'Champs ou statut non publics.')
        acf = post['acf']
        require(set(acf) == {'subtitle', 'image', 'related', 'panel'} and set(acf['panel']) == {'label', 'linked_news'}, 'ACF hors contrat.')
        require(type(acf['image']) is int and acf['image'] > 0 and isinstance(acf['subtitle'], str)
                and isinstance(acf['panel']['label'], str), 'Types ACF hors contrat.')
        require(post['content'].get('protected') is False and post['excerpt'].get('protected') is False, 'Contenu protégé.')
        require(set(acf['related']) <= ids and (acf['panel']['linked_news'] is None or acf['panel']['linked_news'] in ids), 'Relation non publique.')
        require(set(post['news_topic']) <= terms, 'Thématique absente.')
    scan_bytes(json_bytes(projection), secrets_to_check)


def sql_value(value):
    if type(value) is int:
        return str(value)
    require(isinstance(value, str) and '\x00' not in value, 'Valeur SQL non prise en charge.')
    return "'" + value.replace("'", "''") + "'"


def projection_sql(projection, release, static_id, projection_hash):
    def insert(table, values):
        return 'INSERT OR IGNORE INTO ' + table + ' VALUES (' + ','.join(map(sql_value, values)) + ');\n'
    sql = SCHEMA.read_text() + '\n' + insert('releases', [release, projection_hash, static_id])
    for post in projection['posts']:
        sql += insert('public_posts', [release, post['id'], post['slug'], post['date_gmt'],
                                      html.unescape(post['title']['rendered']), json.dumps(post, ensure_ascii=False, separators=(',', ':'))])
    for term in projection['terms']:
        sql += insert('public_terms', [release, term['id'], term['slug'], term['name']])
    for post in projection['posts']:
        for term in post['news_topic']:
            sql += insert('public_relations', [release, post['id'], term])
    # Validate the actual generated SQL and FK constraints before Wrangler sees it.
    with sqlite3.connect(':memory:') as connection:
        connection.execute('PRAGMA foreign_keys = ON')
        connection.executescript(sql)
        connection.executescript(sql)  # Retry must be idempotent.
        require(connection.execute('SELECT COUNT(*) FROM public_posts').fetchone()[0] == len(projection['posts']), 'Projection SQL incohérente.')
    return sql


def paths(prototype):
    directory = prototype.state / 'cloud'
    return directory, directory / 'wrangler.local.json', directory / 'state'


def prepare(prototype, public, media_storage='assets', variant='base'):
    static_release = build(prototype, public)
    manifest = json.loads((static_release / 'manifest.json').read_text())
    require(manifest['source_revision'] == inventory(prototype)['source_revision'], 'Révision WordPress modifiée.')
    projection = json.loads(prototype.wp('eval-file', '/opt/fixture/public-export.php').stdout)
    projection = normalized(projection, prototype.url, public)
    validate_projection(projection, [(prototype.state / name).read_bytes()
                                    for name in ['admin-password', 'database-password', 'root-password']])
    require(manifest['source_revision'] == inventory(prototype)['source_revision']
            and manifest['technical_revision'] == technical_revision(), 'Sources modifiées pendant la projection.')
    public_files, media_files, public_manifest, projection, title_change = derive_public(static_release, manifest, projection, media_storage, variant)
    projection_hash = digest(json_bytes(projection))
    release = 'cf-' + digest(json_bytes([manifest['release_id'], projection_hash,
                                        digest(WORKER.read_bytes()), digest(SCHEMA.read_bytes()),
                                        digest(json_bytes(public_manifest))]))[:20]
    sql = projection_sql(projection, release, manifest['release_id'], projection_hash)
    directory, config_path, _ = paths(prototype)
    bundle = directory / 'releases' / release
    bundle.mkdir(parents=True, exist_ok=True)
    data = {'release_id': release, 'static_release_id': manifest['release_id'], 'public_origin': public,
            'projection_hash': projection_hash, 'posts': len(projection['posts']), 'terms': len(projection['terms']),
            'worker_hash': digest(WORKER.read_bytes()), 'schema_hash': digest(SCHEMA.read_bytes()),
            'sql_hash': digest(sql.encode()), 'public_manifest_hash': digest(json_bytes(public_manifest)),
            'media_storage': media_storage, 'variant': variant, 'title_change': title_change}
    artifacts = {'projection.json': json_bytes(projection), 'release.json': json_bytes(data), 'projection.sql': sql.encode(),
                 'public-manifest.json': json_bytes(public_manifest)}
    artifacts.update({'public/' + name: content for name, content in public_files.items()})
    artifacts.update({'media/' + name: content for name, content in media_files.items()})
    for name, content in artifacts.items():
        path = bundle / name
        if path.exists():
            require(path.read_bytes() == content, 'Tentative de remplacement d’un artefact immuable.')
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    audit(bundle / 'public', public_manifest, media_dir=bundle / 'media')
    config = {
        '$schema': str(ROOT / 'node_modules/wrangler/config-schema.json'),
        'name': 'wpstudio-prototype-local', 'main': str(WORKER), 'compatibility_date': '2026-09-08',
        'workers_dev': False, 'preview_urls': False, 'send_metrics': False,
        'assets': {'directory': str(bundle / 'public'), 'binding': 'ASSETS',
                   'not_found_handling': '404-page', 'run_worker_first': ['/wp-json', '/wp-json/*', '/media', '/media/*']},
        'vars': {'RELEASE_ID': release},
        'd1_databases': [{'binding': 'PUBLIC_DB', 'database_name': 'wpstudio-prototype-local',
                          'database_id': '00000000-0000-0000-0000-000000000001'}],
    }
    if media_storage == 'r2':
        config['r2_buckets'] = [{'binding': 'PUBLIC_MEDIA', 'bucket_name': 'wpstudio-prototype-media'}]
    config_path.write_bytes(json_bytes(config))
    (directory / 'current').write_text(release + '\n')
    print(f'Projection publique : {data["posts"]} actualités, {data["terms"]} thématiques, release {release}', flush=True)
    return bundle


def load_bundle(prototype, release, check_sources=True):
    directory, _, _ = paths(prototype)
    require(bool(re.fullmatch(r'cf-[0-9a-f]{20}', release)), 'Identifiant Cloudflare invalide.')
    bundle = directory / 'releases' / release
    data = json.loads((bundle / 'release.json').read_text())
    require(not check_sources or (data['worker_hash'] == digest(WORKER.read_bytes()) and data['schema_hash'] == digest(SCHEMA.read_bytes())),
            'Worker ou schéma modifié ; relancer prepare.')
    require(data['sql_hash'] == digest((bundle / 'projection.sql').read_bytes())
            and data['projection_hash'] == digest(json_bytes(json.loads((bundle / 'projection.json').read_text()))),
            'Artefacts de projection altérés.')
    static = prototype.state / 'releases' / data['static_release_id']
    audit(static / 'public', json.loads((static / 'manifest.json').read_text()))
    if 'public_manifest_hash' in data:
        require(data['public_manifest_hash'] == digest((bundle / 'public-manifest.json').read_bytes()), 'Manifeste public altéré.')
        audit(bundle / 'public', json.loads((bundle / 'public-manifest.json').read_text()), media_dir=bundle / 'media')
    return bundle, data


def current_bundle(prototype):
    return load_bundle(prototype, (paths(prototype)[0] / 'current').read_text().strip())


def public_manifest(prototype, data):
    bundle = paths(prototype)[0] / 'releases' / data['release_id']
    if (bundle / 'public-manifest.json').exists():
        return json.loads((bundle / 'public-manifest.json').read_text())
    return json.loads((prototype.state / 'releases' / data['static_release_id'] / 'manifest.json').read_text())


def seed_local(prototype):
    bundle, data = current_bundle(prototype)
    _, config, state = paths(prototype)
    wrangler('d1', 'execute', 'PUBLIC_DB', '--local', '--config', config,
             '--persist-to', state, '--file', bundle / 'projection.sql', '--yes', capture=True)
    for path, metadata in public_manifest(prototype, data).get('external_assets', {}).items():
        wrangler('r2', 'object', 'put', 'wpstudio-prototype-media' + path, '--local', '--config', config,
                 '--persist-to', state, '--file', bundle / 'media' / Path(path).name,
                 '--content-type', metadata['content_type'], '--cache-control', 'public, max-age=31536000, immutable', capture=True)


def dev_args(prototype, port):
    _, config, state = paths(prototype)
    return [str(WRANGLER), 'dev', '--local', '--config', str(config), '--persist-to', str(state),
            '--ip', '127.0.0.1', '--port', str(port), '--inspector-port', '0', '--log-level', 'warn', '--show-interactive-dev-session=false']


@lru_cache(maxsize=1)
def tls_context():
    # Jobs run in separate processes: reuse trusted CA configuration within a job.
    return ssl.create_default_context(cafile='/etc/ssl/cert.pem') if Path('/etc/ssl/cert.pem').is_file() else ssl.create_default_context()


def http(url, method='GET', extra_headers=None):
    context = tls_context()
    try:
        response = urllib.request.urlopen(urllib.request.Request(url, method=method,
            headers={'User-Agent': 'WP-Static-Studio-Prototype/0.1', 'Accept': '*/*', **(extra_headers or {})}), timeout=30, context=context)
    except urllib.error.HTTPError as error:
        response = error
    with response:
        return response.status, response.read(), response.headers


def test_api(prototype, base, data):
    fields = ','.join(FIELDS)
    projection = json.loads((current_bundle(prototype)[0] / 'projection.json').read_text())
    public = data['public_origin']
    cases = ['per_page=2&page=1', 'per_page=2&page=2', 'per_page=2&page=3',
             'per_page=3&order=asc&orderby=id', 'per_page=2&order=asc&orderby=title',
             'slug=' + projection['posts'][0]['slug'], 'slug=absente', '_fields=id,slug,acf']
    cases += ['news_topic=' + str(term['id']) for term in projection['terms']]
    latencies = []
    for query in cases:
        start = time.perf_counter()
        status, body, headers = http(base + '/wp-json/wp/v2/news?' + query)
        latencies.append(round((time.perf_counter() - start) * 1000, 2))
        require(status == 200 and headers.get('X-Studio-Release') == data['release_id'], 'Mauvaise release ou API indisponible.')
        baseline_query = query if '_fields=' in query else query + '&' + urlencode({'_fields': fields})
        expected_status, expected_body, expected_headers = http(prototype.url + '/wp-json/wp/v2/news?' + baseline_query)
        expected = normalized(json.loads(expected_body), prototype.url, public)
        change = data.get('title_change')
        if change:
            for post in expected:
                if post.get('id') == change['post_id'] and 'title' in post:
                    post['title']['rendered'] = change['after']
        require(expected_status == 200 and json.loads(body) == expected, 'Parité WordPress non respectée : ' + query)
        require(headers['X-WP-Total'] == expected_headers['X-WP-Total']
                and headers['X-WP-TotalPages'] == expected_headers['X-WP-TotalPages'], 'Totaux de pagination différents.')
        require(not headers.get('Set-Cookie') and headers['Cache-Control'] == 'no-store', 'Cache ou cookie API inattendu.')
        scan_bytes(body)
    invalid = ['page=0', 'page=1.5', 'per_page=101', 'order=DROP', 'orderby=payload', 'status=private',
               'status=draft', 'search=non-pris-en-charge', 'page=1&page=2', 'news_topic=-1', '_fields=password',
               'slug=' + urllib.parse.quote("x' OR 1=1--")]
    for query in invalid:
        status, body, _ = http(base + '/wp-json/wp/v2/news?' + query)
        require(status == 400 and json.loads(body)['code'] == 'rest_invalid_param', 'Paramètre invalide accepté : ' + query)
    status, body, _ = http(base + '/wp-json/wp/v2/news?per_page=2&page=4')
    require(status == 400 and json.loads(body)['code'] == 'rest_post_invalid_page_number', 'Page hors limites acceptée.')
    require(http(base + '/wp-json/wp/v2/users')[0] == 404, 'Endpoint utilisateur exposé.')
    require(http(base + '/wp-json/wp/v2/news', method='POST')[0] == 405, 'Écriture publique acceptée.')
    status, body, headers = http(base + '/wp-json/wp/v2/news?per_page=2', method='HEAD')
    require(status == 200 and body == b'' and headers['X-WP-Total'] == '5', 'HEAD invalide.')
    print(f'OK — {len(cases)} comparaisons avec WordPress, {len(invalid)} paramètres refusés, pagination, HEAD et API en lecture seule.', flush=True)
    return {'parity_cases': len(cases), 'invalid_cases': len(invalid), 'request_ms': latencies}


def test_local(prototype):
    bundle, data = current_bundle(prototype)
    seed_local(prototype)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    base = 'http://127.0.0.1:' + str(port)
    log_path = prototype.state / 'cloud/local-test.log'
    env = {**os.environ, 'WRANGLER_SEND_METRICS': 'false', 'WRANGLER_LOG_PATH': str(ROOT / '.local/wrangler-logs')}
    with log_path.open('w') as log:
        process = subprocess.Popen(dev_args(prototype, port), cwd=ROOT, stdout=log, stderr=log, env=env)
        running = []
        try:
            for attempt in range(60):
                require(process.poll() is None, 'Wrangler interrompu ; consulter ' + str(log_path))
                try:
                    if http(base + '/wp-json/wp/v2/news?per_page=1')[0] == 200:
                        break
                except OSError:
                    pass
                time.sleep(0.5)
            else:
                raise RuntimeError('Le Worker local ne répond pas ; consulter ' + str(log_path))
            report = test_api(prototype, base, data)
            running = prototype.compose('ps', '--services', '--status', 'running', capture=True).stdout.split()
            require(set(running) <= {'wordpress', 'database'}, 'Service inattendu dans la fixture.')
            prototype.compose('stop', 'wordpress', 'database')
            require(not prototype.compose('ps', '--services', '--status', 'running', capture=True).stdout.strip(), 'Backend encore actif.')
            try:
                http(prototype.url)
            except OSError:
                pass
            else:
                raise RuntimeError('Le port WordPress répond encore.')
            status, body, _ = http(base + '/wp-json/wp/v2/news?per_page=2')
            require(status == 200 and len(json.loads(body)) == 2, 'API dépendante de WordPress.')
            manifest = public_manifest(prototype, data)
            for route in manifest['routes'] + manifest['assets']:
                require(http(base + route)[0] == 200, 'Route ou asset indisponible : ' + route)
            require(http(base + '/absente/')[0] == 404 and http(base + '/wp-admin/')[0] == 404, '404 incorrecte.')
            test_media(base, manifest)
            subprocess.run(['node', str(ROOT / 'tests/prototype-browser.mjs'), base, '--static'], check=True, timeout=90)
            report.update({'passed': True, 'backend_stopped': True, 'runtime': 'workerd + D1 local', 'release_id': data['release_id']})
            (prototype.state / 'cloud/test-report.json').write_bytes(json_bytes(report))
            print('OK — Worker, D1 et assets fonctionnent avec WordPress/MariaDB arrêtés.', flush=True)
        finally:
            if running:
                prototype.compose('start', '--wait', '--wait-timeout', '90', *running)
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def test_remote(prototype):
    _, data = current_bundle(prototype)
    base = data['public_origin']
    require(base.startswith('https://') and base.endswith('.workers.dev'), 'Test distant réservé au prototype workers.dev.')
    report = test_api(prototype, base, data)
    manifest = public_manifest(prototype, data)
    running = prototype.compose('ps', '--services', '--status', 'running', capture=True).stdout.split()
    require(set(running) <= {'wordpress', 'database'}, 'Service inattendu dans la fixture.')
    try:
        prototype.compose('stop', 'wordpress', 'database')
        require(not prototype.compose('ps', '--services', '--status', 'running', capture=True).stdout.strip(), 'Backend encore actif.')
        try:
            http(prototype.url)
        except OSError:
            pass
        else:
            raise RuntimeError('Le port WordPress répond encore.')
        status, body, headers = http(base + '/wp-json/wp/v2/news?per_page=2')
        require(status == 200 and headers.get('X-Studio-Release') == data['release_id'] and len(json.loads(body)) == 2,
                'API distante indisponible avec WordPress arrêté.')
        for path in manifest['routes'] + manifest['assets'] + ['/robots.txt', '/sitemap.xml']:
            status, body, headers = http(base + path)
            name = path.lstrip('/') + 'index.html' if path.endswith('/') else path.lstrip('/')
            expected_file = manifest.get('external_assets', {}).get(path, manifest['files'].get(name))
            require(status == 200 and expected_file and digest(body) == expected_file['sha256'], 'Réponse distante différente de la release : ' + path)
            require(not headers.get('Set-Cookie'), 'Cookie inattendu sur le fichier public : ' + path)
            scan_bytes(body)
        for path in ['/absente/', '/wp-admin/', '/.env', '/manifest.json']:
            require(http(base + path)[0] == 404, 'Route privée ou absente exposée : ' + path)
        test_media(base, manifest)
        subprocess.run(['node', str(ROOT / 'tests/prototype-browser.mjs'), base, '--static', '--remote'], check=True, timeout=90)
        report.update({'passed': True, 'backend_stopped': True, 'url': base, 'release_id': data['release_id'],
                       'routes': len(manifest['routes']), 'public_files': len(manifest['files']),
                       'note': 'Latences ponctuelles depuis ce poste, pas un benchmark froid/chaud.'})
        (prototype.state / 'cloud/remote-test-report.json').write_bytes(json_bytes(report))
        print('OK — Déploiement distant vérifié avec WordPress/MariaDB arrêtés : API, hashes des pages/assets, cookies et Chrome.', flush=True)
    finally:
        if running:
            prototype.compose('start', '--wait', '--wait-timeout', '90', *running)


def remote_config(prototype):
    _, data = current_bundle(prototype)
    directory, local_config, _ = paths(prototype)
    resources = json.loads((directory / 'remote-resources.json').read_text())
    require(bool(re.fullmatch(r'[0-9a-f]{32}', resources['account_id'])), 'Compte invalide.')
    require(bool(re.fullmatch(r'wpstudio-[a-z0-9-]+', resources['worker_name'])), 'Worker hors espace prototype Studio.')
    require(bool(re.fullmatch(r'[0-9a-f-]{36}', resources['database_id'])), 'Identifiant D1 invalide.')
    require(data['public_origin'] == resources['url'], 'Le bundle cible une autre origine ; relancer prepare avec l’URL distante.')
    config = json.loads(local_config.read_text())
    require(config['vars']['RELEASE_ID'] == data['release_id'], 'Configuration locale périmée.')
    config.update({'name': resources['worker_name'], 'account_id': resources['account_id'], 'workers_dev': True})
    config['d1_databases'] = [{'binding': 'PUBLIC_DB', 'database_name': resources['database_name'], 'database_id': resources['database_id']}]
    if data.get('media_storage') == 'r2':
        require(bool(resources.get('bucket_name')), 'Activer R2 et créer le bucket dédié avant la configuration distante.')
        config['r2_buckets'] = [{'binding': 'PUBLIC_MEDIA', 'bucket_name': resources['bucket_name']}]
    (directory / 'wrangler.remote.json').write_bytes(json_bytes(config))
    print('Configuration distante synchronisée avec la release ' + data['release_id'] + '. Aucun déploiement effectué.')


def test_media(base, manifest):
    for path, metadata in manifest.get('external_assets', {}).items():
        status, body, headers = http(base + path)
        require(status == 200 and digest(body) == metadata['sha256'], 'Média R2 invalide.')
        require(headers['Cache-Control'] == 'public, max-age=31536000, immutable' and not headers.get('Set-Cookie'), 'Cache média invalide.')
        require(headers['Content-Type'] == metadata['content_type'] and headers.get('ETag'), 'En-têtes média invalides.')
        status, body, head = http(base + path, method='HEAD')
        require(status == 200 and body == b'' and head['ETag'] == headers['ETag'], 'HEAD média invalide.')
        status, body, _ = http(base + path, extra_headers={'If-None-Match': headers['ETag']})
        require(status == 304 and body == b'', 'Validation conditionnelle média invalide.')
        require(http(base + path + '?token=test')[0] == 404, 'Paramètre média inattendu accepté.')
        status, _, _ = http(base + '/media/' + '0' * 64 + '.png')
        require(status == 404, 'Média absent non refusé.')
    if manifest.get('external_assets'):
        require(http(base + '/media/private.sql')[0] == 404 and http(base + '/media/abc.png')[0] == 404, 'Chemin média non autorisé.')
        print('OK — R2 : hashes, types, cache immutable, HEAD et refus des chemins hors contrat.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['prepare', 'dev', 'test', 'verify-remote', 'remote-config'])
    parser.add_argument('--instance', default='demo')
    parser.add_argument('--public-origin', default='https://studio-demo.example')
    parser.add_argument('--port', type=int, default=8789)
    parser.add_argument('--media-storage', choices=['assets', 'r2'], default='assets')
    parser.add_argument('--variant', choices=['base', 'second'], default='base')
    args = parser.parse_args()
    require(bool(re.fullmatch(r'[a-z][a-z0-9-]{0,24}', args.instance)), 'Instance invalide.')
    prototype = Prototype(args.instance)
    if args.command == 'prepare':
        prepare(prototype, public_origin(args.public_origin), args.media_storage, args.variant)
        seed_local(prototype)
    elif args.command == 'test':
        test_local(prototype)
    elif args.command == 'verify-remote':
        test_remote(prototype)
    elif args.command == 'remote-config':
        remote_config(prototype)
    else:
        seed_local(prototype)
        print('Worker local : http://127.0.0.1:' + str(args.port), flush=True)
        subprocess.run(dev_args(prototype, args.port), cwd=ROOT, check=True,
                       env={**os.environ, 'WRANGLER_SEND_METRICS': 'false', 'WRANGLER_LOG_PATH': str(ROOT / '.local/wrangler-logs')})


if __name__ == '__main__':
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
        print('Échec : ' + str(error), file=sys.stderr)
        sys.exit(1)
