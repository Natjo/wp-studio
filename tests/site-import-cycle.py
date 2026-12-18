"""Real Docker import job in a temporary registry; never deploys or changes a real site."""
import argparse
import json
import os
from pathlib import Path
import secrets
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import ExitStack

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from prototype import ROOT
from starter import StarterRuntime
from starter_release import write_state
from static_build import digest,require
import site_install as install
import studio_package
import site_registry as registry
import studio_bridge as bridge
import site_config

parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--package',type=Path,required=True);args=parser.parse_args()
nonce=secrets.token_hex(6);package=args.package.resolve()
with tempfile.TemporaryDirectory(prefix='site-install-proof-',dir=ROOT/'.local') as temporary,ExitStack() as patches:
    root=Path(temporary);local=root/'.local';local.mkdir();store=local/'studio'
    old=site_config.DEFAULT.as_dict();old.update(id='existing-proof',instance='starter-proof-old',name='Projet précédent')
    old['cloudflare'].update(worker_name='proof-existing',media_bucket='proof-existing-media',public_origin='https://proof-existing.example.workers.dev')
    previous=local/old['instance'];previous.mkdir();write_state(previous/'site.json',old)
    write_state(previous/'import-receipt.json',{'project_id':'11111111-1111-4111-8111-111111111111','signature_verified':True,'trusted_key_sha256':digest(install.TRUST.read_bytes())})
    note=previous/'editorial-note';note.write_text('must stay unchanged');runtimes={}
    def runtime(instance):
        if instance==old['instance']:return SimpleNamespace(state=previous,url='http://127.0.0.1:10001')
        if instance not in runtimes:
            value=StarterRuntime(instance);value.state=local/instance;value.envfile=value.state/'compose.env';value.content=value.state/'wordpress/wp-content'
            value.project='wpstudio-import-proof-'+nonce;runtimes[instance]=value
        return runtimes[instance]
    for patcher in (patch.object(install,'StarterRuntime',side_effect=runtime),patch.object(studio_package,'StarterRuntime',side_effect=runtime),
                    patch.object(bridge,'StarterRuntime',side_effect=runtime),patch.object(studio_package,'ROOT',root),
                    patch.object(registry,'LOCAL',local),patch.object(bridge,'ROOT',root),patch.object(bridge,'STORE',store)):
        patches.enter_context(patcher)
    try:
        registry.register(store,old['instance'])
        with package.open('rb') as stream:plan=install.stage(store,stream,package.stat().st_size)
        require(plan['can_install'] and not plan['existing_site_id'],'Une nouvelle installation est attendue.')
        identifier=secrets.token_hex(12)
        write_state(store/'site-install-jobs'/(identifier+'.json'),{'id':identifier,'action':'install_site','status':'queued','package_token':plan['package_token'],'pid':os.getpid()})
        write_state(store/'site-install-job.json',{'id':identifier})
        install.run(store,identifier);job=install.current(store)
        require(job['status']=='succeeded','Installation de test non validée.')
        site=registry.active(store);require(site.managed and site.id==job['result_site_id'],'Site non sélectionné.')
        with bridge.project_context(site):state=bridge.state()
        proof={'status':job['status'],'selected_site':site.name,'registered_sites':len(registry.sites(store)),
               'wordpress_running':state['local']['status']=='running','mode':state['project']['mode'],
               'publication_available':state['project']['publication_available'],'previous_content_unchanged':note.read_text()=='must stay unchanged',
               'isolated_registry':True,'real_registry_changed':False,'publication_performed':False}
        require(proof['wordpress_running'] and proof['previous_content_unchanged'] and not proof['publication_available'],'État final inattendu.')
        write_state(ROOT/'.local/site-import-job-verification.json',proof);print(json.dumps(proof,indent=2))
    finally:
        for value in runtimes.values():
            require(value.project=='wpstudio-import-proof-'+nonce and value.state.resolve().is_relative_to(root.resolve()),'Nettoyage de test hors périmètre refusé.')
            if value.envfile.exists():value.compose('down','--volumes','--remove-orphans')
