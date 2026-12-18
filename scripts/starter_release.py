#!/usr/bin/env python3
"""Verified starter publication, retained versions and compensating Cloudflare rollback."""
import argparse
import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zlib

from starter import StarterRuntime
from prototype import ROOT
from static_build import require, digest, json_bytes
from starter_cloud import audit, build, verify, entry_source, PUBLIC, require_technical_ready, MEDIA_CACHE
from cloudflare import http, wrangler
import r2_sync
import site_config
from publication_timing import stage

VERSION = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}')
RELEASE = re.compile(r'starter-[0-9a-f]{20}')


class PublicationReverted(RuntimeError): pass


def directory(runtime):
    return runtime.state / 'starter-cloud'


def write_state(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(json_bytes(value)); stream.flush(); os.fsync(stream.fileno())
    try: os.replace(temporary, path)
    finally: temporary.unlink(missing_ok=True)


@contextmanager
def lock(runtime):
    folder = directory(runtime); folder.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(folder / 'operation.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        try: fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: raise RuntimeError('Une publication ou un rollback est déjà en cours.')
        yield
    finally: os.close(descriptor)


def checked_bundle(runtime, bundle):
    bundle = Path(bundle).resolve()
    require(bundle.parent == (directory(runtime) / 'releases').resolve() and RELEASE.fullmatch(bundle.name), 'Release étrangère à cette instance.')
    data = audit(bundle)
    site = site_config.load(runtime)
    require(site_config.for_release(data).destination() == site.destination()
            and site_config.for_release(data).id == site.id and site_config.for_release(data).instance == site.instance
            and data['release_id'] == bundle.name
            and data['public_origin'] == site.public_origin, 'Identité ou destination de release différente du site.')
    return bundle, data


def checked_receipt(runtime, value):
    require(VERSION.fullmatch(value.get('worker_version_id', '')) and RELEASE.fullmatch(value.get('release_id', '')), 'Identifiant de version ou release invalide.')
    bundle, data = checked_bundle(runtime, directory(runtime) / 'releases' / value['release_id'])
    require(value.get('url') == data['public_origin'] and value.get('config_hash') == digest((bundle / 'wrangler.json').read_bytes()), 'Reçu différent de la configuration auditée.')
    return {key: value[key] for key in ['worker_version_id', 'release_id', 'config_hash', 'url']}


def save_receipt(runtime, value):
    receipt = checked_receipt(runtime, value)
    folder = directory(runtime) / 'deployments'; folder.mkdir(exist_ok=True)
    path = folder / (receipt['worker_version_id'] + '.json')
    if path.exists(): require(json.loads(path.read_text()) == receipt, 'Reçu historique différent : écrasement refusé.')
    else:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, 'wb') as stream: stream.write(json_bytes(receipt))
    return receipt


def active(runtime):
    value = json.loads((directory(runtime) / 'deployment.json').read_text())
    require(value.get('status') == 'deployed_verified', 'État distant non confirmé : utiliser rollback avec une version conservée.')
    return save_receipt(runtime, value)


def activate(runtime, receipt, verification):
    write_state(directory(runtime) / 'deployment.json', {**receipt, 'status': 'deployed_verified', 'verification': verification})


def _rollback(runtime, receipt):
    receipt = checked_receipt(runtime, receipt)
    bundle = directory(runtime) / 'releases' / receipt['release_id']
    site = site_config.load(runtime)
    require(not site.managed, 'Service de publication agence non raccordé : aucun déploiement direct autorisé.')
    require(site.instance == runtime.state.name, 'Configuration explicite du site requise avant restauration distante.')
    write_state(directory(runtime) / 'deployment.json', {**receipt, 'status': 'rollback_pending_verification'})
    try:
        wrangler('rollback', receipt['worker_version_id'], '--config', bundle / 'wrangler.json', '--yes',
                 '--message', 'WP Static Studio : restauration du starter', account=site.account_id, capture=True)
        result = verify(bundle, site.public_origin)
        activate(runtime, receipt, result)
        print('Rollback vérifié : ' + receipt['release_id'], flush=True)
        return result
    except Exception:
        write_state(directory(runtime) / 'deployment.json', {**receipt, 'status': 'recovery_required'})
        raise


def rollback(runtime, version):
    require(VERSION.fullmatch(version), 'Identifiant Worker invalide.')
    with lock(runtime):
        path = directory(runtime) / 'deployments' / (version + '.json')
        require(path.is_file() and not path.is_symlink(), 'Version sans reçu historique local.')
        return _rollback(runtime, json.loads(path.read_text()))


def _publish(runtime, bundle):
    require_technical_ready(runtime)
    site = site_config.load(runtime)
    require(not site.managed, 'Service de publication agence non raccordé : aucun déploiement direct autorisé.')
    require(site.instance == runtime.state.name, 'Configuration explicite du site requise avant publication distante.')
    bundle, data = checked_bundle(runtime, bundle)
    site = site_config.load(runtime)
    require((bundle / 'entry.ts').read_text() == entry_source(data.get('media_cache') == MEDIA_CACHE), 'Release historique : utiliser son identifiant de rollback, sans recompiler.')
    proof = json.loads((bundle / 'local-verification.json').read_text())
    require(proof.get('release_id') == data['release_id'] and proof.get('status') == 'verified' and proof.get('browser') == 'passed', 'Test local complet de cette release requis.')
    previous = active(runtime)
    status, _, headers = http(site.public_origin + '/')
    require(status == 200 and headers.get('X-Studio-Release') == previous['release_id'], 'La version distante ne correspond plus au reçu local.')
    started = False
    try:
        with stage(bundle, 'remote_r2_sync'):
            r2_sync.sync(data, bundle)
        if previous['release_id'] == data['release_id']:
            print('Version déjà en ligne et R2 vérifié : aucun redéploiement.', flush=True)
            return {**previous, 'unchanged': True}
        with stage(bundle, 'worker_dry_run'):
            wrangler('deploy', '--dry-run', '--config', bundle / 'wrangler.json', account=site.account_id, capture=True)
        started = True
        write_state(directory(runtime) / 'deployment.json', {**previous, 'status': 'deployment_in_progress', 'candidate_release': data['release_id']})
        with stage(bundle, 'worker_deploy'):
            output = wrangler('deploy', '--config', bundle / 'wrangler.json', '--outdir', bundle / 'deploy', account=site.account_id, capture=True).stdout
        match = re.search(r'Current Version ID:\s*([0-9a-f-]{36})', output)
        require(match, 'Version publiée non identifiée ; restauration de la version précédente.')
        receipt = save_receipt(runtime, {'worker_version_id': match.group(1), 'release_id': data['release_id'], 'url': site.public_origin,
                                        'config_hash': digest((bundle / 'wrangler.json').read_bytes())})
        write_state(directory(runtime) / 'deployment.json', {**receipt, 'status': 'deployed_pending_verification'})
        with stage(bundle, 'remote_http_verification'):
            result = verify(bundle, site.public_origin)
        activate(runtime, receipt, result)
        write_state(directory(runtime) / 'last-publication.json', {
            'worker_version_id': receipt['worker_version_id'], 'release_id': receipt['release_id'],
            'published_at': datetime.now(timezone.utc).isoformat(),
        })
        print('Publication vérifiée : ' + data['release_id'], flush=True)
        return receipt
    except Exception as error:
        if started:
            try: _rollback(runtime, previous)
            except Exception as recovery:
                raise RuntimeError('Publication échouée et restauration non confirmée. Utiliser rollback --version ' + previous['worker_version_id'] + '. Cause : ' + str(recovery)) from error
            raise PublicationReverted('La nouvelle publication n’a pas été validée. La version précédente a été rétablie ; vos réglages et contenus locaux sont conservés.') from error
        raise


def publish(runtime, bundle):
    with lock(runtime): return _publish(runtime, bundle)


def browser(proxy=False, origin=None, public=PUBLIC):
    command = ['node', str(ROOT / 'tests/starter-browser.mjs'), origin or public, '--static']
    if origin is None: command.append('--remote')
    if proxy: command.append('--proxy=http://127.0.0.1:8791')
    subprocess.run(command, cwd=ROOT, check=True, timeout=120)


def local_test(runtime, bundle):
    bundle, data = checked_bundle(runtime, bundle)
    site = site_config.load(runtime)
    require((bundle / 'entry.ts').read_text() == entry_source(data.get('media_cache') == MEDIA_CACHE), 'Release historique : utiliser son rollback distant sans recompiler.')
    with socket.socket() as sock:
        try: sock.bind(('127.0.0.1', 8791))
        except OSError: raise RuntimeError('Le port de test 8791 est déjà utilisé.')
    with stage(bundle, 'local_r2_seed'):
        entries = r2_sync.entries(data, bundle)
        manifest = bundle / 'local-r2-upload.json'
        manifest.write_bytes(json_bytes(entries))
        subprocess.run(['node', str(ROOT / 'scripts/local_r2_seed.mjs'), str(manifest),
                        str(bundle / 'state' / 'v3'), site.media_bucket], cwd=ROOT, check=True, timeout=300)
    with (bundle / 'local-runtime.log').open('wb') as log:
        process = subprocess.Popen([str(ROOT / 'node_modules/.bin/wrangler'), 'dev', '--local', '--config', str(bundle / 'wrangler.json'),
            '--ip', '127.0.0.1', '--port', '8791', '--inspector-port', '0', '--persist-to', str(bundle / 'state'),
            '--show-interactive-dev-session=false'], cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            for attempt in range(60):
                require(process.poll() is None, 'Worker local arrêté : consulter ' + str(bundle / 'local-runtime.log'))
                try:
                    status, _, headers = http('http://127.0.0.1:8791/')
                    if status == 200 and headers.get('X-Studio-Release') == data['release_id']: break
                except OSError: pass
                time.sleep(.5)
            else: raise RuntimeError('Worker local non disponible.')
            with stage(bundle, 'local_http_verification'):
                result = verify(bundle, 'http://127.0.0.1:8791')
            with stage(bundle, 'local_browser_verification'):
                if data.get('url_policy') == 'root-relative-v1': browser(origin='http://127.0.0.1:8791')
                else: browser(proxy=True, public=site.public_origin)
            write_state(bundle / 'local-verification.json', {**result, 'browser': 'passed'})
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try: process.wait(timeout=10)
                except subprocess.TimeoutExpired: os.killpg(process.pid, signal.SIGKILL); process.wait()


def php_payload(runtime, expression, payload=None):
    code = ''
    if payload is not None:
        encoded = base64.b64encode(json_bytes(payload)).decode()
        code = '$p=json_decode(base64_decode("' + encoded + '"),true,512,JSON_THROW_ON_ERROR);'
    return runtime.wp('eval', code + expression).stdout


def candidate(runtime):
    """Produce a second real WP rendering, then restore the editorial copy in finally."""
    before = runtime.report()
    info = json.loads(php_payload(runtime, '$id=(int)get_option("page_on_front");$hero=get_field("hero-homepage",$id);'
        'echo wp_json_encode(["id"=>$id,"title"=>get_post_meta($id,"hero-homepage_title",true),'
        '"image"=>get_post_meta((int)$hero["images"]["desktop"],"_wp_attached_file",true)]);'))
    relative = Path(info['image'])
    require(not relative.is_absolute() and '..' not in relative.parts and relative.suffix == '.png', 'Image de test non prise en charge.')
    image = runtime.content / 'uploads' / relative
    require(not image.is_symlink() and image.resolve().is_relative_to((runtime.content / 'uploads').resolve()), 'Chemin média interdit.')
    original = image.read_bytes()
    require(original.startswith(b'\x89PNG\r\n\x1a\n') and struct.unpack('>II', original[16:24]) == (640, 360), 'Image fixture attendue (640 × 360).')
    backup = directory(runtime) / ('editorial-backup-' + secrets.token_hex(4)); backup.mkdir(mode=0o700)
    (backup / 'original.png').write_bytes(original)
    write_state(backup / 'journal.json', {'state': 'prepared', 'content_revision': before['content_revision'], 'original': info})
    title = info['title'] + ' — version B (test de publication)'
    def chunk(kind, value): return struct.pack('>I', len(value)) + kind + value + struct.pack('>I', zlib.crc32(kind + value))
    # Synthetic test image, same geometry and MIME type as the fixture.
    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 640, 360, 8, 2, 0, 0, 0))
    png += chunk(b'IDAT', zlib.compress((b'\0' + b'\x26\xa5\x71' * 640) * 360)) + chunk(b'IEND', b'')
    try:
        php_payload(runtime, 'if(!update_field("hero-homepage_title",$p["title"],$p["id"]))throw new RuntimeException("Titre non modifié.");', {**info, 'title': title})
        image.write_bytes(png)
        second = build(runtime)
        data = audit(second)
        require(title in (second / 'public/index.html').read_text(), 'Le rendu ne reflète pas le titre modifié.')
        require(any(item['sha256'] == digest(png) for item in data['media'].values()), 'Le nouveau média manque dans le rendu.')
        write_state(backup / 'candidate.json', {'bundle': str(second), 'title': title, 'image_hash': digest(png)})
    finally:
        image.write_bytes(original)
        php_payload(runtime, 'update_field("hero-homepage_title",$p["title"],$p["id"]);', info)
        require(runtime.report()['content_revision'] == before['content_revision'], 'Restauration éditoriale non confirmée : sauvegarde ' + str(backup))
        write_state(backup / 'journal.json', {'state': 'restored', 'content_revision': before['content_revision'], 'original': info})
    return second


