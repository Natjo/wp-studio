"""Isolated two-site UI fixture. No Docker, credentials or remote writes."""
import json
import argparse
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import ExitStack

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import site_config
import delivery_config
from static_build import digest, json_bytes
import site_registry
import studio_bridge as bridge
import studio_server

parser=argparse.ArgumentParser();parser.add_argument('--managed',action='store_true');parser.add_argument('--environments',action='store_true');args=parser.parse_args()

with tempfile.TemporaryDirectory(prefix='studio-multisite-') as temporary, ExitStack() as patches:
    root = Path(temporary); local = root / '.local'; store = local / 'studio'
    a = site_config.DEFAULT; value = a.as_dict(); value.update(id='site-b', instance='starter-site-b', name='Site B', subtitle='Second projet')
    value['cloudflare'].update(worker_name='worker-b', media_bucket='bucket-b', public_origin='https://worker-b.example.workers.dev')
    b = site_config.parse(value)
    if args.environments:
        links={'local':a.id,'prod':b.id}
        a=site_config.parse({**a.as_dict(),'environment':'local','environments':links})
        b=site_config.parse({**b.as_dict(),'environment':'prod','environments':links})
    if args.managed:
        description=delivery_config.from_site(b,'11111111-1111-4111-8111-111111111111')
        b=site_config.parse(delivery_config.local_configuration(description,b.instance))
    for index, site in enumerate((a, b), 1):
        folder = local / site.instance; folder.mkdir(parents=True)
        (folder / 'site.json').write_text(json.dumps(site.as_dict()))
        imported={'project_id':site.delivery['project_id'],'site_id':site.id,'signature_verified':True,'delivery_format':1,'publication_mode':'managed','delivery_sha256':digest(json_bytes(site.delivery))} if site.managed else {}
        (folder / 'import-receipt.json').write_text(json.dumps(imported))
        release = 'starter-' + str(index) * 20; version = str(index) * 8 + '-1111-4111-8111-111111111111'
        cloud = folder / 'starter-cloud'; bundle = cloud / 'releases' / release; bundle.mkdir(parents=True)
        receipt = {'worker_version_id': version, 'release_id': release, 'status': 'deployed_verified'}
        bridge.write_state(cloud / 'deployment.json', receipt)
        bridge.write_state(cloud / 'deployments' / (version + '.json'), receipt)
        bridge.write_state(bundle / 'release-data.json', {'pages': {'/': {}, '/__404/': {}, '/recherche/': {}}, 'source_revision':'revision-' + str(index)})
        bridge.write_state(bundle / 'remote-verification.json', {'status':'verified', 'release_id':release, 'pages':index, 'assets':0})
        bridge.write_state(cloud / 'last-publication.json', {'worker_version_id':version, 'published_at':f'2026-12-0{index}T12:00:00+00:00'})
        location = store if site == a else folder / 'studio'
        bridge.write_state(location / 'snapshot.json', {'active_version':version,'online':{'status':'live'}, 'local':{'status':'stopped','revision':'revision-' + str(index)}})
    for patcher in (patch.object(bridge, 'ROOT', root), patch.object(bridge, 'STORE', store), patch.object(site_registry, 'LOCAL', local),
                    patch.object(bridge, 'StarterRuntime', side_effect=lambda instance: SimpleNamespace(state=local / instance, url='http://127.0.0.1:' + ('10001' if instance == a.instance else '10002')))):
        patches.enter_context(patcher)
    site_registry.read(store)
    site_registry.register(store, b.instance)
    def launch(action, payload):
        if action != 'refresh': raise ValueError('This fixture never starts jobs or writes remotely.')
        if payload: raise ValueError('Unexpected fixture payload.')
        return {'id':'fixture-refresh', 'action':'refresh', 'status':'succeeded', 'progress':100, 'message':'Statut actualisé.'}
    patches.enter_context(patch.object(bridge, 'launch', side_effect=launch))
    with studio_server.Server(0) as server:
        print(server.origin, flush=True)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
