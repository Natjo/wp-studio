#!/usr/bin/env python3
"""Explicit remote cache proof on a temporary Worker; uses only an audited public bundle."""
import argparse
import json
from pathlib import Path
import re
import secrets
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import starter_cloud as cloud
from cloudflare import wrangler, http
from starter_release import write_state
from static_build import require, digest
from cloud_settings import api, credentials


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bundle', required=True, type=Path)
    parser.add_argument('--remote', required=True, action='store_true')
    args = parser.parse_args(); bundle = args.bundle.resolve(); data = cloud.audit(bundle)
    require(data.get('media_cache') == cloud.MEDIA_CACHE and data['media'], 'Bundle média avec cache requis.')
    name = 'wpstudio-cache-proof-' + secrets.token_hex(5)
    config = cloud.configuration(bundle, True); config['name'] = name
    path = bundle / 'wrangler.remote-proof.json'; write_state(path, config)
    report_path = bundle.parent.parent / 'remote-verification.json'
    proof = {'passed': False, 'worker': name, 'source_release': data['release_id'], 'cache_hits': [], 'worker_deleted': False}
    attempted = False
    try:
        wrangler('deploy', '--dry-run', '--config', path, account=cloud.ACCOUNT, capture=True)
        attempted = True
        output = wrangler('deploy', '--config', path, account=cloud.ACCOUNT, capture=True).stdout
        (bundle / 'remote-proof-deployment.log').write_text(output)
        origin = re.search(r'https://' + re.escape(name) + r'\.[a-z0-9-]+\.workers\.dev', output)
        require(origin, 'URL de test non identifiée.'); origin = origin.group()
        print('Worker temporaire déployé ; vérification du cache…', flush=True)
        def ready_http(route, **kwargs):
            for attempt in range(40):
                result = http(origin + route, **kwargs)
                if result[2].get('X-Studio-Release') == data['release_id']: return result
                time.sleep(.5)
            raise RuntimeError('Le Worker de test ne s’est pas propagé pour ' + kwargs.get('method', 'GET') + ' ' + route)
        for route, media in data['media'].items():
            observed = []
            for attempt in range(20):
                status, body, headers = ready_http(route)
                observed.append(headers.get('CF-Cache-Status'))
                if status != 200 or digest(body) != media['sha256'] or headers.get('X-Studio-Release') != data['release_id']:
                    time.sleep(.5); continue
                require(headers.get('Cache-Control') == 'public, max-age=31536000, immutable', 'Politique média différente.')
                if headers.get('CF-Cache-Status', '').upper() == 'HIT': break
                time.sleep(.5)
            else: raise RuntimeError('Aucun cache HIT confirmé : ' + json.dumps(observed))
            etag = headers['ETag']
            code, empty, head = ready_http(route, method='HEAD')
            require(code == 200 and not empty and head.get('ETag') == etag, 'HEAD média incorrect : ' + json.dumps({
                'path': route, 'status': code, 'body_length': len(empty), 'etag_get': etag, 'etag_head': head.get('ETag'),
                'cache': head.get('CF-Cache-Status'), 'release': head.get('X-Studio-Release')}))
            code, empty, conditional = ready_http(route, extra_headers={'If-None-Match': etag})
            require(code == 304 and not empty, 'Cache conditionnel incorrect.')
            proof['cache_hits'].append({'path': route, 'statuses': observed, 'head_verified': True, 'conditional_verified': True})
            print('HIT confirmé : ' + route, flush=True)
        for route in ['/', '/recherche/?s=studio', '/missing/', '/wp-admin/', '/media/' + '0' * 64 + '.png', next(iter(data['media'])) + '?v=1']:
            status, _, headers = ready_http(route)
            require(status == (200 if route in {'/', '/recherche/?s=studio'} else 404), 'Statut hors média incorrect.')
            require(headers.get('Cache-Control') == 'no-store', 'Réponse non média mise en cache.')
            require(headers.get('CF-Cache-Status', '').upper() != 'HIT', 'Cache HIT hors des médias autorisés.')
        proof.update(passed=True, html_search_errors_uncached=True, real_edge_hit_verified=True)
    except Exception as error:
        proof['error'] = str(error)
        raise
    finally:
        if attempted:
            try:
                require(re.fullmatch(r'wpstudio-cache-proof-[0-9a-f]{10}', name), 'Nom de nettoyage invalide.')
                api('/accounts/' + cloud.ACCOUNT + '/workers/scripts/' + name, credentials(), 'DELETE')
                proof['worker_deleted'] = True
            except Exception as error:
                proof['cleanup_error'] = str(error)
                print('Nettoyage à terminer pour ' + name, flush=True)
        write_state(report_path, proof)
    print(json.dumps(proof), flush=True)


if __name__ == '__main__': main()
