#!/usr/bin/env python3
"""Narrow desktop bridge. No shell, credentials or arbitrary filesystem access from UI."""
import argparse
import base64
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import secrets
import stat
import subprocess
import sys
import time
import prepared_publication
import site_config
import site_registry
import site_install
import uuid
import traceback
import urllib.request
import zipfile

from prototype import ROOT
from starter import StarterRuntime
from starter_cloud import audit, build, MEDIA_CACHE
from starter_release import directory, write_state, lock, local_test, _publish, rollback, checked_receipt, VERSION, PublicationReverted
from cloudflare import http
import technical_update as technical
import cloud_settings as settings
import export_options
import native_runtime
import native_migrate
import site_profile
from studio_package import MAX_TOTAL

INSTANCE = site_config.DEFAULT.instance
STORE = ROOT / '.local/studio'
PROJECT = ContextVar('studio_project', default=None)
PROJECT_STORE = ContextVar('studio_project_store', default=None)

def storage(): return PROJECT_STORE.get() or STORE

@contextmanager
def project_context(site):
    location = STORE if site.id == site_config.DEFAULT.id else ROOT / '.local' / site.instance / 'studio'
    project_token = PROJECT.set(site); store_token = PROJECT_STORE.set(location)
    try: yield
    finally:
        PROJECT_STORE.reset(store_token); PROJECT.reset(project_token)

ACTIONS = {'state', 'job', 'refresh', 'prepare', 'publish', 'rollback', 'start', 'stop', 'link', 'inspect_update', 'install_update', 'undo_update', 'recover_update', 'migrate_runtime'}
WORK = {'refresh', 'prepare', 'publish', 'rollback', 'start', 'stop', 'install_update', 'undo_update', 'recover_update', 'migrate_runtime'}
CLOUD_WORK = {'cloud_refresh', 'cloud_select_zone', 'cloud_early_hints'}
ACTIONS |= CLOUD_WORK
WORK |= CLOUD_WORK
ACTIONS.add('set_html_minify')
WORK.add('set_html_minify')


def now(): return datetime.now(timezone.utc).isoformat()


def read_json(path, default=None):
    try: return json.loads(path.read_text())
    except FileNotFoundError: return default


def setup():
    storage().mkdir(parents=True, exist_ok=True, mode=0o700); storage().chmod(0o700)
    (storage() / 'jobs').mkdir(exist_ok=True, mode=0o700)


def runtime():
    selected = PROJECT.get()
    value = StarterRuntime(selected.instance if selected else INSTANCE)
    configured = site_config.initialize(value)
    if selected and configured != selected: raise ValueError('La configuration du site a changé. Actualisez Studio.')
    if not (value.state / 'import-receipt.json').is_file(): raise ValueError('Importer le projet dans Studio avant de l’ouvrir.')
    return value


def package_path(payload):
    if set(payload) != {'package_token'} or not isinstance(payload['package_token'], str) or not re.fullmatch(r'[0-9a-f]{24}', payload['package_token']):
        raise ValueError('Paquet non sélectionné.')
    return storage() / 'technical-inbox' / (payload['package_token'] + '.wpstudio')


def stage_package(stream, length):
    setup()
    if not 0 < length <= MAX_TOTAL: raise ValueError('Paquet trop volumineux ou vide.')
    inbox = storage() / 'technical-inbox'; inbox.mkdir(exist_ok=True, mode=0o700)
    token = secrets.token_hex(12); path = package_path({'package_token': token})
    try:
        with path.open('xb') as output:
            path.chmod(0o600)
            remaining = length
            while remaining:
                chunk = stream.read(min(1024 * 1024, remaining))
                if not chunk: raise ValueError('Transfert incomplet.')
                output.write(chunk); remaining -= len(chunk)
        plan = technical.inspect_update(runtime(), path)
        return {**plan, 'package_token': token}
    except Exception:
        path.unlink(missing_ok=True)
        raise


def stage_for_active(stream, length, expected=None):
    site = site_registry.active(STORE)
    if expected is None and len(site_registry.sites(STORE)) > 1: raise ValueError('Site requis pour ce paquet. Actualisez Studio.')
    if expected is not None and expected != site.id: raise ValueError('Le site actif a changé.')
    with project_context(site), job_lock():
        if site_registry.active(STORE).id != site.id: raise ValueError('Le site actif a changé.')
        return stage_package(stream, length)


