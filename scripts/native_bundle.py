#!/usr/bin/env python3
"""Build the pinned, relocatable macOS WordPress engine. Never installs Homebrew."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import subprocess
import tarfile
import tempfile

from prototype import ROOT
from static_build import require, json_bytes, digest

LOCK_PATH = ROOT / 'runtime/native-lock.json'
BUNDLE = ROOT / '.local/native-engine'
CACHE = ROOT / '.local/native-downloads'


def fetch(source, offline=False):
    CACHE.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = CACHE / source['archive']
    if not path.exists():
        require(not offline, 'Archive du moteur absente du cache : ' + path.name)
        command = ['/usr/bin/curl', '--fail', '--location', '--silent', '--show-error', '--retry', '2']
        if source['url'].startswith('https://ghcr.io/v2/'):
            scope = source['url'].split('/v2/')[1].split('/blobs/')[0]
            response = subprocess.run(command + ['https://ghcr.io/token?service=ghcr.io&scope=repository:' + scope + ':pull'], capture_output=True, check=True, timeout=60)
            command += ['-H', 'Authorization: Bearer ' + json.loads(response.stdout)['token']]
        with tempfile.NamedTemporaryFile(dir=CACHE, delete=False) as stream: temporary = Path(stream.name)
        try:
            subprocess.run(command + [source['url'], '--output', str(temporary)], capture_output=True, check=True, timeout=300)
            require(digest(temporary.read_bytes()) == source['sha256'], 'Archive du moteur non authentifiée : ' + path.name)
            os.replace(temporary, path)
        finally: temporary.unlink(missing_ok=True)
    require(path.is_file() and not path.is_symlink() and digest(path.read_bytes()) == source['sha256'], 'Archive du moteur modifiée : ' + path.name)
    return path


def extract(archive, target):
    """Only regular files/directories. No executable archive hooks or links."""
    with tarfile.open(archive) as source:
        members = source.getmembers()
        require(sum(m.size for m in members) < 1200 * 1024 * 1024 and len(members) < 40000, 'Archive native trop volumineuse.')
        for item in members:
            path = PurePosixPath(item.name)
            require(not path.is_absolute() and '..' not in path.parts and '\\' not in item.name, 'Chemin interdit dans le moteur.')
            destination = target / item.name
            if item.isdir(): destination.mkdir(parents=True, exist_ok=True)
            elif item.isfile():
                destination.parent.mkdir(parents=True, exist_ok=True)
                with source.extractfile(item) as stream, destination.open('xb') as output: shutil.copyfileobj(stream, output)
                destination.chmod(0o755 if item.mode & 0o111 else 0o644)
            elif item.issym() or item.islnk():
                # Symlink aliases are unnecessary: all selected binaries are real files.
                continue
            else: raise RuntimeError('Type de fichier interdit dans le moteur.')


def dependencies(path):
    output = subprocess.run(['/usr/bin/otool', '-L', str(path)], capture_output=True, text=True, check=True).stdout
    return [line.strip().split(' (compatibility')[0] for line in output.splitlines()[1:] if line.strip()]


def copy_binary(source, target, extracted):
    if target.exists(): return
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target); target.chmod(0o755)
    for dependency in dependencies(source):
        if dependency.startswith(('/usr/lib/', '/System/Library/')): continue
        match = re.fullmatch(r'(?:@@HOMEBREW_PREFIX@@|/opt/homebrew)/opt/([^/]+)/lib/([^/]+)', dependency)
        if match is None: match = re.fullmatch(r'(?:@@HOMEBREW_CELLAR@@|/opt/homebrew/Cellar)/([^/]+)/[^/]+/lib/([^/]+)', dependency)
        require(match is not None, 'Dépendance native non portable : ' + dependency)
        formula, name = match.groups()
        require(formula in extracted, 'Dépendance native non verrouillée : ' + formula)
        original = extracted[formula] / 'lib' / name
        # Some archives expose versioned files through aliases omitted by extract().
        if not original.exists():
            candidates = list(original.parent.glob(name.replace('.dylib', '*.dylib')))
            require(len(candidates) == 1, 'Bibliothèque native absente : ' + name); original = candidates[0]
        relocated = target.parents[1] / 'lib' / name if target.parent.name == 'bin' else target.parent / name
        if relocated != target: copy_binary(original, relocated, extracted)
        relative = '@loader_path/' + os.path.relpath(relocated, target.parent)
        subprocess.run(['/usr/bin/install_name_tool', '-change', dependency, relative, str(target)], capture_output=True, check=True)
    if target.suffix == '.dylib':
        subprocess.run(['/usr/bin/install_name_tool', '-id', '@loader_path/' + target.name, str(target)], capture_output=True, check=True)
    subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', str(target)], capture_output=True, check=True)
    require(all(not ('homebrew' in name.lower() or '@@' in name) for name in dependencies(target)), 'Référence Homebrew restante.')


def build(offline=False, replace_stopped=False):
    require(platform.system() == 'Darwin' and platform.machine() == 'arm64', 'Le moteur natif initial cible macOS Apple Silicon.')
    lock = json.loads(LOCK_PATH.read_text())
    require(tuple(map(int, platform.mac_ver()[0].split('.')[:1])) >= (15,), 'Le moteur natif initial nécessite macOS 15 ou ultérieur.')
    archives = {name: fetch(source, offline) for name, source in lock['sources'].items()}
    BUNDLE.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='native-build-', dir=BUNDLE.parent) as temp:
        stage = Path(temp); destination = stage / 'engine'; destination.mkdir()
        unpacked = {}
        for name, source in lock['sources'].items():
            if name == 'wp-cli': continue
            unpack = stage / name; unpack.mkdir(); extract(archives[name], unpack)
            unpacked[name] = unpack / source.get('prefix', '')
        maria = unpacked['mariadb@11.4']
        for name in ['mariadbd', 'mariadb', 'mariadb-dump', 'my_print_defaults', 'resolveip']:
            copy_binary(maria / 'bin' / name, destination / 'bin' / name, unpacked)
        shutil.copyfile(maria / 'scripts/mariadb-install-db', destination / 'bin/mariadb-install-db')
        (destination / 'bin/mariadb-install-db').chmod(0o755)
        shutil.copytree(maria / 'share/mysql', destination / 'share/mysql')
        (destination / 'lib/plugin').mkdir(parents=True, exist_ok=True)
        copy_binary(unpacked['php'] / 'php', destination / 'bin/php', unpacked)
        shutil.copyfile(archives['wp-cli'], destination / 'wp-cli.phar')
        shutil.copytree(unpacked['wordpress'] / 'wordpress', destination / 'wordpress', ignore=shutil.ignore_patterns('wp-content'))
        shutil.copytree(ROOT / 'prototype/starter', destination / 'helpers', ignore=shutil.ignore_patterns('*.md', '*.yaml', '*.json'))
        # Helpers remain identical under Docker. Native copies use per-process private paths.
        for name in ['install.php', 'create-admin.php']:
            path = destination / 'helpers' / name
            code = path.read_text().replace("'/run/secrets/admin_password'", "getenv('STUDIO_NATIVE_STATE') . '/admin-password'")
            code = code.replace("'/var/www/html/wp-load.php'", "getenv('STUDIO_NATIVE_STATE') . '/wordpress/wp-load.php'")
            path.write_text(code)
        shutil.copyfile(ROOT / 'runtime/router.php', destination / 'router.php')
        notices = destination / 'licenses'; notices.mkdir()
        for formula in ['mariadb@11.4', 'pcre2', 'openssl@4']:
            folder = notices / formula; folder.mkdir()
            for path in unpacked[formula].rglob('*'):
                if path.is_file() and (path.name.upper().startswith(('LICENSE', 'COPYING', 'THIRDPARTY', 'AUTHORS'))):
                    out = folder / path.relative_to(unpacked[formula]); out.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(path, out)
        (notices / 'sources.json').write_bytes(json_bytes(lock))
        modules = subprocess.run([str(destination / 'bin/php'), '-n', '-m'], capture_output=True, text=True, check=True).stdout.lower().split()
        require({'mysqli', 'mbstring', 'curl', 'gd', 'zip', 'dom', 'exif', 'fileinfo', 'openssl'} <= set(modules), 'Extensions PHP WordPress absentes du binaire.')
        # No absolute system configuration or inherited PHP INI files are used at runtime.
        result = subprocess.run([str(destination / 'bin/mariadbd'), '--no-defaults', '--version'], capture_output=True, text=True, check=True)
        require('11.4.' in result.stdout, 'Version MariaDB inattendue.')
        index = {p.relative_to(destination).as_posix(): digest(p.read_bytes()) for p in sorted(destination.rglob('*')) if p.is_file()}
        (destination / 'bundle.json').write_bytes(json_bytes({'format':1, 'platform':lock['platform'], 'minimum_macos':lock['minimum_macos'],
            'lock_sha256':digest(LOCK_PATH.read_bytes()), 'versions':{n:s['version'] for n,s in lock['sources'].items()}, 'files':index}))
        # Never replace binaries used by running native projects.
        if BUNDLE.exists():
            previous = json.loads((BUNDLE / 'bundle.json').read_text())
            if previous['files'] == index: return BUNDLE
            require(replace_stopped, 'Un moteur différent existe déjà : utiliser --replace-stopped après arrêt des copies natives.')
            from starter import StarterRuntime
            for marker in (ROOT / '.local').glob('*/native-runtime.json'):
                require(not StarterRuntime(marker.parent.name).native_engine().running(), 'Arrêter les copies natives avant de remplacer le moteur.')
            backup = BUNDLE.with_name('native-engine.previous')
            require(not backup.exists(), 'Un ancien moteur est déjà conservé ; diagnostic requis.')
            os.rename(BUNDLE, backup)
            try: os.rename(destination, BUNDLE)
            except BaseException:
                os.rename(backup, BUNDLE); raise
            shutil.rmtree(backup)
            return BUNDLE
        os.rename(destination, BUNDLE)
    return BUNDLE


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--offline', action='store_true'); parser.add_argument('--replace-stopped', action='store_true'); args = parser.parse_args()
    print('Moteur natif prêt : ' + str(build(args.offline, args.replace_stopped)))
