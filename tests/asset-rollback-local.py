#!/usr/bin/env python3
"""Prove new asset URLs remain available from the preceding export via local R2."""
import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import asset_version as assets
import starter_cloud as cloud
from cloudflare import http, WRANGLER
from starter_release import write_state
from static_build import require, digest, json_bytes


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--bundle', required=True, type=Path)
    args = parser.parse_args(); a = args.bundle.resolve(); original = cloud.audit(a)
    require(original.get('asset_version'), 'Export versionné requis.')
    files = {path: (a / 'public' / path.lstrip('/')).read_bytes() for path in original['files'] if not path.startswith(assets.ROOT)}
    files[cloud.PREFIX + 'css/app.css'] += b'\n:root{--studio-asset-version-proof:1}\n'
    files, descriptor = assets.version(files, cloud.PREFIX)
    require(descriptor['revision'] != original['asset_version']['revision'], 'Nouvelle version non produite.')
    data = json.loads(json.dumps(original)); data.pop('release_id')
    documents = {route: (a / 'public' / page['file']).read_text().replace(original['asset_version']['prefix'], descriptor['prefix'])
                 for route, page in data['pages'].items()}
    data['asset_version'] = descriptor
    data['files'] = {path: digest(body) for path, body in files.items()}
    for route, document in documents.items():
        data['page_hashes'][route] = digest(document.encode())
        data['pages'][route]['csp'] = cloud.csp(document)
        data['pages'][route]['preload_links'] = cloud.preload_links(document, data['public_origin'] + route, files) if data['pages'][route]['status'] == 200 else []
    if 'html_sizes' in data: data['html_sizes']['output_bytes'] = sum(len(doc.encode()) for doc in documents.values())
    data['release_id'] = 'starter-' + digest(json_bytes(data))[:20]
    b = a.parent / data['release_id']; b.mkdir(exist_ok=True)
    for path, body in files.items():
        target = b / 'public' / path.lstrip('/'); target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(body)
    for route, document in documents.items():
        target = b / 'public' / data['pages'][route]['file']; target.parent.mkdir(parents=True, exist_ok=True); target.write_text(document)
    for route in data['media']:
        target = b / route.lstrip('/'); target.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(a / route.lstrip('/'), target)
    (b / 'worker.ts').write_bytes((a / 'worker.ts').read_bytes()); (b / 'entry.ts').write_bytes((a / 'entry.ts').read_bytes())
    write_state(b / 'release-data.json', data); write_state(b / 'wrangler.json', cloud.configuration(b, True)); cloud.audit(b)
    assets.archive(data, b, remote=False, persist_to=a / 'state')
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    origin = 'http://127.0.0.1:' + str(port)
    with (a / 'asset-rollback-test.log').open('wb') as log:
        process = subprocess.Popen([str(WRANGLER), 'dev', '--local', '--config', str(a / 'wrangler.json'), '--port', str(port),
            '--ip', '127.0.0.1', '--inspector-port', '0', '--persist-to', str(a / 'state'), '--show-interactive-dev-session=false'],
            stdout=log, stderr=log, start_new_session=True)
        try:
            for attempt in range(60):
                require(process.poll() is None, 'Worker local arrêté.')
                try:
                    status, _, headers = http(origin + '/')
                    if status == 200 and headers.get('X-Studio-Release') == original['release_id']: break
                except OSError: pass
                time.sleep(.5)
            else: raise RuntimeError('Worker local indisponible.')
            paths = [path for path in data['files'] if path.startswith(descriptor['prefix'])]
            for path in paths:
                status, body, headers = http(origin + path)
                require(status == 200 and digest(body) == data['files'][path], 'Archive différente : ' + path)
                require(headers.get('Cache-Control') == 'public, max-age=31536000, immutable', 'Cache archive absent.')
                require(headers.get('X-Studio-Release') == original['release_id'], 'La vérification ne passe pas par l’ancienne release.')
            proof = {'passed': True, 'old_release': original['release_id'], 'new_release': data['release_id'],
                'different_graph_urls': True, 'new_assets_served_from_old_release': len(paths), 'local_only': True}
            write_state(a.parent.parent / 'asset-rollback-verification.json', proof); print(json.dumps(proof), flush=True)
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM); process.wait(timeout=15)


if __name__ == '__main__': main()
