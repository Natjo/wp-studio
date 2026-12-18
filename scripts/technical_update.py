#!/usr/bin/env python3
"""Signed code-only updates of the imported starter, with staging and data-preserving rollback."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone

from prototype import ROOT
from starter import StarterRuntime, LOCK, THEME
from starter_release import lock, write_state
from static_build import digest, json_bytes, require, fetch
from studio_package import verify_package, technical_allowed, signing_keys, private_file, dump, restore, account_fingerprint, copy_content

TRUST = ROOT / '.local/package-keys/agency-test.public.pem'
ROOTS = ['themes/' + THEME] + ['plugins/' + name for name in LOCK['plugins']]
ACTIVE_PLUGINS = {'advanced-custom-fields-pro/acf.php', 'classic-editor/classic-editor.php',
                  'wp-static/wp-static.php', 'wp-webp/wp-webp.php'}
PREFIX = 'wordpress/wp-content/'


def now(): return datetime.now(timezone.utc).isoformat()
def folder(runtime): return runtime.state / 'technical-updates'
def load(path, default=None):
    try: return json.loads(path.read_text())
    except FileNotFoundError: return default


def code_index(content):
    result = {}
    for root in ROOTS:
        base = content / root
        require(base.is_dir() and not base.is_symlink(), 'Dépendance technique absente : ' + root)
        for path in sorted(base.rglob('*')):
            require(not path.is_symlink(), 'Lien symbolique technique interdit.')
            if not path.is_file(): continue
            name = PREFIX + path.relative_to(content).as_posix()
            require(technical_allowed(name), 'Fichier hors contrat technique : ' + name)
            result[name] = {'sha256': digest(path.read_bytes()), 'size': path.stat().st_size}
    return result


def revision(index): return digest(json_bytes(index))


def copy_code(source, destination):
    destination.mkdir(parents=True, exist_ok=True)
    code_index(source)
    for root in ROOTS:
        target = destination / root; target.parent.mkdir(parents=True, exist_ok=True)
        require(not target.exists(), 'Copie technique déjà présente.')
        shutil.copytree(source / root, target)


def export_update(base_package, source_content, version, trusted_key=TRUST):
    require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,79}', version), 'Version technique invalide.')
    signing, public = signing_keys()
    require(public.read_bytes() == trusted_key.read_bytes(), 'La clé de signature ne correspond pas à la confiance du projet.')
    output = ROOT / '.local/packages'; output.mkdir(exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=output) as temp:
        stage = Path(temp); base = stage / 'base'; base.mkdir()
        # The discriminator is read only to choose the verifier; it never grants trust.
        with zipfile.ZipFile(base_package) as archive:
            require(archive.getinfo('manifest.json').file_size < 8 * 1024 * 1024, 'Manifeste trop volumineux.')
            kind = json.loads(archive.read('manifest.json')).get('package_type')
        require(kind in {'full', 'technical'}, 'Paquet de base inconnu.')
        before = verify_package(base_package, trusted_key, base, expected_type=kind)
        base_index = code_index(base / PREFIX)
        tree = stage / 'new'; tree.mkdir()
        copy_code(Path(source_content), tree / PREFIX)
        files = code_index(tree / PREFIX)
        require(files != base_index, 'Aucune évolution technique.')
        manifest = {'format_version': 1, 'package_type': 'technical', 'package_id': str(uuid.uuid4()),
            'project_id': before['project_id'], 'technical_version': version,
            'base_technical_version': before['technical_version'], 'base_technical_revision': revision(base_index),
            'technical_revision': revision(files), 'base_git_commit': LOCK['commit'], 'runtime_format': LOCK['runtime_format'],
            'versions': before['versions'], 'migration_policy': 'preserve-editorial-v1',
            'signing_key_sha256': digest(public.read_bytes()), 'files': files}
        (tree / 'manifest.json').write_bytes(json_bytes(manifest))
        subprocess.run(['openssl', 'dgst', '-sha256', '-sign', str(signing), '-out', str(tree / 'manifest.sig'), str(tree / 'manifest.json')],
                       check=True, capture_output=True)
        candidate = stage / 'update.tmp'
        with private_file(candidate) as stream, zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(tree.rglob('*')):
                if path.is_file(): archive.write(path, path.relative_to(tree).as_posix())
        check = stage / 'verified'; check.mkdir()
        verify_package(candidate, trusted_key, check, expected_type='technical')
        target = output / (manifest['package_id'] + '.wpstudio'); os.link(candidate, target)
        print('Mise à jour signée : ' + str(target), flush=True)
        return target


def check_target(runtime, manifest, trusted_key):
    imported = load(runtime.state / 'import-receipt.json', {})
    require(imported.get('signature_verified') and imported.get('project_id') == manifest['project_id'], 'Ce paquet ne correspond pas au projet importé.')
    require(imported.get('trusted_key_sha256') == digest(trusted_key.read_bytes()), 'Éditeur différent de celui approuvé pour ce projet.')
    require(revision(code_index(runtime.content)) == manifest['base_technical_revision'],
            'La version de départ diffère, ou des fichiers techniques locaux ont été modifiés.')


def status(runtime):
    journal = load(folder(runtime) / 'pending.json')
    current = load(folder(runtime) / 'current.json', {})
    recovery = bool(journal and journal.get('state') not in {'applied', 'rolled_back', 'recovered', 'aborted'})
    return {'version': current.get('version'), 'can_rollback': bool(current.get('rollback_to')) and not recovery,
            'recovery_required': recovery, 'last_update': current.get('installed_at')}


def inspect_update(runtime, archive, trusted_key=TRUST):
    with tempfile.TemporaryDirectory() as temp:
        manifest = verify_package(archive, trusted_key, Path(temp), expected_type='technical')
        check_target(runtime, manifest, trusted_key)
        require(not status(runtime)['recovery_required'], 'Une mise à jour interrompue doit être rétablie avant de continuer.')
        old = code_index(runtime.content); new = manifest['files']
        return {'package_id': manifest['package_id'], 'version': manifest['technical_version'],
            'base_version': manifest['base_technical_version'], 'changed_files': sum(old.get(name) != item for name, item in new.items()),
            'removed_files': len(set(old) - set(new)), 'project_id': manifest['project_id']}


def media_index(runtime):
    return runtime.report()['content']['media_files']


def check_runtime_scope(report):
    options = report['content']['options']
    require(options.get('stylesheet') == THEME and options.get('template') == THEME
            and set(options.get('active_plugins', [])) == ACTIVE_PLUGINS,
            'Le thème actif ou les plugins ne correspondent plus au périmètre validé du starter.')


def tree_index(root):
    result = {}
    for path in sorted(root.rglob('*')):
        require(not path.is_symlink(), 'Lien symbolique de sauvegarde interdit.')
        if path.is_file(): result[path.relative_to(root).as_posix()] = digest(path.read_bytes())
    return result


def swap_code(source, target, scratch):
    """The web service is stopped; parent wp-content mount is never replaced."""
    scratch.mkdir(parents=True, exist_ok=True)
    for number, root in enumerate(ROOTS):
        old = target / root; prepared = scratch / ('new-' + str(number)); displaced = scratch / ('old-' + str(number))
        shutil.copytree(source / root, prepared)
        require(old.is_dir() and not old.is_symlink(), 'Dépendance cible absente.')
        os.rename(old, displaced)
        os.rename(prepared, old)


def check_backup(backup, meta):
    require(digest((backup / 'database.sql').read_bytes()) == meta['sql_hash'], 'Sauvegarde SQL modifiée.')
    require(tree_index(backup / 'wp-content') == meta['content_files'], 'Sauvegarde de fichiers modifiée.')


def restore_snapshot(runtime, backup):
    meta = load(backup / 'snapshot.json'); check_backup(backup, meta)
    runtime.compose('stop', 'wordpress')
    for path in runtime.content.iterdir():
        require(not path.is_symlink(), 'Lien inattendu dans la cible.')
        if path.is_dir(): shutil.rmtree(path)
        else: path.unlink()
    shutil.copytree(backup / 'wp-content', runtime.content, dirs_exist_ok=True)
    restore(runtime, backup / 'database.sql')
    require(runtime.report()['content_revision'] == meta['content_revision'] and account_fingerprint(runtime) == meta['accounts'], 'Restauration locale non confirmée.')
    current = folder(runtime) / 'current.json'
    if meta['previous_registry'] is not None: write_state(current, meta['previous_registry'])
    else: current.unlink(missing_ok=True)
    return meta


def preflight(runtime, candidate, backup, before, progress):
    clone_name = 'starter-check-' + secrets.token_hex(4)
    clone = StarterRuntime(clone_name, engine='native') if getattr(runtime, 'engine', 'docker') == 'native' else StarterRuntime(clone_name)
    require(not clone.state.exists(), 'Collision de prévisualisation.')
    try:
        copy_content(backup / 'wp-content', clone.content)
        for root in ROOTS: shutil.rmtree(clone.content / root)
        copy_code(candidate, clone.content)
        clone.initialize(); clone.start_services()
        restore(clone, backup / 'database.sql')
        clone.wp('search-replace', runtime.url, clone.url, '--all-tables-with-prefix', '--skip-columns=guid', '--precise', '--quiet', '--skip-plugins', '--skip-themes')
        clone.wp('rewrite', 'flush', '--hard')
        require(clone.report()['content_revision'] == before['content_revision'], 'Le candidat modifie les contenus dans la copie de contrôle.')
        # Visit every public page/news before accepting the new code.
        rows = before['content']['entities']
        for item in rows:
            if item['status'] != 'publish' or item['type'] not in {'page', 'news'}: continue
            route = '/' if item['id'] == int(before['content']['options']['page_on_front']) else ('/news/' if item['type'] == 'news' else '/') + item['slug'] + '/'
            _, kind = fetch(clone.url + route)
            require(kind == 'text/html', 'Rendu non HTML dans la copie de contrôle.')
        require(clone.report()['content_revision'] == before['content_revision'], 'Le rendu candidat a altéré les contenus.')
        progress('staged', 60, 'La nouvelle version fonctionne sur la copie de contrôle.')
    finally:
        if clone.envfile.exists(): clone.compose('down', '--volumes', '--remove-orphans')
        if clone.state.exists(): shutil.rmtree(clone.state)


def transaction(runtime, candidate, version, expected_base, progress, rollback_to=None):
    root = folder(runtime); root.mkdir(parents=True, exist_ok=True, mode=0o700)
    identifier = secrets.token_hex(12); backup = root / 'backups' / identifier; backup.mkdir(parents=True, mode=0o700)
    running = runtime.compose('ps', '--services', '--status', 'running', capture=True).stdout.split()
    require(set(running) <= {'wordpress', 'database'} and 'database' in running, 'La base locale doit être disponible.')
    journal = {'id': identifier, 'state': 'backing_up', 'running': running, 'snapshot_complete': False, 'mutation_started': False}
    pending = root / 'pending.json'; write_state(pending, journal)
    try:
        runtime.compose('stop', 'wordpress')
        require(revision(code_index(runtime.content)) == expected_base, 'Le code local a changé avant la mise à jour.')
        before = runtime.report(); accounts = account_fingerprint(runtime)
        check_runtime_scope(before)
        progress('backup', 20, 'Sauvegarde des contenus, médias, comptes et fichiers…')
        dump(runtime, backup / 'database.sql')
        shutil.copytree(runtime.content, backup / 'wp-content')
        require(revision(code_index(backup / 'wp-content')) == expected_base, 'Le code a changé pendant la sauvegarde.')
        meta = {'content_revision': before['content_revision'], 'accounts': accounts, 'media_files': before['content']['media_files'],
            'technical_revision': expected_base, 'previous_registry': load(root / 'current.json'),
            'sql_hash': digest((backup / 'database.sql').read_bytes()), 'content_files': tree_index(backup / 'wp-content')}
        write_state(backup / 'snapshot.json', meta)
        journal['snapshot_complete'] = True; write_state(pending, journal)
        progress('preflight', 35, 'Contrôle sur une copie WordPress isolée…')
        preflight(runtime, candidate, backup, before, progress)
        require(runtime.report()['content_revision'] == before['content_revision'] and account_fingerprint(runtime) == accounts
                and revision(code_index(runtime.content)) == expected_base, 'Le site a changé pendant le contrôle ; installation refusée.')
        journal.update(state='installing', mutation_started=True); write_state(pending, journal)
        progress('installing', 72, 'Installation de la nouvelle version technique…')
        swap_code(candidate, runtime.content, backup / 'swap')
        require(runtime.report()['content_revision'] == before['content_revision'], 'Les contenus ont changé après installation.')
        require(account_fingerprint(runtime) == accounts, 'Les comptes ont changé après installation.')
        require(revision(code_index(runtime.content)) == revision(code_index(candidate)), 'Les fichiers installés ne correspondent pas au paquet.')
        if 'wordpress' in running:
            runtime.compose('start', '--wait', '--wait-timeout', '120', 'wordpress')
            _, kind = fetch(runtime.url + '/')
            require(kind == 'text/html', 'Rendu local non confirmé.')
        require(runtime.report()['content_revision'] == before['content_revision'] and account_fingerprint(runtime) == accounts,
                'La validation finale a modifié les données locales.')
        current = {'version': version, 'technical_revision': revision(code_index(candidate)), 'installed_at': now(),
                   'rollback_to': rollback_to or identifier, 'transaction': identifier}
        write_state(root / 'current.json', current)
        journal['state'] = 'applied'; write_state(pending, journal)
        result = {'passed': True, 'version': version, 'transaction': identifier, 'backup': identifier,
            'content_preserved': True, 'media_preserved': True, 'accounts_preserved': True, 'local_only': True}
        write_state(root / 'receipts' / (identifier + '.json'), result)
        progress('complete', 100, 'Mise à jour installée localement. Prévisualisez puis publiez lorsque vous êtes prêt.')
        return result
    except BaseException:
        try:
            if journal['mutation_started']:
                journal['state'] = 'restoring'; write_state(pending, journal)
                restore_snapshot(runtime, backup)
            journal['state'] = 'aborted'; write_state(pending, journal)
        except BaseException:
            journal['state'] = 'recovery_required'; write_state(pending, journal)
            raise RuntimeError('Restauration locale non confirmée. Utiliser technical_update.py recover avant de continuer.')
        raise
    finally:
        if journal.get('state') != 'recovery_required' and 'wordpress' in running:
            try: runtime.compose('start', '--wait', '--wait-timeout', '120', 'wordpress')
            except BaseException:
                journal['state'] = 'recovery_required'; write_state(pending, journal)
                raise RuntimeError('Le redémarrage local doit être rétabli avec technical_update.py recover.')


def apply_update(runtime, archive, trusted_key=TRUST, progress=lambda *args: None):
    with lock(runtime), tempfile.TemporaryDirectory(dir=runtime.state) as temp:
        require(not status(runtime)['recovery_required'], 'Une restauration technique est nécessaire.')
        manifest = verify_package(archive, trusted_key, Path(temp), expected_type='technical')
        check_target(runtime, manifest, trusted_key)
        require(runtime.report()['project_id'] == manifest['project_id'], 'Identité WordPress différente.')
        return transaction(runtime, Path(temp) / PREFIX, manifest['technical_version'], manifest['base_technical_revision'], progress)


def rollback_update(runtime, progress=lambda *args: None):
    with lock(runtime):
        require(not status(runtime)['recovery_required'], 'Rétablir la transaction interrompue avant de revenir en arrière.')
        current = load(folder(runtime) / 'current.json', {})
        identifier = current.get('rollback_to', '')
        require(re.fullmatch(r'[0-9a-f]{24}', identifier), 'Aucune mise à jour annulable.')
        backup = folder(runtime) / 'backups' / identifier; meta = load(backup / 'snapshot.json'); check_backup(backup, meta)
        expected = current['technical_revision']
        require(revision(code_index(runtime.content)) == expected, 'Le code local a changé depuis la mise à jour.')
        old_version = (meta['previous_registry'] or {}).get('version', 'starter-' + LOCK['commit'][:12])
        # Restore code only against today's DB. Current edits/media/accounts are backed
        # up and checked again; the old database is never imported for this user action.
        return transaction(runtime, backup / 'wp-content', old_version, expected, progress)


def recover(runtime, progress=lambda *args: None):
    with lock(runtime):
        journal = load(folder(runtime) / 'pending.json')
        require(journal and status(runtime)['recovery_required'], 'Aucune transaction à rétablir.')
        require(re.fullmatch(r'[0-9a-f]{24}', journal.get('id', '')), 'Journal invalide.')
        progress('restoring', 30, 'Restauration de la sauvegarde locale…')
        # A host/Docker restart may also have stopped the DB. Never start the
        # candidate web service before restoring a partially installed snapshot.
        runtime.compose('up', '--detach', '--wait', '--wait-timeout', '120', 'database')
        if journal.get('mutation_started'): restore_snapshot(runtime, folder(runtime) / 'backups' / journal['id'])
        if 'wordpress' in journal['running']: runtime.compose('start', '--wait', '--wait-timeout', '120', 'wordpress')
        journal['state'] = 'recovered'; write_state(folder(runtime) / 'pending.json', journal)
        return {'passed': True, 'recovered': True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['export', 'inspect', 'apply', 'rollback', 'recover', 'status'])
    parser.add_argument('--instance', default='starter-validated'); parser.add_argument('--package', type=Path)
    parser.add_argument('--base-package', type=Path); parser.add_argument('--source-content', type=Path); parser.add_argument('--version')
    parser.add_argument('--trusted-key', type=Path, default=TRUST)
    args = parser.parse_args(); r = StarterRuntime(args.instance)
    progress = lambda phase, percent, message: print(str(percent) + '% — ' + message, flush=True)
    if args.command == 'export':
        require(args.base_package and args.source_content and args.version, 'Base, source et version requises.')
        export_update(args.base_package.resolve(), args.source_content.resolve(), args.version, args.trusted_key.resolve())
    elif args.command in {'inspect', 'apply'}:
        require(args.package, '--package requis.')
        print(json.dumps(inspect_update(r, args.package.resolve(), args.trusted_key.resolve()) if args.command == 'inspect'
            else apply_update(r, args.package.resolve(), args.trusted_key.resolve(), progress), ensure_ascii=False))
    elif args.command == 'rollback': print(json.dumps(rollback_update(r, progress)))
    elif args.command == 'recover': print(json.dumps(recover(r, progress)))
    else: print(json.dumps(status(r)))


if __name__ == '__main__':
    try: main()
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
        print('Échec : ' + str(error), file=sys.stderr); sys.exit(1)