def stage_file(source):
    if source.suffix.lower() != '.wpstudio': raise ValueError('Un paquet .wpstudio est requis.')
    with os.fdopen(os.open(source, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode): raise ValueError('Un fichier ordinaire est requis.')
        return stage_package(stream, info.st_size)


def safe_job(value):
    if not value: return None
    keys = {'id', 'action', 'status', 'phase', 'progress', 'message', 'started_at', 'finished_at', 'error', 'site_id'}
    return {key: item for key, item in value.items() if key in keys}


def current_job():
    pointer = read_json(storage() / 'current-job.json', {})
    identifier = pointer.get('id', '')
    if not re.fullmatch(r'[0-9a-f]{24}', identifier): return None
    value = read_json(storage() / 'jobs' / (identifier + '.json'))
    if value and value['status'] in {'queued', 'running'} and value.get('pid'):
        try: os.kill(value['pid'], 0)
        except ProcessLookupError:
            value.update(status='interrupted', error='L’opération a été interrompue. Actualisez le statut avant de réessayer.', finished_at=now())
            write_state(storage() / 'jobs' / (identifier + '.json'), value)
    return value


def last_publication_job():
    marker = read_json(storage() / 'last-publication-job.json', {})
    identifier = marker.get('id', '')
    if re.fullmatch(r'[0-9a-f]{24}', identifier):
        job = read_json(storage() / 'jobs' / (identifier + '.json'))
        if job and job.get('action') == 'publish': return safe_job(job)
    # Compatibility with attempts made before the persistent publication pointer.
    jobs = [read_json(path, {}) for path in (storage() / 'jobs').glob('*.json')]
    return safe_job(max((job for job in jobs if job.get('action') == 'publish'), key=lambda job: job.get('started_at', ''), default=None))


def history(r, deployment):
    result = []
    for path in (directory(r) / 'deployments').glob('*.json'):
        receipt = read_json(path)
        if not isinstance(receipt, dict) or not VERSION.fullmatch(receipt.get('worker_version_id', '')): continue
        release = receipt.get('release_id', '')
        if not re.fullmatch(r'starter-[0-9a-f]{20}', release): continue
        bundle = directory(r) / 'releases' / release
        proof = read_json(bundle / 'remote-verification.json', {})
        selected = receipt['worker_version_id'] == deployment.get('worker_version_id') and deployment.get('status') == 'deployed_verified'
        result.append({'version': receipt['worker_version_id'], 'release': release, 'active': selected,
            'verified': proof.get('status') == 'verified' and proof.get('release_id') == release,
            'created_at': datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
            'pages': proof.get('pages'), 'assets': proof.get('assets')})
    return sorted(result, key=lambda item: item['created_at'], reverse=True)


def last_publication(r, versions):
    marker = read_json(directory(r) / 'last-publication.json', {})
    stamp = marker.get('published_at')
    if isinstance(stamp, str) and any(item['verified'] and item['version'] == marker.get('worker_version_id') for item in versions):
        try:
            if datetime.fromisoformat(stamp).utcoffset() is not None:
                return {'published_at': stamp, 'version': marker['worker_version_id']}
        except ValueError:
            pass
    # Older publications predate explicit timestamps. Their immutable receipt
    # creation times survive status refreshes and selecting an older version.
    latest = max((item for item in versions if item['verified']), key=lambda item: item['created_at'], default=None)
    return {'published_at': latest['created_at'], 'version': latest['version']} if latest else None


def online_status(deployment, cached, job):
    online = cached.get('online', {'status': 'unknown'})
    if cached.get('active_version') != deployment.get('worker_version_id'):
        online = {'status': 'unknown'}
    status = deployment.get('status')
    if status == 'deployed_verified':
        return {'status': 'unknown'} if online.get('status') == 'recovery_required' else online
    active_operation = job and job.get('status') in {'queued', 'running'} and job.get('action') in {'publish', 'rollback'}
    if active_operation and status in {'deployment_in_progress', 'deployed_pending_verification', 'rollback_pending_verification'}:
        return {'status': 'publishing' if status != 'rollback_pending_verification' else 'restoring'}
    return {'status': 'recovery_required'}


def state():
    r = runtime(); site = site_config.load(r); deployment = read_json(directory(r) / 'deployment.json', {})
    cached = read_json(storage() / 'snapshot.json', {})
    local = cached.get('local', {'status': 'unknown', 'revision': None, 'checked_at': None})
    data = read_json(directory(r) / 'releases' / deployment.get('release_id', 'absent') / 'release-data.json', {})
    published_revision = data.get('source_revision')
    modified = None if local.get('status') != 'running' or not local.get('revision') else local['revision'] != published_revision
    installation = site_install.current(STORE)
    job = installation if installation and installation['status'] in {'queued','running'} else current_job()
    online = {'status': 'managed_pending_connection'} if site.managed else online_status(deployment, cached, job)
    prepared = read_json(storage() / 'prepared.json')
    options = export_options.read(r)
    if prepared: prepared = {**prepared, 'current': prepared['source_revision'] == local.get('revision')
        and prepared.get('export_options', export_options.DEFAULTS) == options and local.get('status') == 'running'}
    versions = [] if site.managed else history(r, deployment)
    projects, environments = site_registry.navigation(STORE, site) if PROJECT.get() else ([], [])
    return {'sites': projects,
        'project': {'technical_updates_available': site_profile.load(r) is None, 'mode': 'managed' if site.managed else 'developer', 'publication_available': not site.managed, 'environment': site.environment, 'environments': environments, 'id': site.id, 'name': site.name, 'subtitle': site.subtitle, 'local_url': r.url, 'admin_url': r.url + '/wp-admin/', 'public_url': site.public_origin},
        'runtime_migration': {**native_migrate.status(r), 'available': native_runtime.bundle_ready(), 'engine': getattr(r, 'engine', 'docker')},
        'local': {**local, 'modified': modified}, 'online': {**online, 'version': deployment.get('worker_version_id'),
            'verified': not site.managed and deployment.get('status') == 'deployed_verified', 'release': deployment.get('release_id'),
            'pages': data.get('pages') and len(data['pages']) - 2, 'assets': len(data.get('files', {})), 'media': len(data.get('media', {}))},
        'prepared': prepared, 'history': versions, 'last_publication': None if site.managed else last_publication(r, versions), 'technical': technical.status(r),
        'cloudflare': {**settings.cached(r), 'dashboard_url': settings.dashboard(r),
            'asset_cache_published': bool(data.get('asset_version')),
            'media_cache_published': data.get('media_cache') == MEDIA_CACHE,
            'export_options': options, 'published_minify_html': data.get('export_options', {}).get('minify_html', False),
            'preloads_published': any(page.get('preload_links') for page in data.get('pages', {}).values())},
        'installation_job': site_install.safe(installation), 'job': site_install.safe(job) if job and job.get('action') == 'install_site' else safe_job(job), 'last_publication_job': last_publication_job(), 'checked_at': cached.get('checked_at')}


def refresh(r):
    site = site_config.load(r)
    snapshot = {'checked_at': now(), 'local': {'status': 'unavailable', 'checked_at': now()}, 'online': {'status': 'unknown'}}
    deployment = read_json(directory(r) / 'deployment.json', {})
    snapshot['active_version'] = deployment.get('worker_version_id')
    try:
        result = r.compose('ps', '--services', '--status', 'running', capture=True)
        running = set(result.stdout.split())
        if {'database', 'wordpress'} <= running:
            report = r.report(); entities = report['content']['entities']
            snapshot['local'] = {'status': 'running', 'revision': report['content_revision'], 'checked_at': now(),
                'pages': sum(item['type'] == 'page' and item['status'] == 'publish' for item in entities),
                'news': sum(item['type'] == 'news' and item['status'] == 'publish' for item in entities),
                'unpublished': sum(item['status'] in {'draft', 'private'} for item in entities),
                'media': sum(item['type'] == 'attachment' for item in entities)}
        else: snapshot['local']['status'] = 'stopped' if not running else 'partial'
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        snapshot['local']['status'] = 'unavailable'
    if site.managed:
        snapshot['online'] = {'status': 'managed_pending_connection'}
        write_state(storage() / 'snapshot.json', snapshot)
        return snapshot
    try:
        code, _, headers = http(site.public_origin + '/', method='HEAD')
        snapshot['online'] = {'status': 'live' if code == 200 and headers.get('X-Studio-Release') == deployment.get('release_id') else 'unconfirmed'}
    except OSError: snapshot['online']['status'] = 'offline'
    write_state(storage() / 'snapshot.json', snapshot)
    return snapshot


@contextmanager
def job_lock():
    setup(); descriptor = os.open(STORE / 'jobs.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX)
        yield
    finally: os.close(descriptor)


def launch(action, payload):
    r = runtime()
    if site_config.load(r).managed and action in CLOUD_WORK | {'publish', 'prepare', 'rollback', 'set_html_minify'}:
        raise ValueError('Cette opération doit être autorisée par le service agence.')
    if native_migrate.status(r)['recovery_required'] and action not in {'refresh', 'migrate_runtime'}:
        raise ValueError('Rétablissez d’abord la migration WordPress interrompue.')
    if action == 'migrate_runtime' and not native_runtime.bundle_ready(): raise ValueError('Le moteur WordPress intégré est absent ou incompatible.')
    if site_profile.load(r) and action in {'inspect_update','install_update','undo_update','recover_update','migrate_runtime'}:
        raise ValueError('Ce type de mise à jour nécessite un paquet compatible avec ce site.')
    recovery = technical.status(r)['recovery_required']
    if recovery and action not in {'refresh', 'recover_update', 'cloud_refresh'}: raise ValueError('Rétablissez d’abord l’installation interrompue.')
    if action == 'set_html_minify':
        if set(payload) != {'enabled'} or type(payload['enabled']) is not bool: raise ValueError('Option non autorisée.')
    elif action in {'cloud_select_zone', 'cloud_early_hints'}:
        keys = {'zone_id'} if action == 'cloud_select_zone' else {'zone_id', 'enabled', 'expected'}
        if set(payload) != keys or not isinstance(payload.get('zone_id'), str) or not settings.ZONE_ID.fullmatch(payload['zone_id']):
            raise ValueError('Zone non autorisée.')
        if action == 'cloud_early_hints' and (type(payload['enabled']) is not bool or payload['expected'] not in {'on', 'off'}):
            raise ValueError('Réglage non autorisé.')
    elif action == 'install_update':
        technical.inspect_update(r, package_path(payload))
    elif action == 'rollback':
        if set(payload) != {'version'}: raise ValueError('Paramètres non pris en charge.')
        target = payload.get('version')
        options = history(r, read_json(directory(r) / 'deployment.json', {}))
        if not VERSION.fullmatch(target or '') or not any(item['version'] == target and item['verified'] and not item['active'] for item in options):
            raise ValueError('Cette version ne peut pas être restaurée.')
    elif payload: raise ValueError('Paramètres non pris en charge.')
    with job_lock():
        selected = PROJECT.get()
        if selected and site_registry.active(STORE).id != selected.id: raise ValueError('Le site actif a changé. Actualisez Studio.')
        if site_install.active(STORE): raise ValueError('Une installation de site est en cours.')
        previous = current_job()
        if previous and previous['status'] in {'queued', 'running'}: raise ValueError('Une opération est déjà en cours.')
        identifier = secrets.token_hex(12); path = storage() / 'jobs' / (identifier + '.json')
        job = {'id': identifier, 'action': action, 'payload': payload, 'status': 'queued', 'phase': 'queued',
               'progress': 0, 'message': 'En attente…', 'started_at': now(),
               'site_id': selected.id if selected else site_config.load(r).id, 'instance': r.state.name}
        write_state(path, job)
        with (storage() / 'jobs' / (identifier + '.log')).open('wb') as log:
            command = [sys.executable, str(Path(__file__).resolve()), 'run-job', identifier]
            if selected: command += ['--site-id', selected.id]
            process = subprocess.Popen(command, cwd=ROOT,
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True, close_fds=True)
        job['pid'] = process.pid; write_state(path, job)
        write_state(storage() / 'current-job.json', {'id': identifier})
        if action == 'publish': write_state(storage() / 'last-publication-job.json', {'id': identifier})
        return safe_job(job)


def run_job(identifier):
    if not re.fullmatch(r'[0-9a-f]{24}', identifier): raise ValueError('Opération invalide.')
    setup(); path = storage() / 'jobs' / (identifier + '.json')
    # Wait until launch has durably saved the child PID.
    with job_lock(): job = read_json(path)
    if not job or job['status'] != 'queued' or job.get('pid') != os.getpid(): raise ValueError('Opération non autorisée.')
    selected = PROJECT.get()
    if selected and (job.get('site_id') != selected.id or job.get('instance') != selected.instance):
        raise ValueError('Opération rattachée à un autre site.')
    r = runtime()
    phase_started = time.monotonic()
    def finish_phase():
        nonlocal phase_started
        elapsed = time.monotonic() - phase_started
        name = job.get('phase', 'queued')
        job.setdefault('timings', {})[name] = round(job.get('timings', {}).get(name, 0) + elapsed, 3)
        phase_started = time.monotonic()
    def phase(name, progress, message):
        finish_phase()
        job.update(status='running', phase=name, progress=progress, message=message); write_state(path, job)
    try:
        action = job['action']
        if action == 'refresh':
            phase('checking', 30, 'Vérification de la copie locale et du site en ligne…'); refresh(r)
        elif action == 'migrate_runtime':
            with lock(r): r = native_migrate.migrate(r, phase)
            (storage() / 'prepared.json').unlink(missing_ok=True)
            refresh(r)
        elif action == 'set_html_minify':
            phase('options', 40, 'Enregistrement de l’option pour les prochains exports…')
            with lock(r):
                export_options.save(r, job['payload']['enabled'])
                (storage() / 'prepared.json').unlink(missing_ok=True)
        elif action in CLOUD_WORK:
            phase('cloudflare', 25, 'Vérification des réglages Cloudflare…')
            with lock(r):
                if action == 'cloud_refresh': settings.refresh(r)
                elif action == 'cloud_select_zone': settings.select_zone(r, job['payload']['zone_id'])
                else:
                    phase('cloudflare', 55, 'Application et vérification d’Early Hints…')
                    p = job['payload']; settings.early_hints(r, p['zone_id'], p['enabled'], p['expected'])
        elif action in {'start', 'stop'}:
            phase('runtime', 25, 'Démarrage de WordPress…' if action == 'start' else 'Arrêt de la copie locale…')
            with lock(r):
                if action == 'start': r.start_services()
                else: r.compose('stop', 'wordpress', 'database')
            phase('checking', 90, 'Actualisation du statut…'); refresh(r)
        elif action in {'prepare', 'publish'}:
            with lock(r):
                phase('building', 12, 'Vérification des changements locaux…')
                fingerprint = prepared_publication.inputs(r)
                cached = prepared_publication.reusable(r, read_json(storage() / 'prepared.json'), fingerprint)
                if cached:
                    bundle, data = cached
                    phase('testing', 42, 'Préparation déjà vérifiée réutilisée…')
                else:
                    bundle = build(r)
                    phase('testing', 42, 'Vérification des fichiers et test du site…'); local_test(r, bundle)
                    data = audit(bundle)
                if prepared_publication.inputs(r) != fingerprint:
                    raise ValueError('Les sources ont changé pendant la préparation. Relancez la publication.')
                write_state(storage() / 'prepared.json', {'release': data['release_id'], 'source_revision': data['source_revision'],
                    'export_options': data.get('export_options', export_options.DEFAULTS), 'input_fingerprint': fingerprint,
                    'created_at': now(), 'pages': len(data['pages']) - 2, 'media': len(data['media']), 'assets': len(data['files'])})
                if action == 'publish':
                    phase('publishing', 74, 'Publication sur Cloudflare et validation distante…')
                    publication = _publish(r, bundle)
                    if publication.get('unchanged'):
                        job['unchanged'] = True
            phase('checking', 96, 'Actualisation du statut…'); refresh(r)
        elif action == 'rollback':
            phase('restoring', 30, 'Restauration et vérification de la version…')
            rollback(r, job['payload']['version']); phase('checking', 95, 'Actualisation du statut…'); refresh(r)
        elif action in {'install_update', 'undo_update', 'recover_update'}:
            if action == 'install_update': technical.apply_update(r, package_path(job['payload']), progress=phase)
            elif action == 'undo_update': technical.rollback_update(r, progress=phase)
            else: technical.recover(r, progress=phase)
            (storage() / 'prepared.json').unlink(missing_ok=True)
            phase('checking', 100, 'Actualisation de WordPress…'); refresh(r)
        else: raise ValueError('Action inconnue.')
        messages = {'refresh': 'Statut actualisé.', 'prepare': 'La publication est prête et vérifiée.', 'publish': 'Votre site est publié et vérifié.',
                    'rollback': 'La version a été restaurée et vérifiée.', 'start': 'La copie locale est disponible.', 'stop': 'La copie locale est arrêtée.',
                    'install_update': 'Évolution installée localement. Prévisualisez puis publiez votre site.',
                    'undo_update': 'Le code précédent est rétabli. Vos saisies récentes sont conservées.',
                    'recover_update': 'La copie locale est rétablie.', 'cloud_refresh': 'Réglages Cloudflare actualisés.',
                    'cloud_select_zone': 'Zone Cloudflare sélectionnée. Le domaine de publication reste inchangé.',
                    'cloud_early_hints': 'Le réglage Early Hints est confirmé par Cloudflare.',
                    'migrate_runtime': ('WordPress fonctionne désormais sans Docker. Vos contenus et comptes sont conservés.' if getattr(r, 'engine', 'docker') == 'native' else 'La copie WordPress précédente est rétablie. Vos contenus sont conservés.'),
                    'set_html_minify': 'Option enregistrée pour la prochaine publication.'}
        if job.get('unchanged'): messages['publish'] = 'Votre site est déjà à jour. Aucun redéploiement nécessaire.'
        finish_phase()
        job.update(status='succeeded', phase='done', progress=100, message=messages[action], finished_at=now()); write_state(path, job)
    except Exception as error:
        finish_phase()
        traceback.print_exc()
        try:
            if job['action'] not in CLOUD_WORK | {'set_html_minify'}: refresh(r)
        except Exception: traceback.print_exc()
        job.update(status='failed', phase='failed', message='L’opération n’a pas abouti.',
            error=str(error) if isinstance(error, (settings.SettingsError, PublicationReverted, native_migrate.MigrationError)) else 'Consultez le statut du site, puis réessayez. Le diagnostic reste disponible sur ce poste.', finished_at=now())
        write_state(path, job)


def _request(action, payload=None):
    setup()
    if payload is None: payload = {}
    if action not in ACTIONS or not isinstance(payload, dict): raise ValueError('Requête non prise en charge.')
    if action == 'state':
        if payload: raise ValueError('Paramètres non pris en charge.')
        return state()
    if action == 'job':
        if payload: raise ValueError('Paramètres non pris en charge.')
        return safe_job(current_job())
    if action == 'link':
        if set(payload) != {'target'} or payload['target'] not in {'admin', 'local', 'public', 'cloudflare'}: raise ValueError('Destination non autorisée.')
        r = runtime(); site = site_config.load(r)
        if site.managed and payload['target'] == 'cloudflare': raise ValueError('Réglages réservés à l’agence.')
        return {'url': {'admin': r.url + '/wp-admin/', 'local': r.url, 'public': site.public_origin, 'cloudflare': settings.dashboard(r)}[payload['target']],
                'public_origin': site.public_origin, 'cloudflare_account_id': site.account_id, 'site_id': site.id, 'instance': site.instance,
                'wordpress_profile': ('73a71000000040008000000000000003' if site.id == site_config.DEFAULT.id else uuid.uuid5(uuid.NAMESPACE_URL, 'wp-static-studio:' + site.id).hex)}
    if action == 'inspect_update': return technical.inspect_update(runtime(), package_path(payload))
    if action in WORK: return launch(action, payload)
    raise ValueError('Requête non prise en charge.')


def empty_state():
    installation=site_install.current(STORE)
    return {'sites':[], 'project':{'id':None,'name':'Aucun site','subtitle':'','mode':'empty','publication_available':False,
        'local_url':'#','admin_url':'#','public_url':'#','environments':[]},'local':{'status':'stopped','revision':None},
        'online':{'status':'unknown','verified':False},'history':[],'last_publication':None,'last_publication_job':None,
        'technical':{'recovery_required':False,'can_rollback':False},'prepared':None,'checked_at':None,
        'cloudflare':{'export_options':dict(export_options.DEFAULTS)},'installation_job':site_install.safe(installation),
        'job':site_install.safe(installation) if installation and installation['status'] in {'queued','running'} else None}


def request(action, payload=None):
    if payload is None: payload = {}
    if action not in ACTIONS | {'select_site','install_site','discard_site_import'} or not isinstance(payload, dict): raise ValueError('Requête non prise en charge.')
    payload = dict(payload); expected = payload.pop('site_id', None)
    if action in {'install_site','discard_site_import'}:
        if set(payload) != {'package_token'}: raise ValueError('Paquet initial non sélectionné.')
        if expected is not None and site_install.has_sites(STORE) and site_registry.active(STORE).id != expected:
            raise ValueError('Le site actif a changé. Actualisez Studio.')
        return site_install.launch(STORE,payload['package_token']) if action == 'install_site' else site_install.discard(STORE,payload['package_token'])
    if not site_install.has_sites(STORE) and action in {'state','job'}:
        if payload: raise ValueError('Paramètres non pris en charge.')
        if action == 'job': return site_install.safe(site_install.current(STORE))
        return empty_state()
    site = site_registry.active(STORE)
    if action in WORK - {'refresh', 'cloud_refresh'} and expected is None: raise ValueError('Site requis pour cette action. Actualisez Studio.')
    if expected is not None and expected != site.id: raise ValueError('Le site actif a changé. Actualisez Studio.')
    with project_context(site):
        if action == 'select_site':
            if set(payload) != {'id'} or not isinstance(payload['id'], str): raise ValueError('Site non autorisé.')
            with job_lock():
                if site_registry.active(STORE).id != site.id: raise ValueError('Le site actif a changé.')
                if site_install.active(STORE): raise ValueError('Attendez la fin de l’installation avant de changer de site.')
                job = current_job()
                if job and job['status'] in {'queued', 'running'}: raise ValueError('Attendez la fin de l’opération avant de changer de site.')
                target = site_registry.get(STORE, payload['id'])
                site_registry.select(STORE, target.id)
            return {'site_id': target.id}
        return _request(action, payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['request', 'run-job', 'stage-package', 'stage-site-package', 'run-install'])
    parser.add_argument('argument')
    parser.add_argument('--payload', default='e30=')
    parser.add_argument('--site-id')
    args = parser.parse_args()
    if args.mode == 'run-install': site_install.run(STORE,args.argument); return
    if args.mode == 'run-job':
        if args.site_id:
            with project_context(site_registry.get(STORE, args.site_id)): run_job(args.argument)
        else: run_job(args.argument)
        return
    try:
        if args.mode == 'stage-site-package':
            value=site_install.stage_file(STORE,Path(args.argument))
            print(json.dumps({'ok':True,'data':value},ensure_ascii=False));return
        if args.mode == 'stage-package':
            site = site_registry.active(STORE)
            if not args.site_id and len(site_registry.sites(STORE)) > 1: raise ValueError('Site requis pour ce paquet.')
            if args.site_id and args.site_id != site.id: raise ValueError('Le site actif a changé.')
            with project_context(site), job_lock():
                if site_registry.active(STORE).id != site.id: raise ValueError('Le site actif a changé.')
                value = stage_file(Path(args.argument))
            print(json.dumps({'ok': True, 'data': value}, ensure_ascii=False)); return
        payload = json.loads(base64.b64decode(args.payload, validate=True))
        if args.site_id and isinstance(payload, dict): payload.setdefault('site_id', args.site_id)
        value = request(args.argument, payload)
        print(json.dumps({'ok': True, 'data': value}, ensure_ascii=False))
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError, zipfile.BadZipFile, KeyError, TypeError) as error:
        message = str(error) if isinstance(error,site_install.InstallError) else 'Ce paquet n’est pas une évolution compatible et signée pour ce site.' if args.mode == 'stage-package' else 'Cette action est indisponible. Actualisez le statut ou consultez le diagnostic local.'
        print(json.dumps({'ok': False, 'error': message}, ensure_ascii=False))
        sys.exit(1)


if __name__ == '__main__': main()
