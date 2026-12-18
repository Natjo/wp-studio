"""Verified initial-package staging and durable installation jobs for Studio."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime, timezone

from prototype import ROOT
from static_build import digest, json_bytes, require
from studio_package import verify_package, import_package, MAX_TOTAL
from starter import StarterRuntime
from starter_release import write_state
import delivery_config
import site_config
import site_registry

TRUST = ROOT / '.local/package-keys/agency-test.public.pem'
TOKEN = re.compile(r'[0-9a-f]{24}')
RUNNING = {'queued', 'running'}


class InstallError(ValueError): pass

def now(): return datetime.now(timezone.utc).isoformat()
def read(path, default=None):
    try: return json.loads(path.read_text())
    except FileNotFoundError: return default


@contextmanager
def operation_lock(store):
    store.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd=os.open(store/'jobs.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX); yield
    finally:os.close(fd)


def safe(job):
    return {key:value for key,value in job.items() if key in {'id','action','status','phase','progress','message','error','started_at','finished_at','result_site_id'}} if job else None


def current(store):
    identifier=read(store/'site-install-job.json',{}).get('id','')
    if not isinstance(identifier,str) or not TOKEN.fullmatch(identifier):return None
    path=store/'site-install-jobs'/(identifier+'.json');job=read(path)
    if job and job['status'] in RUNNING and job.get('pid'):
        try:os.kill(job['pid'],0)
        except ProcessLookupError:
            job.update(status='interrupted',phase='failed',finished_at=now(),error='L’installation a été interrompue. Votre site précédent est conservé.')
            write_state(path,job)
    return job


def active(store):
    job=current(store)
    return bool(job and job['status'] in RUNNING)


def has_sites(store):
    return (store/'sites.json').exists() or (site_registry.LOCAL/site_config.DEFAULT.instance/'import-receipt.json').is_file()


def ensure_idle(store):
    if active(store):raise InstallError('Une installation est déjà en cours.')
    if has_sites(store):
        import studio_bridge as bridge
        site=site_registry.active(store)
        with bridge.project_context(site):job=bridge.current_job()
        if job and job['status'] in RUNNING:raise InstallError('Attendez la fin de l’opération en cours.')


def package_path(store, token):
    if not isinstance(token,str) or not TOKEN.fullmatch(token):raise InstallError('Paquet initial non sélectionné.')
    return store/'site-inbox'/(token+'.wpstudio')


def verified(archive):
    try:
        with tempfile.TemporaryDirectory() as temporary:
            folder=Path(temporary);manifest=verify_package(archive,TRUST,folder)
            if manifest['format_version'] not in {2,3}:raise InstallError('Demandez à votre agence un paquet initial contenant la configuration de livraison.')
            delivery=delivery_config.parse(read(folder/delivery_config.PATH),manifest['project_id'])
            return manifest,delivery
    except InstallError:raise
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,zipfile.BadZipFile,subprocess.SubprocessError) as error:
        raise InstallError('Ce paquet initial est incompatible ou sa signature n’est pas approuvée.') from error


def existing(store, manifest, delivery):
    registered=site_registry.sites(store) if has_sites(store) else []
    folders=[site_registry.LOCAL/site.instance for site in registered]
    folders+=sorted(site_registry.LOCAL.glob('starter-*'))
    seen=set()
    for folder in folders:
        if folder in seen:continue
        seen.add(folder)
        if folder.is_symlink() or not folder.is_dir():continue
        try:receipt=read(folder/'import-receipt.json',{})
        except (ValueError,OSError):continue
        if not isinstance(receipt,dict) or receipt.get('project_id')!=manifest['project_id']:continue
        if receipt.get('signature_verified') is not True or receipt.get('trusted_key_sha256')!=digest(TRUST.read_bytes()):
            raise InstallError('Ce projet existe avec une autre confiance de signature. Contactez votre agence.')
        try:return site_registry.installed(folder.name)
        except (ValueError,RuntimeError,OSError) as error:
            raise InstallError('Ce projet est déjà présent mais sa configuration doit être rétablie par votre agence.') from error
    for site in registered:
        if site.id==delivery['site']['id'] or site.public_origin==delivery['site']['public_origin']:
            raise InstallError('Ce nom de projet ou cette adresse appartient déjà à un autre site installé.')
    target=site_registry.LOCAL/delivery_config.default_instance(delivery)
    if target.exists() or target.is_symlink():raise InstallError('Une copie existe déjà à cet emplacement. Contactez votre agence pour la rétablir.')
    return None


def docker_ready():
    try:
        for command in (['docker','info','--format','{{.ServerVersion}}'],['docker','compose','version','--short']):
            result=subprocess.run(command,capture_output=True,text=True,timeout=15)
            if result.returncode:return False
        return True
    except (OSError,subprocess.SubprocessError):return False


def runtime_requirement(manifest=None):
    from native_runtime import new_engine, bundle_ready
    if (manifest or {}).get('format_version') == 3 or new_engine(ROOT) == 'native':
        ready = bundle_ready()
        return ready, None if ready else 'Le moteur WordPress intégré doit être installé ou mis à jour sur ce Mac.'
    ready = docker_ready()
    return ready, None if ready else 'Démarrez Docker Desktop et vérifiez que Docker Compose est disponible, puis réessayez.'


def inspect(store, archive, token):
    manifest,delivery=verified(archive);found=existing(store,manifest,delivery)
    ready,message=(True,None) if found else runtime_requirement(manifest)
    return {'package_token':token,'name':found.name if found else delivery['site']['name'],
        'public_origin':found.public_origin if found else delivery['site']['public_origin'],
        'wordpress':manifest['versions']['wordpress'],'php':manifest['versions']['php'],
        'signature_verified':True,'existing_site_id':found.id if found else None,'can_install':ready,
        'requirement_message':message}


def stage(store, stream, length):
    if not 0<length<=MAX_TOTAL:raise InstallError('Paquet vide ou trop volumineux.')
    with operation_lock(store):
        ensure_idle(store)
        inbox=store/'site-inbox';inbox.mkdir(exist_ok=True,mode=0o700)
        token=secrets.token_hex(12);path=package_path(store,token)
        try:
            fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as output:
                remaining=length
                while remaining:
                    chunk=stream.read(min(1024*1024,remaining))
                    if not chunk:raise InstallError('Le transfert du paquet est incomplet.')
                    output.write(chunk);remaining-=len(chunk)
            plan=inspect(store,path,token)
            write_state(path.with_suffix('.json'),{'sha256':digest(path.read_bytes())})
            return plan
        except Exception:
            path.unlink(missing_ok=True);path.with_suffix('.json').unlink(missing_ok=True);raise


def stage_file(store, source):
    if source.suffix.lower()!='.wpstudio':raise InstallError('Choisissez un fichier .wpstudio.')
    with os.fdopen(os.open(source,os.O_RDONLY|os.O_NOFOLLOW),'rb') as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):raise InstallError('Fichier ordinaire requis.')
        return stage(store,stream,info.st_size)


def checked_archive(store, token):
    path=package_path(store,token)
    if not path.is_file() or path.is_symlink() or digest(path.read_bytes())!=read(path.with_suffix('.json'),{}).get('sha256'):
        raise InstallError('Le paquet sélectionné a changé. Sélectionnez-le à nouveau.')
    return path


def discard(store, token):
    with operation_lock(store):
        job=current(store)
        if job and job['status'] in RUNNING and job.get('package_token')==token:raise InstallError('L’installation utilise ce paquet.')
        path=package_path(store,token);path.unlink(missing_ok=True);path.with_suffix('.json').unlink(missing_ok=True)
    return {'discarded':True}


def launch(store, token):
    with operation_lock(store):
        ensure_idle(store);checked_archive(store,token)
        identifier=secrets.token_hex(12);folder=store/'site-install-jobs';folder.mkdir(exist_ok=True,mode=0o700)
        path=folder/(identifier+'.json')
        job={'id':identifier,'action':'install_site','status':'queued','phase':'queued','progress':0,'message':'Vérification de l’installation…','package_token':token,'started_at':now()}
        write_state(path,job)
        with (folder/(identifier+'.log')).open('wb') as log:
            process=subprocess.Popen([sys.executable,str(ROOT/'scripts/studio_bridge.py'),'run-install',identifier],cwd=ROOT,
                stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,start_new_session=True,close_fds=True)
        job['pid']=process.pid;write_state(path,job);write_state(store/'site-install-job.json',{'id':identifier})
        return safe(job)


def run(store, identifier):
    if not isinstance(identifier,str) or not TOKEN.fullmatch(identifier):raise InstallError('Installation invalide.')
    path=store/'site-install-jobs'/(identifier+'.json')
    with operation_lock(store):
        job=read(path)
        if not job or job['status']!='queued' or job.get('pid')!=os.getpid():raise InstallError('Installation non autorisée.')
    created=None
    def phase(name,progress,message):
        job.update(status='running',phase=name,progress=progress,message=message);write_state(path,job)
    try:
        phase('verifying',10,'Vérification du paquet signé…')
        archive=checked_archive(store,job['package_token']);manifest,delivery=verified(archive)
        found=existing(store,manifest,delivery)
        if found:site=found
        else:
            ready,message=runtime_requirement(manifest)
            if not ready:raise InstallError(message)
            instance=delivery_config.default_instance(delivery)
            phase('installing',35,'Installation de WordPress et restauration du contenu…')
            candidate=StarterRuntime(instance)
            require(not candidate.state.exists(),'Une copie locale existe déjà ; installation annulée.')
            target=import_package(archive,TRUST,instance)
            created=target
            site=site_config.load(target)
        phase('registering',85,'Enregistrement et ouverture du site…')
        import studio_bridge as bridge
        with operation_lock(store):
            site_registry.register(store,site.instance)
            with bridge.project_context(site):bridge.refresh(StarterRuntime(site.instance))
            site_registry.select(store,site.id)
            job.update(status='succeeded',phase='done',progress=100,finished_at=now(),result_site_id=site.id,
                message='Le site déjà installé a été ouvert sans remplacer ses contenus.' if found else 'Votre site est installé et prêt dans WordPress.')
            write_state(path,job)
        package_path(store,job['package_token']).unlink(missing_ok=True)
        package_path(store,job['package_token']).with_suffix('.json').unlink(missing_ok=True)
    except Exception as error:
        import traceback
        traceback.print_exc()
        if created and created.envfile.exists():
            try:created.compose('stop')
            except Exception:traceback.print_exc()
        job.update(status='failed',phase='failed',finished_at=now(),
            error=str(error) if isinstance(error,InstallError) else 'L’installation n’a pas abouti. Le site précédent et ses contenus sont conservés.',
            message='Installation non terminée.')
        write_state(path,job)
