"""Transactional Docker → native conversion. Called under the site's operation lock."""
import json
from pathlib import Path
import secrets
import shutil
import urllib.error
import urllib.request

from prototype import ROOT, private_write
from static_build import require, digest, json_bytes
from starter import StarterRuntime
from native_runtime import bundle_ready, write
from studio_package import dump, restore, account_fingerprint

class MigrationError(RuntimeError): pass


def journal(runtime): return runtime.state / 'runtime-migration/current.json'


def status(runtime):
    try: data = json.loads(journal(runtime).read_text())
    except FileNotFoundError: return {'recovery_required':False}
    return {'recovery_required': data['status'] not in {'verified','rolled_back'}, 'status':data['status']}


def backup_path(runtime, data):
    require(isinstance(data.get('id'), str) and __import__('re').fullmatch(r'[a-f0-9]{16}',data['id']), 'Sauvegarde de migration invalide.')
    return runtime.state / 'runtime-migration' / data['id']


def index(folder):
    result = {}
    for path in folder.rglob('*'):
        require(not path.is_symlink(), 'Lien symbolique interdit dans les contenus à migrer.')
        if path.is_file(): result[path.relative_to(folder).as_posix()] = digest(path.read_bytes())
    return result


def recover(runtime, progress=lambda *args:None):
    path = journal(runtime); data = json.loads(path.read_text()); backup = backup_path(runtime, data)
    require(data['status'] not in {'verified','rolled_back'}, 'Aucune migration interrompue à rétablir.')
    progress('recovering',25,'Rétablissement de la copie WordPress précédente…')
    native = StarterRuntime(runtime.state.name, engine='native')
    native.native_engine().stop()
    if data.get('clone_instance'):
        require(__import__('re').fullmatch(r'starter-migrate-[a-f0-9]{8}', data['clone_instance']), 'Copie de migration invalide.')
        clone = StarterRuntime(data['clone_instance'], engine='native')
        if clone.state.exists(): clone.native_engine().stop()
    marker = runtime.state / 'native-runtime.json'
    # The source database was never imported over or deleted.
    if data.get('snapshot_ready'):
        meta = json.loads((backup / 'snapshot.json').read_text())
        require(index(backup / 'wp-content') == meta['files'] and digest((backup / 'database.sql').read_bytes()) == meta['sql_sha256'], 'Sauvegarde de migration modifiée ; copie conservée pour diagnostic.')
        # Only the migration may have written these copies; the UI is blocked until completion.
        for item in runtime.content.iterdir():
            require(not item.is_symlink(), 'Lien inattendu dans les contenus locaux.')
            if item.is_dir(): shutil.rmtree(item)
            else: item.unlink()
        shutil.copytree(backup / 'wp-content', runtime.content, dirs_exist_ok=True)
    marker.unlink(missing_ok=True)
    if (runtime.state / 'native').exists():
        destination = backup / ('failed-native-' + secrets.token_hex(4))
        shutil.move(str(runtime.state / 'native'), destination)
    docker = StarterRuntime(runtime.state.name)
    docker.start_services()
    if data.get('snapshot_ready'):
        require(docker.report()['content_revision'] == meta['revision'] and account_fingerprint(docker) == meta['accounts'], 'La copie précédente n’a pas été confirmée après restauration.')
    data['status'] = 'rolled_back'; write(path,data)
    return docker


def check_pages(runtime):
    routes = json.loads(runtime.wp('eval-file','/opt/studio-starter/public-routes.php').stdout)['urls']
    require(0 < len(routes) <= 100, 'Inventaire du site natif hors limites.')
    for url in routes:
        require(url.startswith(runtime.url + '/'), 'Route de contrôle étrangère.')
        if '/wp-static/error/404/' in url: continue
        with urllib.request.urlopen(url,timeout=15) as response:
            body = response.read()
            require(response.status == 200 and b'Fatal error' not in body and b'Database connection' not in body, 'Page native non validée.')
    with urllib.request.urlopen(runtime.url + '/wp-login.php',timeout=15) as response:
        require(b'name="log"' in response.read(), 'Connexion WordPress native non validée.')


