#!/usr/bin/env python3
"""Local prototype runner. Python standard library + Docker Compose only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
LOCK = json.loads((ROOT / 'prototype/dependencies.json').read_text())['acf']


def private_write(path, content):
    # Never truncate an existing password or follow a pre-existing link.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        stream.write(content)


def prepare_acf():
    cache = ROOT / '.local/downloads'
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / 'acf.zip'
    if not archive.exists():
        print('Téléchargement ACF gratuit…', flush=True)
        with urllib.request.urlopen(LOCK['url'], timeout=90) as response:
            data = response.read(30 * 1024 * 1024 + 1)
        if len(data) > 30 * 1024 * 1024:
            raise RuntimeError('Archive ACF trop volumineuse.')
        if hashlib.sha256(data).hexdigest() != LOCK['sha256']:
            raise RuntimeError('Le téléchargement ACF ne correspond plus au verrou. Aucun code installé.')
        archive.write_bytes(data)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != LOCK['sha256']:
        raise RuntimeError('Hash ACF invalide : téléchargement non exécuté.')
    destination = cache / LOCK['sha256']
    if not destination.exists():
        with zipfile.ZipFile(archive) as source:
            entries = source.infolist()
            if sum(item.file_size for item in entries) > 100 * 1024 * 1024:
                raise RuntimeError('Archive ACF décompressée trop volumineuse.')
            for item in entries:
                path = Path(item.filename)
                if path.is_absolute() or '..' in path.parts or path.parts[0] != 'advanced-custom-fields':
                    raise RuntimeError('Chemin inattendu dans ACF.')
                if (item.external_attr >> 16) & 0o170000 == 0o120000:
                    raise RuntimeError('Lien symbolique refusé dans ACF.')
            source.extractall(destination)
    return destination / 'advanced-custom-fields'


class Prototype:
    def __init__(self, instance, compose_file=None):
        self.state = ROOT / '.local' / instance
        self.project = 'wpstudio-' + hashlib.sha256(str(ROOT).encode()).hexdigest()[:8] + '-' + instance
        self.envfile = self.state / 'compose.env'
        self.compose_file = compose_file or ROOT / 'prototype/compose.yaml'

    def initialize(self):
        self.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.state.chmod(0o700)
        if self.envfile.exists():
            return
        acf = prepare_acf()
        with socket.socket() as sock:
            try:
                sock.bind(('127.0.0.1', 8787))
            except OSError:
                sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        for name in ['database-password', 'root-password', 'admin-password']:
            if not (self.state / name).exists():
                private_write(self.state / name, secrets.token_urlsafe(32))
        # Compose dotenv supports quoted paths, including spaces in the workspace.
        private_write(self.envfile, '\n'.join([
            f'STUDIO_PORT={port}',
            'STUDIO_STATE_DIR=' + json.dumps(str(self.state)),
            'STUDIO_ACF_DIR=' + json.dumps(str(acf)), '',
        ]))

    def compose(self, *args, capture=False, input=None, check=True):
        if not self.envfile.exists():
            raise RuntimeError('Lancer la commande up en premier.')
        # Avoid inherited COMPOSE_FILE/PROJECT_NAME or STUDIO_* changing isolation.
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(('STUDIO_', 'COMPOSE_'))}
        return subprocess.run(['docker', 'compose', '--project-name', self.project,
                               '--env-file', str(self.envfile), '-f', str(self.compose_file),
                               *args], cwd=ROOT, env=env, input=input, text=True,
                              stdout=subprocess.PIPE if capture else None,
                              stderr=subprocess.PIPE if capture else None,
                              check=check, timeout=300)

    def wp(self, *args, input=None, check=True):
        result = self.compose('run', '--rm', '--no-deps', '-T', 'cli', 'wp', *args,
                              capture=True, input=input, check=False)
        if check and result.returncode:
            # Password is supplied exclusively on stdin, never in the command line.
            message = (result.stderr + result.stdout).strip()
            for name in ['admin-password', 'database-password', 'root-password']:
                path = self.state / name
                if path.is_file():
                    value = path.read_text().strip()
                    if value:
                        message = message.replace(value, '[secret local masqué]')
            raise RuntimeError(message)
        return result

    @property
    def url(self):
        port = re.search(r'^STUDIO_PORT=(\d+)$', self.envfile.read_text(), re.M).group(1)
        return 'http://127.0.0.1:' + port

    def up(self):
        self.initialize()
        self.compose('up', '-d', '--wait', '--wait-timeout', '150', 'database', 'wordpress')
        for attempt in range(40):
            try:
                with urllib.request.urlopen(self.url + '/wp-login.php', timeout=3) as response:
                    if response.status == 200:
                        break
            except (OSError, urllib.error.URLError):
                pass
            time.sleep(1)
        else:
            raise RuntimeError('WordPress ne répond pas ; consulter docker compose logs.')
        installed = self.wp('core', 'is-installed', check=False)
        if installed.returncode:
            print('Installation du WordPress de démonstration…', flush=True)
            self.wp('core', 'install', '--url=' + self.url, '--title=Studio Démonstration',
                    '--admin_user=studio', '--admin_email=studio@example.invalid', '--skip-email',
                    '--prompt=admin_password', input=(self.state / 'admin-password').read_text() + '\n')
            # Only the just-created WordPress defaults in this new dedicated volume.
            ids = self.wp('post', 'list', '--post_type=post,page', '--post_status=any', '--format=ids').stdout.split()
            if ids:
                self.wp('post', 'delete', *ids, '--force')
        self.wp('plugin', 'activate', 'advanced-custom-fields')
        self.wp('theme', 'activate', 'studio-fixture')
        print(self.wp('eval-file', '/opt/fixture/seed.php').stdout.strip())
        self.wp('rewrite', 'flush', '--hard')
        print('Site : ' + self.url + '\nAdministration : ' + self.url + '/wp-admin/')
        print('Utilisateur : studio\nMot de passe local : ' + str(self.state / 'admin-password'))

    def test(self):
        print(self.wp('eval-file', '/opt/fixture/verify.php').stdout.strip())
        digest = ('global $wpdb; echo hash("sha256", wp_json_encode(['
                  '$wpdb->get_results("SELECT * FROM $wpdb->posts ORDER BY ID"),'
                  '$wpdb->get_results("SELECT * FROM $wpdb->postmeta ORDER BY meta_id")]));')
        before = self.wp('eval', digest).stdout
        self.wp('eval-file', '/opt/fixture/seed.php')
        if before != self.wp('eval', digest).stdout:
            raise RuntimeError('Une deuxième initialisation a modifié les contenus.')

        checks = []

        def request(path, status=200, json_response=False):
            try:
                response = urllib.request.urlopen(self.url + path, timeout=15)
            except urllib.error.HTTPError as error:
                response = error
            with response:
                data = response.read()
                if response.code != status:
                    raise RuntimeError(f'{path} : HTTP {response.code}, attendu {status}')
                if b'STUDIO_DRAFT_SENTINEL' in data or b'STUDIO_PRIVATE_SENTINEL' in data:
                    raise RuntimeError('Contenu privé dans une réponse publique : ' + path)
                return (json.loads(data) if json_response else data), response.headers

        pages = []
        for number in [1, 2, 3]:
            news, headers = request(f'/wp-json/wp/v2/news?per_page=2&page={number}', json_response=True)
            assert headers['X-WP-Total'] == '5' and headers['X-WP-TotalPages'] == '3'
            assert len(news) == (1 if number == 3 else 2)
            assert all(item['status'] == 'publish' and item['acf']['subtitle'] for item in news)
            pages.extend(news)
        assert len({item['id'] for item in pages}) == 5
        checks.append('REST : pagination 2/2/1, totaux, ACF et cinq IDs distincts')
        request('/wp-json/wp/v2/news?per_page=2&page=4', status=400)
        for item in pages:
            html, _ = request('/actualites/' + item['slug'] + '/')
            assert item['title']['rendered'].encode() in html
        checks.append('Rendu PHP des cinq actualités')
        for path, count in [('/actualites/', 2), ('/actualites/page/2/', 2), ('/actualites/page/3/', 1)]:
            html, _ = request(path)
            assert html.count(b'data-news-id=') == count
            if count == 2:
                assert b'class="next page-numbers"' in html
        checks.append('Pages HTML paginées et contrat de chargement HTML')
        terms, _ = request('/wp-json/wp/v2/news_topic', json_response=True)
        assert len(terms) == 2
        for term in terms:
            filtered, _ = request('/wp-json/wp/v2/news?news_topic=' + str(term['id']), json_response=True)
            assert len(filtered) == term['count']
            assert all(term['id'] in item['news_topic'] for item in filtered)
            request('/thematique/' + term['slug'] + '/')
        media, _ = request('/wp-json/wp/v2/media', json_response=True)
        assert len(media) == 1
        image_path = media[0]['source_url'].removeprefix(self.url)
        png, _ = request(image_path)
        assert png.startswith(b'\x89PNG\r\n\x1a\n')
        request('/')
        request('/a-propos/')
        request('/cette-page-nexiste-pas/', status=404)
        for status in ['draft', 'private']:
            error, _ = request('/wp-json/wp/v2/news?status=' + status, status=400, json_response=True)
            assert error['code'] == 'rest_invalid_param' and 'status' in error['data']['params']
        checks.append('Taxonomies, média PNG, pages, 404 et accès refusé aux statuts privés')
        checks.append('Réinitialisation sans modification des contenus et métadonnées')
        report = {'url': self.url, 'project': self.project, 'checks': checks,
                  'versions': {
                      'wordpress': self.wp('core', 'version').stdout.strip(),
                      'acf': self.wp('plugin', 'get', 'advanced-custom-fields', '--field=version').stdout.strip(),
                  }}
        (self.state / 'test-report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        for check in checks:
            print('OK — ' + check)
        print('Rapport : ' + str(self.state / 'test-report.json'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['up', 'test', 'stop', 'status'])
    parser.add_argument('--instance', default='demo', help='Nom isolé, défaut : demo')
    args = parser.parse_args()
    if not re.fullmatch(r'[a-z][a-z0-9-]{0,24}', args.instance):
        parser.error('Nom d’instance invalide.')
    prototype = Prototype(args.instance)
    if args.command == 'up':
        prototype.up()
    elif args.command == 'test':
        prototype.test()
    elif args.command == 'stop':
        prototype.compose('stop')  # Never remove volumes or unrelated containers.
    else:
        prototype.compose('ps')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, subprocess.SubprocessError, OSError, AssertionError) as error:
        print('Échec : ' + (str(error) or 'une vérification du contrat a échoué'), file=sys.stderr)
        sys.exit(1)