def cycle(runtime):
    with lock(runtime):
        before = runtime.report()['content_revision']
        old = active(runtime)
        require(audit(directory(runtime) / 'releases' / old['release_id'])['source_revision'] == before, 'La copie éditoriale ne correspond pas à la version de départ.')
        base = build(runtime)
        local_test(runtime, base)
        first = _publish(runtime, base)
        try:
            second = candidate(runtime)
            base_data = audit(base); second_data = audit(second)
            require(base_data['files'] == second_data['files'] and base_data['source_revision'] != second_data['source_revision'], 'Le scénario doit modifier le contenu uniquement.')
            require(set(base_data['media']) != set(second_data['media']), 'Deux images publiques distinctes requises.')
            local_test(runtime, second)
            running = runtime.compose('ps', '--services', '--status', 'running', capture=True).stdout.split()
            require(set(running) <= {'wordpress', 'database'}, 'Services locaux inattendus.')
            try:
                runtime.compose('stop', 'wordpress', 'database')
                require(not runtime.compose('ps', '--services', '--status', 'running', capture=True).stdout.strip(), 'Backend encore actif.')
                published = _publish(runtime, second)
                browser(public=site_config.load(runtime).public_origin)
                restored = _rollback(runtime, first)
                browser(public=site_config.load(runtime).public_origin)
                for path, item in second_data['media'].items():
                    status, body, _ = http(site_config.load(runtime).public_origin + path)
                    require(status == 200 and digest(body) == item['sha256'], 'Média B inaccessible après rollback A.')
                report = {'passed': True, 'backend_stopped': True, 'base_version': first['worker_version_id'],
                    'candidate_version': published['worker_version_id'], 'restored_release': first['release_id'],
                    'candidate_release': published['release_id'], 'candidate_media_retained': True, 'restored': restored}
            finally:
                if running: runtime.compose('start', '--wait', '--wait-timeout', '120', *running)
        except Exception:
            value = json.loads((directory(runtime) / 'deployment.json').read_text())
            if value.get('release_id') != first['release_id'] or value.get('status') != 'deployed_verified': _rollback(runtime, first)
            raise
        require(runtime.report()['content_revision'] == before, 'Le contenu éditorial a changé pendant le cycle.')
        report['editorial_source_unchanged'] = True
        write_state(directory(runtime) / 'release-cycle-report.json', report)
        print('Cycle vérifié : A → B → A ; titre, image, recherche et pages cohérents ; contenu local restauré.', flush=True)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['test', 'publish', 'rollback', 'cycle', 'history'])
    parser.add_argument('--instance', default=site_config.DEFAULT.instance)
    parser.add_argument('--bundle', type=Path)
    parser.add_argument('--version')
    args = parser.parse_args(); runtime = StarterRuntime(args.instance)
    if args.command == 'cycle': cycle(runtime)
    elif args.command == 'history':
        # History must remain available when an interrupted operation needs recovery.
        state = json.loads((directory(runtime) / 'deployment.json').read_text())
        if state.get('status') == 'deployed_verified': active(runtime)
        for path in sorted((directory(runtime) / 'deployments').glob('*.json')): print(path.read_text().strip())
    elif args.command == 'rollback':
        require(args.version, '--version requis.'); rollback(runtime, args.version)
    else:
        require(args.bundle, '--bundle requis.')
        if args.command == 'test':
            with lock(runtime): local_test(runtime, args.bundle)
        else: publish(runtime, args.bundle)


if __name__ == '__main__':
    try: main()
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
        print('Échec : ' + str(error), file=sys.stderr); sys.exit(1)