def migrate(runtime, progress=lambda *args:None):
    require(bundle_ready(), 'Le moteur WordPress intégré doit être installé avant la migration.')
    if status(runtime)['recovery_required']:
        return recover(runtime,progress)
    require(getattr(runtime,'engine','docker') == 'docker', 'Ce site utilise déjà le moteur intégré.')
    require(not (runtime.state / 'native').exists(), 'Un ancien moteur local est présent ; diagnostic requis avant migration.')
    from starter_cloud import require_technical_ready
    require_technical_ready(runtime)
    # Freeze HTTP writes before taking the complete database and media snapshot.
    runtime.start_services()
    identifier=secrets.token_hex(8);backup=runtime.state/'runtime-migration'/identifier
    backup.mkdir(parents=True, mode=0o700)
    clone=StarterRuntime('starter-migrate-'+secrets.token_hex(4),engine='native')
    data={'format':1,'id':identifier,'status':'preparing','snapshot_ready':False,'clone_instance':clone.state.name}
    write(journal(runtime),data)
    require(not clone.state.exists(),'Copie de contrôle déjà présente.')
    try:
        progress('backup',15,'Sauvegarde des contenus, médias et comptes WordPress…')
        runtime.compose('stop','wordpress')
        before=runtime.report();accounts=account_fingerprint(runtime)
        files=index(runtime.content)
        shutil.copytree(runtime.content,backup/'wp-content')
        dump(runtime,backup/'database.sql')
        meta={'revision':before['content_revision'],'accounts':accounts,'files':files,'sql_sha256':digest((backup/'database.sql').read_bytes())}
        write(backup/'snapshot.json',meta)
        data.update(snapshot_ready=True,status='testing');write(journal(runtime),data)
        progress('testing',35,'Vérification du site sur une copie sans Docker…')
        clone.state.mkdir(mode=0o700)
        shutil.copytree(backup/'wp-content',clone.content)
        for name in ['database-password','root-password','admin-password']:
            private_write(clone.state/name,(runtime.state/name).read_text())
        clone.initialize();clone.start_services();restore(clone,backup/'database.sql')
        clone.wp('search-replace',runtime.url,clone.url,'--all-tables-with-prefix','--skip-columns=guid','--precise','--quiet','--skip-plugins','--skip-themes')
        require(clone.report()['content_revision']==meta['revision'] and account_fingerprint(clone)==meta['accounts'],'La copie native ne correspond pas au site actuel.')
        check_pages(clone)
        clone.wp('search-replace',clone.url,runtime.url,'--all-tables-with-prefix','--skip-columns=guid','--precise','--quiet','--skip-plugins','--skip-themes')
        clone.compose('stop')
        data['status']='activating';write(journal(runtime),data)
        progress('activating',75,'Activation du moteur intégré à la même adresse locale…')
        native=StarterRuntime(runtime.state.name,engine='native');native.native_conversion=True
        native.initialize()
        shutil.move(str(clone.state/'native/database'),native.state/'native/database')
        shutil.copyfile(clone.state/'native/database-ready.json',native.state/'native/database-ready.json')
        native.start_services()
        require(native.report()['content_revision']==meta['revision'] and account_fingerprint(native)==meta['accounts'],'La migration native n’a pas conservé les contenus et comptes.')
        check_pages(native)
        # Same URL, same registry, same publication history. Only the local engine changes.
        private_write(native.state/'native-runtime.json',json_bytes({'format':1,'engine':'native'}).decode())
        runtime.compose('stop','database')
        data.update(status='verified',engine='native',revision=meta['revision']);write(journal(runtime),data)
        progress('done',95,'WordPress fonctionne avec le moteur intégré. Docker n’est plus nécessaire pour ce site.')
        return StarterRuntime(runtime.state.name)
    except Exception as error:
        try: recover(runtime,progress)
        except Exception as recovery_error:
            raise MigrationError('La migration est suspendue. Utilisez « Rétablir WordPress » ; les sauvegardes sont conservées sur ce Mac.') from recovery_error
        raise MigrationError('La migration n’a pas été validée. La copie WordPress précédente a été rétablie ; vos contenus sont conservés.') from error
    finally:
        if clone.envfile.exists():clone.compose('stop')
        if clone.state.exists():shutil.rmtree(clone.state)
