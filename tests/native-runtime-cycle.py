"""Import a signed starter into an isolated native instance, test and export locally."""
import argparse
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import urllib.error
import urllib.request

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from prototype import ROOT
from starter import StarterRuntime
from studio_package import import_package, account_fingerprint, dump, restore
from starter_release import write_state, local_test
from starter_cloud import build, audit
from static_build import require,digest
import site_config

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--package',type=Path,required=True)
parser.add_argument('--keep',action='store_true')
parser.add_argument('--resume',help='Reprendre uniquement une copie starter-native-* de ce test.')
args=parser.parse_args()
instance=args.resume or ('starter-native-'+secrets.token_hex(4))
require(__import__('re').fullmatch(r'starter-native-[a-f0-9]{8}',instance),'Instance de test native attendue.')
runtime=StarterRuntime(instance,engine='native')
require(bool(args.resume)==runtime.state.exists(),'État de la copie de test inattendu.')
original=StarterRuntime('starter-validated')
before = original.report()
registry=(ROOT/'.local/studio/sites.json').read_bytes()
try:
    if not args.resume:runtime=import_package(args.package.resolve(),ROOT/'.local/package-keys/agency-test.public.pem',instance,engine='native')
    else:runtime.start_services()
    report=runtime.report();accounts=account_fingerprint(runtime)
    require(report['runtime']['wordpress']=='6.8.3' and report['runtime']['php'].startswith('8.3.'),'Versions natives différentes.')
    subprocess.run(['node',str(ROOT/'tests/starter-browser.mjs'),runtime.url],cwd=ROOT,check=True,timeout=120)
    # The export needs an explicit developer destination, only for local Worker testing.
    config=site_config.DEFAULT.as_dict();config.update(id='native-proof',instance=instance,name='Validation moteur natif')
    config['cloudflare'].update(worker_name='native-proof',media_bucket='native-proof-media',public_origin='https://native-proof.example.workers.dev')
    write_state(runtime.state/'site.json',config)
    bundle=build(runtime);data=audit(bundle);local_test(runtime,bundle)
    (runtime.state/'wordpress/private.sql').write_text('PRIVATE_SQL_SENTINEL')
    (runtime.state/'wordpress/.git').mkdir(exist_ok=True)
    (runtime.state/'wordpress/.git/config').write_text('PRIVATE_GIT_SENTINEL')
    (runtime.content/'uploads/private.php').write_text('<?php echo \'PRIVATE_PHP_SENTINEL\';')
    for path in ['/wp-config.php','/.git/config','/wp-content/uploads/private.php','/private.sql']:
        try:response=urllib.request.urlopen(runtime.url+path)
        except urllib.error.HTTPError as error:response=error
        require(response.code==404,'Fichier privé accessible : '+path)
    (runtime.content/'uploads/private.php').unlink()
    (runtime.state/'wordpress/private.sql').unlink()
    shutil.rmtree(runtime.state/'wordpress/.git')
    runtime.compose('stop');require(not runtime.compose('ps',capture=True).stdout.strip(),'Processus natifs encore actifs.')
    runtime.start_services()
    require(runtime.report()['content_revision']==report['content_revision'] and account_fingerprint(runtime)==accounts,'Redémarrage non fidèle.')
    with (runtime.state/'proof.sql').open('xb') as output:
        runtime.cli_io(['db','export','-'],destination=output)
    restore(runtime,runtime.state/'proof.sql')
    require(runtime.report()['content_revision']==report['content_revision'],'Sauvegarde/restauration non fidèle.')
    after=original.report()
    require(after['content_revision']==before['content_revision'],'Le site source a changé pendant le test.')
    require((ROOT/'.local/studio/sites.json').read_bytes()==registry,'Le registre réel a changé.')
    proof={'status':'verified','engine':'native','instance':instance,'url':runtime.url,'runtime':report['runtime'],
        'revision':report['content_revision'],'media_files':len(report['content']['media_files']),
        'public_pages':len(data['pages']),'export':str(bundle.relative_to(ROOT)), 'browser':'passed','local_worker':'passed',
        'restart':'passed','backup_restore':'passed','original_site_unchanged':True,'registry_unchanged':True,'publication_performed':False}
    write_state(ROOT/'.local/native-engine-verification.json',proof);print(json.dumps(proof,indent=2))
finally:
    if runtime.envfile.exists():runtime.compose('stop')
    if not args.keep and runtime.state.exists():shutil.rmtree(runtime.state)
