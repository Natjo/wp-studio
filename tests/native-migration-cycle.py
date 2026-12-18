"""Real isolated Docker→native migration, including an activation failure and recovery."""
import argparse
import json
from pathlib import Path
import secrets
import shutil
import sys
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
from prototype import ROOT
from starter import StarterRuntime
from starter_release import lock, write_state
from studio_package import import_package,account_fingerprint
from static_build import require,digest
import native_migrate as migration
import site_config

parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--package',type=Path,required=True);args=parser.parse_args()
instance='starter-move-'+secrets.token_hex(4)
source=StarterRuntime(instance);require(not source.state.exists(),'Copie de test déjà présente.')
registry=(ROOT/'.local/studio/sites.json').read_bytes();original=StarterRuntime('starter-validated');real_before=original.report()['content_revision']
try:
    source=import_package(args.package.resolve(),ROOT/'.local/package-keys/agency-test.public.pem',instance,engine='docker')
    cfg=site_config.DEFAULT.as_dict();cfg.update(instance=instance,id='migration-proof',name='Migration de test')
    write_state(source.state/'site.json',cfg)
    source.wp('post','update','5','--post_title=Contenu récent conservé pendant la migration')
    before=source.report();accounts=account_fingerprint(source);url=source.url;config=(source.state/'site.json').read_bytes()
    check=migration.check_pages
    def fail_activation(runtime):
        if runtime.state==source.state:raise RuntimeError('Activation failure injected by the test')
        return check(runtime)
    try:
        with lock(source),patch.object(migration,'check_pages',side_effect=fail_activation):migration.migrate(source)
    except migration.MigrationError:pass
    else:raise RuntimeError('L’échec injecté n’a pas bloqué la migration.')
    require(not (source.state/'native-runtime.json').exists(),'La copie Docker doit être restaurée après échec.')
    require(source.report()['content_revision']==before['content_revision'] and account_fingerprint(source)==accounts,'Échec : contenus ou comptes non conservés.')
    require(not migration.status(source)['recovery_required'],'La restauration précédente doit être confirmée.')
    with lock(source):native=migration.migrate(source)
    require(native.engine=='native' and native.url==url,'Moteur ou adresse locale incorrects.')
    require(native.report()['content_revision']==before['content_revision'] and account_fingerprint(native)==accounts,'Migration non fidèle.')
    require((native.state/'site.json').read_bytes()==config,'Configuration du site modifiée.')
    # No Docker invocation is permitted after migration, including status and backup.
    import subprocess
    actual_run=subprocess.run
    def no_docker(command,*args,**kwargs):
        require(Path(str(command[0])).name!='docker','Docker invoqué par le moteur natif.')
        return actual_run(command,*args,**kwargs)
    with patch.object(subprocess,'run',side_effect=no_docker):
        native.wp('post','update','5','--post_title=Édition native après migration')
        edited=native.report()['content_revision'];native.compose('stop');native.start_services()
        require(native.report()['content_revision']==edited,'L’édition native n’a pas survécu au redémarrage.')
    require((ROOT/'.local/studio/sites.json').read_bytes()==registry and original.report()['content_revision']==real_before,'Le site réel ou son registre a changé.')
    proof={'status':'verified','migration':'docker-to-native','injected_activation_failure':'restored',
        'same_local_url':True,'recent_content_and_accounts_preserved':True,'configuration_preserved':True,
        'native_edit_restart_without_docker':True,'real_site_unchanged':True,'publication_performed':False}
    write_state(ROOT/'.local/native-migration-verification.json',proof);print(json.dumps(proof,indent=2))
finally:
    current=StarterRuntime(instance)
    if current.envfile.exists():current.compose('stop')
    # Only this test's still-existing Docker project/volumes are removed.
    if source.envfile.exists():source.compose('down','--volumes','--remove-orphans')
    if source.state.exists():shutil.rmtree(source.state)
