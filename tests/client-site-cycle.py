"""Install a real signed client-site package in isolation. No registry writes or deployment."""
import argparse
import json
from pathlib import Path
import secrets
import shutil
import sys
import urllib.error
import urllib.request

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from prototype import ROOT
from studio_package import import_package
from starter import StarterRuntime
from starter_release import write_state
from static_build import require,digest
import site_profile

parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--package',type=Path,required=True);parser.add_argument('--keep',action='store_true');args=parser.parse_args()
instance='starter-client-'+secrets.token_hex(4);runtime=StarterRuntime(instance,engine='native')
registry=ROOT/'.local/studio/sites.json';before=registry.read_bytes()
try:
    print('Vérification et installation du paquet sur une copie de contrôle…',flush=True)
    runtime=import_package(args.package.resolve(),ROOT/'.local/package-keys/agency-test.public.pem',instance,engine='native')
    report=runtime.report();profile=site_profile.load(runtime)
    require(report['runtime']['wordpress']==profile['wordpress'],'Le cœur WordPress n’a pas été conservé.')
    routes=json.loads(runtime.wp('eval',"echo wp_json_encode(array_values(array_unique(array_filter([home_url('/'),function_exists('apply_filters')?apply_filters('wpml_home_url',home_url('/')):null,home_url('/en/')]))));").stdout)
    for route in routes:
        with urllib.request.urlopen(route,timeout=45) as response:
            body=response.read();require(response.status==200 and b'<html' in body.lower(),'Prévisualisation cliente non validée.')
            require(b'Fatal error' not in body and b'Uncaught Error' not in body,'Erreur PHP dans la prévisualisation.')
    home=int(runtime.wp('option','get','page_on_front','--skip-plugins','--skip-themes').stdout.strip())
    import hashlib
    checksum=hashlib.sha256()
    with args.package.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):checksum.update(chunk)
    proof={'archive_sha256':checksum.hexdigest(),'status':'verified','instance':instance,'url':runtime.url,'home_page_id':home,'wordpress':report['runtime']['wordpress'],
        'php':report['runtime']['php'],'theme':profile['theme'],'plugins':profile['plugins'],'public_preview_routes':routes,
        'editorial_entities':len(report['content']['entities']),'media_files':len(report['content']['media_files']),
        'content_revision':report['content_revision'],'registry_unchanged':registry.read_bytes()==before,'publication_performed':False}
    require(proof['registry_unchanged'],'Le registre réel a changé pendant le contrôle.')
    write_state(ROOT/'.local/andera-package-verification.json',proof);print(json.dumps(proof,indent=2),flush=True)
finally:
    if runtime.envfile.exists():runtime.compose('stop')
    if not args.keep and runtime.state.exists():shutil.rmtree(runtime.state)
