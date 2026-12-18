#!/usr/bin/env python3
"""Pinned starter, isolated local runtime. Never runs make init on the source repo."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
import zipfile

from prototype import Prototype, ROOT, private_write
from static_build import digest, json_bytes, require

LOCK = json.loads((ROOT / 'prototype/starter/source.json').read_text())
THEME = LOCK['theme']
COMPOSE = ROOT / 'prototype/starter/compose.yaml'


def snapshot(repository):
    repository = Path(repository).resolve()
    source = ROOT / '.local/starter-sources' / LOCK['commit']
    marker = source / '.studio-source.json'
    if marker.exists():
        index = json.loads(marker.read_text())
        require(all((source / name).is_file() and not (source / name).is_symlink()
                    and digest((source / name).read_bytes()) == sha for name, sha in index.items()), 'Le snapshot du starter a été modifié.')
        return source
    require(not source.exists(), 'Snapshot partiel existant : utiliser un autre emplacement après diagnostic.')
    source.parent.mkdir(parents=True, exist_ok=True)
    archive = source.parent / (LOCK['commit'] + '.zip')
    paths = ['AGENTS.md', 'SITE.md', 'README.md', 'package.json', 'pnpm-lock.yaml', '.browserslistrc',
             'assets', 'rspack', 'web/wp-content/themes/' + THEME]
    paths += ['web/wp-content/plugins/' + name for name in LOCK['plugins']]
    subprocess.run(['git', 'archive', '--format=zip', '--output=' + str(archive), LOCK['commit'], *paths],
                   cwd=repository, check=True, timeout=120)
    with zipfile.ZipFile(archive) as zipped:
        require(sum(x.file_size for x in zipped.infolist()) < 700 * 1024 * 1024, 'Snapshot trop volumineux.')
        for item in zipped.infolist():
            path = Path(item.filename)
            require(not path.is_absolute() and '..' not in path.parts and '\\' not in item.filename
                    and (item.external_attr >> 16) & 0o170000 != 0o120000, 'Chemin ou lien interdit dans le starter.')
        zipped.extractall(source)
    marker.write_bytes(json_bytes({p.relative_to(source).as_posix(): digest(p.read_bytes())
                                  for p in source.rglob('*') if p.is_file()}))
    archive.unlink()
    env = {**os.environ, 'WP_THEME_NAME': THEME}
    subprocess.run(['node', 'rspack/check-build-assets.js'], cwd=source, env=env, check=True, timeout=60)
    return source


class StarterRuntime(Prototype):
    def __init__(self, instance, engine=None):
        require(bool(re.fullmatch(r'starter-[a-z0-9-]{1,24}', instance)), 'Le nom doit commencer par starter-.')
        super().__init__(instance, COMPOSE)
        self.content = self.state / 'wordpress/wp-content'
        marker = self.state / 'native-runtime.json'
        if marker.exists():
            require(not marker.is_symlink() and json.loads(marker.read_text()) == {'format': 1, 'engine': 'native'}, 'Moteur local incompatible.')
            require(engine in (None, 'native'), 'Le moteur de cette copie locale est déjà défini.')
            engine = 'native'
        self.engine = engine or 'docker'
        require(self.engine in {'docker', 'native'}, 'Moteur WordPress inconnu.')

    def native_engine(self):
        from native_runtime import NativeEngine
        return NativeEngine(self)

    def compose(self, *args, **kwargs):
        if self.engine == 'native': return self.native_engine().compose(*args, **kwargs)
        return super().compose(*args, **kwargs)

    def wp(self, *args, **kwargs):
        if self.engine == 'native': return self.native_engine().wp(*args, **kwargs)
        return super().wp(*args, **kwargs)

    def initialize(self):
        if self.engine == 'native': return self.native_engine().initialize()
        self.state.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.state.chmod(0o700)
        if self.envfile.exists():
            return
        reserved = set()
        for existing in (ROOT / '.local').glob('*/compose.env'):
            reserved.update(int(value) for value in re.findall(r'^STUDIO_PORT=(\d+)$', existing.read_text(), re.M))
        for attempt in range(30):
            with socket.socket() as sock:
                try:
                    sock.bind(('127.0.0.1', 8890 if attempt == 0 and 8890 not in reserved else 0))
                except OSError:
                    sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            if port not in reserved:
                break
        else:
            raise RuntimeError('Aucun port local disponible.')
        for name in ['database-password', 'root-password', 'admin-password']:
            if not (self.state / name).exists():
                private_write(self.state / name, secrets.token_urlsafe(32))
        self.content.mkdir(parents=True, exist_ok=True)
        # Parent state is 0700 on the host; PHP needs to create uploads/cache inside its bind.
        self.content.chmod(0o777)
        uploads = self.content / 'uploads'
        uploads.mkdir(exist_ok=True)
        uploads.chmod(0o777)
        private_write(self.envfile, '\n'.join([
            f'STUDIO_PORT={port}', 'STUDIO_STATE_DIR=' + json.dumps(str(self.state)),
            'STUDIO_CONTENT_DIR=' + json.dumps(str(self.content)), '',
        ]))

    def prepare_source(self, repository):
        source = snapshot(repository)
        if (self.content / 'themes' / THEME).exists():
            return
        require(not self.envfile.exists(), 'Instance déjà configurée sans thème : import refusé.')
        self.content.mkdir(parents=True, exist_ok=True)
        for relative in ['themes/' + THEME, *['plugins/' + name for name in LOCK['plugins']]]:
            destination = self.content / relative
            destination.parent.mkdir(exist_ok=True)
            shutil.copytree(source / 'web/wp-content' / relative, destination)
        mu = self.content / 'mu-plugins'
        mu.mkdir(exist_ok=True)
        shutil.copyfile(ROOT / 'prototype/starter/studio-local.php', mu / 'studio-local.php')
        (self.state / 'source.json').write_bytes(json_bytes(LOCK))

    def start_services(self):
        if self.engine == 'native': return self.native_engine().start()
        self.compose('up', '-d', '--wait', '--wait-timeout', '150', 'database', 'wordpress')
        for _ in range(40):
            try:
                with urllib.request.urlopen(self.url + '/wp-login.php', timeout=3) as response:
                    if response.status == 200:
                        return
            except OSError:
                pass
            time.sleep(1)
        raise RuntimeError('Le WordPress du starter ne répond pas.')

    def bootstrap(self, repository):
        self.prepare_source(repository)
        self.initialize()
        self.start_services()
        if self.wp('core', 'is-installed', check=False).returncode:
            self.wp('eval-file', '/opt/studio-starter/install.php', '--skip-wordpress')
            ids = self.wp('post', 'list', '--post_type=post,page', '--post_status=any', '--format=ids').stdout.split()
            if ids:
                self.wp('post', 'delete', *ids, '--force')
        for plugin in LOCK['plugins']:
            self.wp('plugin', 'activate', plugin)
        self.wp('theme', 'activate', THEME)
        print(self.wp('eval-file', '/opt/studio-starter/seed.php').stdout.strip(), flush=True)
        self.wp('rewrite', 'flush', '--hard')
        print('Site : ' + self.url + '\nAdministration : ' + self.url + '/wp-admin/')
        print('Compte : studio ; mot de passe : ' + str(self.state / 'admin-password'))

    def report(self):
        import site_profile
        if site_profile.load(self): return json.loads(self.wp('eval-file', str(ROOT / 'runtime/site-report.php')).stdout)
        return json.loads(self.wp('eval-file', '/opt/studio-starter/report.php').stdout)

    def cli_io(self, args, source=None, destination=None, sanitize=False):
        if self.engine == 'native': return self.native_engine().cli_io(args, source, destination, sanitize)
        require(not sanitize or self.state.name.startswith('starter-sanitize-'), 'Nettoyage interdit sur une instance éditoriale.')
        command = ['docker', 'compose', '--project-name', self.project, '--env-file', str(self.envfile),
                   '-f', str(self.compose_file), 'run', '--rm', '--no-deps', '-T']
        if sanitize:
            command += ['--env', 'STUDIO_SANITIZE=1']
        command += ['cli', 'wp', *args]
        result = subprocess.run(command, cwd=ROOT, stdin=source, stdout=destination or subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=300)
        require(result.returncode == 0, 'Opération WP-CLI échouée : ' + result.stderr.decode(errors='replace')[-2500:])
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['up', 'status', 'stop', 'report', 'generate'])
    parser.add_argument('--instance', default='starter-demo')
    parser.add_argument('--source', default=str(ROOT.parent / THEME))
    args = parser.parse_args()
    runtime = StarterRuntime(args.instance)
    if args.command == 'up':
        runtime.bootstrap(args.source)
    elif args.command == 'report':
        print(json.dumps(runtime.report(), ensure_ascii=False, indent=2))
    elif args.command == 'generate':
        print(runtime.wp('eval-file', '/opt/studio-starter/generate.php').stdout)
    else:
        runtime.compose('ps' if args.command == 'status' else 'stop')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
        print('Échec : ' + str(error), file=sys.stderr)
        sys.exit(1)
