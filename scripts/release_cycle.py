#!/usr/bin/env python3
"""Publish audited prototype releases and verify an actual Cloudflare rollback."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import time

from prototype import Prototype, ROOT
from cloudflare import http, load_bundle, paths, public_manifest, remote_config, test_media, wrangler
from static_build import digest, inventory, json_bytes, require, scan_bytes


def resources(prototype):
    return json.loads((paths(prototype)[0] / 'remote-resources.json').read_text())


def select(prototype, release):
    bundle, data = load_bundle(prototype, release)
    directory, local_path, _ = paths(prototype)
    config = json.loads(local_path.read_text())
    config['vars']['RELEASE_ID'] = release
    config['assets']['directory'] = str(bundle / 'public')
    if data.get('media_storage') == 'r2':
        config['r2_buckets'] = [{'binding': 'PUBLIC_MEDIA', 'bucket_name': 'wpstudio-prototype-media'}]
    else:
        config.pop('r2_buckets', None)
    local_path.write_bytes(json_bytes(config))
    (directory / 'current').write_text(release + '\n')
    remote_config(prototype)


def verify(prototype, release):
    bundle, data = load_bundle(prototype, release, check_sources=False)
    base = data['public_origin']
    projection = json.loads((bundle / 'projection.json').read_text())
    for attempt in range(20):
        status, body, headers = http(base + '/wp-json/wp/v2/news?per_page=100&orderby=id&order=asc')
        if status == 200 and headers.get('X-Studio-Release') == release:
            break
        time.sleep(1)
    else:
        raise RuntimeError('La version attendue n’est pas active.')
    require(json.loads(body) == sorted(projection['posts'], key=lambda post: post['id']), 'Projection D1 différente de la release attendue.')
    manifest = public_manifest(prototype, data)
    propagation_retries = {}
    for path in manifest['routes'] + manifest['assets'] + ['/robots.txt', '/sitemap.xml']:
        name = path.lstrip('/') + 'index.html' if path.endswith('/') else path.lstrip('/')
        expected = manifest.get('external_assets', {}).get(path, manifest['files'].get(name))
        require(bool(expected), 'Fichier absent du manifeste : ' + path)
        for attempt in range(15):
            status, body, headers = http(base + path)
            if status == 200 and digest(body) == expected['sha256']:
                if attempt:
                    propagation_retries[path] = attempt
                break
            if attempt == 0:
                print('Attente de cohérence : ' + path + ' ; hash reçu ' + digest(body)[:12], flush=True)
            time.sleep(1)
        else:
            raise RuntimeError(f'HTML/asset/média incohérent après attente : {path} (HTTP {status}, reçu {digest(body)}, attendu {expected["sha256"]})')
        require(not headers.get('Set-Cookie'), 'Cookie inattendu sur le fichier public.')
        scan_bytes(body)
    test_media(base, manifest)
    return {'release_id': release, 'routes': len(manifest['routes']),
            'public_files': len(manifest['files']), 'r2_media': len(manifest.get('external_assets', {})),
            'propagation_retries': propagation_retries}


def save_receipt(prototype, version, release, config):
    require(bool(re.fullmatch(r'[0-9a-f-]{36}', version)), 'Identifiant de version Worker invalide.')
    directory = paths(prototype)[0] / 'deployments'
    directory.mkdir(exist_ok=True)
    receipt = {'worker_version_id': version, 'release_id': release, 'config': config}
    path = directory / (version + '.json')
    if path.exists():
        require(json.loads(path.read_text()) == receipt, 'Reçu de version existant différent.')
    else:
        path.write_bytes(json_bytes(receipt))
    return receipt


def activate_record(prototype, receipt):
    directory = paths(prototype)[0]
    state = resources(prototype)
    state.update({'status': 'deployed_verified', 'release_id': receipt['release_id'],
                  'worker_version_id': receipt['worker_version_id']})
    (directory / 'remote-resources.json').write_bytes(json_bytes(state))
    (directory / 'wrangler.remote.json').write_bytes(json_bytes(receipt['config']))
    (directory / 'current').write_text(receipt['release_id'] + '\n')
    # Keep local dev pointed at the restored graph too; remote account IDs stay remote.
    local_path = paths(prototype)[1]
    local = json.loads(local_path.read_text())
    local['vars']['RELEASE_ID'] = receipt['release_id']
    local['assets']['directory'] = receipt['config']['assets']['directory']
    if receipt['config'].get('r2_buckets'):
        local['r2_buckets'] = [{'binding': 'PUBLIC_MEDIA', 'bucket_name': 'wpstudio-prototype-media'}]
    else:
        local.pop('r2_buckets', None)
    local_path.write_bytes(json_bytes(local))


def rollback(prototype, receipt):
    config = paths(prototype)[0] / 'wrangler.remote.json'
    wrangler('rollback', receipt['worker_version_id'], '--config', config, '--yes',
             '--message', 'WP Studio : restauration vérifiée du prototype', capture=True)
    result = verify(prototype, receipt['release_id'])
    activate_record(prototype, receipt)
    print('OK — Rollback distant vérifié : ' + receipt['release_id'], flush=True)
    return result


def publish(prototype, release):
    directory = paths(prototype)[0]
    previous = resources(prototype)
    # Preserve the last actual deployment before rewriting the candidate config.
    old_config = json.loads((directory / 'wrangler.remote.json').read_text())
    require(old_config['vars']['RELEASE_ID'] == previous['release_id'], 'La configuration active ne correspond pas au dernier déploiement enregistré.')
    old_receipt = save_receipt(prototype, previous['worker_version_id'], previous['release_id'], old_config)
    config_path = directory / 'wrangler.remote.json'
    deployment_started = False
    try:
        select(prototype, release)
        bundle, data = load_bundle(prototype, release)
        config = json.loads(config_path.read_text())
        manifest = public_manifest(prototype, data)
        # Stage dependencies first. Existing release projections remain intact.
        wrangler('d1', 'execute', 'PUBLIC_DB', '--remote', '--config', config_path,
                 '--file', bundle / 'projection.sql', '--yes', capture=True)
        for path, metadata in manifest.get('external_assets', {}).items():
            wrangler('r2', 'object', 'put', previous['bucket_name'] + path, '--remote', '--config', config_path,
                     '--file', bundle / 'media' / Path(path).name, '--content-type', metadata['content_type'],
                     '--cache-control', 'public, max-age=31536000, immutable', capture=True)
        wrangler('deploy', '--dry-run', '--config', config_path, capture=True)
        deployment_started = True
        output = wrangler('deploy', '--config', config_path, capture=True).stdout
        match = re.search(r'Current Version ID:\s*([0-9a-f-]{36})', output)
        require(bool(match), 'La version publiée n’a pas pu être identifiée ; restauration nécessaire.')
        receipt = save_receipt(prototype, match[1], release, config)
        verify(prototype, release)
        activate_record(prototype, receipt)
        print('OK — Publication distante vérifiée : ' + release, flush=True)
        return receipt
    except Exception:
        if deployment_started:
            rollback(prototype, old_receipt)
        else:
            activate_record(prototype, old_receipt)
        raise


def cycle(prototype, base_release, candidate_release):
    _, base = load_bundle(prototype, base_release)
    _, candidate = load_bundle(prototype, candidate_release)
    require(base_release != candidate_release and base.get('variant') == 'base' and candidate.get('variant') == 'second', 'Deux variantes de démonstration distinctes requises.')
    require(base['media_storage'] == candidate['media_storage'] and base['static_release_id'] == candidate['static_release_id'], 'Les variantes doivent dériver du même état WordPress.')
    before = inventory(prototype)['source_revision']
    require(before == public_manifest(prototype, base)['source_revision'], 'WordPress a évolué ; préparer à nouveau les deux variantes.')
    running = prototype.compose('ps', '--services', '--status', 'running', capture=True).stdout.split()
    require(set(running) <= {'wordpress', 'database'}, 'Services locaux inattendus.')
    first = None
    try:
        prototype.compose('stop', 'wordpress', 'database')
        require(not prototype.compose('ps', '--services', '--status', 'running', capture=True).stdout.strip(), 'Backend encore actif.')
        if resources(prototype)['release_id'] == base_release:
            verify(prototype, base_release)
            active = resources(prototype)
            first = save_receipt(prototype, active['worker_version_id'], base_release,
                                 json.loads((paths(prototype)[0] / 'wrangler.remote.json').read_text()))
        else:
            first = publish(prototype, base_release)
        second = publish(prototype, candidate_release)
        result = rollback(prototype, first)
        # Pages loaded before rollback must still be able to fetch the candidate's immutable media.
        test_media(base['public_origin'], public_manifest(prototype, candidate))
        query = 'SELECT release_id, COUNT(*) AS posts FROM public_posts WHERE release_id IN (' \
            + ','.join("'" + value + "'" for value in [base_release, candidate_release]) + ') GROUP BY release_id'
        rows = json.loads(wrangler('d1', 'execute', 'PUBLIC_DB', '--remote', '--config',
            paths(prototype)[0] / 'wrangler.remote.json', '--command', query, '--json', capture=True).stdout)[0]['results']
        require({row['release_id']: row['posts'] for row in rows} == {base_release: base['posts'], candidate_release: candidate['posts']}, 'Une projection restaurable a été perdue.')
        subprocess.run(['node', str(ROOT / 'tests/prototype-browser.mjs'), base['public_origin'], '--static', '--remote'], check=True, timeout=90)
        report = {'passed': True, 'backend_stopped': True, 'base_version': first['worker_version_id'],
                  'candidate_version': second['worker_version_id'], 'restored_release': base_release,
                  'candidate_release': candidate_release, 'media_storage': base['media_storage'],
                  'candidate_data_retained': True,
                  'candidate_media_retained': True if base['media_storage'] == 'r2' else None, 'verified': result}
    except Exception:
        if first and resources(prototype)['release_id'] != base_release:
            rollback(prototype, first)
        raise
    finally:
        if running:
            prototype.compose('start', '--wait', '--wait-timeout', '90', *running)
    require(inventory(prototype)['source_revision'] == before, 'L’état éditorial a changé pendant le test.')
    report['editorial_source_unchanged'] = True
    (paths(prototype)[0] / 'release-cycle-report.json').write_bytes(json_bytes(report))
    print('OK — Cycle complet : publication A, publication B, rollback A ; HTML/API/médias cohérents, données locales conservées.', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['publish', 'cycle', 'verify'])
    parser.add_argument('--instance', default='demo')
    parser.add_argument('--release', required=True)
    parser.add_argument('--candidate')
    args = parser.parse_args()
    require(bool(re.fullmatch(r'[a-z][a-z0-9-]{0,24}', args.instance)), 'Instance invalide.')
    prototype = Prototype(args.instance)
    if args.command == 'publish':
        publish(prototype, args.release)
    elif args.command == 'cycle':
        require(bool(args.candidate), '--candidate requis.')
        cycle(prototype, args.release, args.candidate)
    else:
        print(json.dumps(verify(prototype, args.release)))


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as error:
        print('Échec : ' + str(error), file=sys.stderr)
        sys.exit(1)
