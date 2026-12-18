#!/usr/bin/env python3
"""Authenticated full-package proof of concept for the pinned local starter."""
import argparse
import base64
import json
import os
from pathlib import Path, PurePosixPath
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
import uuid
import zipfile
import delivery_config
import site_config

from prototype import ROOT, private_write
from starter import StarterRuntime, LOCK, THEME, COMPOSE
from static_build import digest, json_bytes, require

MAX_FILES = 30000
MAX_TOTAL = 700 * 1024 * 1024
MAX_FILE = 128 * 1024 * 1024


def canonical_path(name):
    require(isinstance(name, str) and name and '\\' not in name and '\x00' not in name, 'Nom de fichier invalide.')
    path = PurePosixPath(name)
    require(not path.is_absolute() and path.as_posix() == name and not any(part in {'', '.', '..'} for part in name.split('/')),
            'Chemin d’archive interdit : ' + name)
    require(not any(':' in part for part in path.parts), 'Chemin de lecteur interdit.')
    return name


def content_allowed(name):
    canonical_path(name)
    prefixes = ['wordpress/wp-content/themes/' + THEME + '/']
    prefixes += ['wordpress/wp-content/plugins/' + plugin + '/' for plugin in LOCK['plugins']]
    prefixes += ['wordpress/wp-content/uploads/']
    return name == 'wordpress/wp-content/mu-plugins/studio-local.php' or any(name.startswith(prefix) for prefix in prefixes)


def technical_allowed(name):
    canonical_path(name)
    roots = ['themes/' + THEME] + ['plugins/' + plugin for plugin in LOCK['plugins']]
    path = Path(name)
    return any(name.startswith('wordpress/wp-content/' + root + '/') for root in roots) and not any(
        (part.startswith('.') and part not in {'.rspack-assets.json', '.htaccess', '.gitignore', '.gitkeep'}) or part == 'wp-config.php' for part in path.parts) and path.suffix.lower() not in {
            '.sql', '.pem', '.key', '.env', '.wpstudio', '.sqlite', '.sqlite3', '.log', '.bak'}


def signing_keys():
    directory = ROOT / '.local/package-keys'
    directory.mkdir(exist_ok=True, mode=0o700)
    private = directory / 'agency-test.private.pem'
    public = directory / 'agency-test.public.pem'
    if not private.exists():
        require(not public.exists(), 'Clé publique isolée : ne pas remplacer le trousseau de confiance.')
        # Restrict the key from the instant openssl creates it.
        previous = os.umask(0o077)
        try:
            subprocess.run(['openssl', 'genrsa', '-out', str(private), '3072'], check=True, capture_output=True)
        finally:
            os.umask(previous)
    require(not private.is_symlink() and not public.is_symlink(), 'Lien symbolique interdit pour les clés.')
    if not public.exists():
        subprocess.run(['openssl', 'rsa', '-in', str(private), '-pubout', '-out', str(public)], check=True, capture_output=True)
    private.chmod(0o600)
    return private, public


def private_file(path):
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    return os.fdopen(fd, 'wb')


def copy_content(source, destination):
    require(not destination.exists(), 'Destination de contenus déjà présente.')
    destination.mkdir(parents=True)
    for path in source.rglob('*'):
        require(not path.is_symlink(), 'Lien symbolique interdit dans les contenus.')
        if not path.is_file():
            continue
        name = path.relative_to(source).as_posix()
        if not content_allowed('wordpress/wp-content/' + name):
            continue  # Generated caches and WordPress default themes are not technical dependencies.
        require(Path(name).name not in {'.env', 'wp-config.php'} and not name.endswith(('.sql', '.pem', '.wpstudio')), 'Fichier privé inattendu dans les contenus.')
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)


def dump(runtime, destination):
    with private_file(destination) as output:
        runtime.cli_io(['db', 'export', '-', '--single-transaction', '--skip-comments', '--skip-add-locks',
                        '--hex-blob', '--quiet', '--skip-plugins', '--skip-themes'], destination=output)
    require(0 < destination.stat().st_size <= MAX_FILE, 'Dump SQL vide ou trop volumineux.')


def restore(runtime, source):
    with source.open('rb') as stream:
        runtime.cli_io(['db', 'import', '-', '--quiet', '--skip-plugins', '--skip-themes'], source=stream)


def account_fingerprint(runtime):
    return runtime.wp('eval', 'global $wpdb; echo hash("sha256",wp_json_encode([$wpdb->get_results("SELECT * FROM $wpdb->users ORDER BY ID"),$wpdb->get_results("SELECT * FROM $wpdb->usermeta ORDER BY umeta_id")]));').stdout.strip()


def export_package(runtime, delivery=None, legacy=False):
    before = runtime.report()
    require(not (legacy and delivery is not None), 'Livraison et ancien format incompatibles.')
    if delivery is not None:
        delivery = delivery_config.parse(delivery, before['project_id'])
    elif not legacy and ((runtime.state / 'site.json').exists() or (runtime.state / 'site.json').is_symlink()):
        delivery = delivery_config.from_site(site_config.load(runtime), before['project_id'])
    accounts_before = account_fingerprint(runtime)
    key, public = signing_keys()
    packages = ROOT / '.local/packages'
    packages.mkdir(exist_ok=True, mode=0o700)
    scratch_name = 'starter-sanitize-' + secrets.token_hex(4)
    scratch = StarterRuntime(scratch_name, engine='native') if getattr(runtime, 'engine', 'docker') == 'native' else StarterRuntime(scratch_name)
    require(not scratch.state.exists(), 'Collision d’instance temporaire.')
    scratch.state.mkdir(mode=0o700)
    running = runtime.compose('ps', '--services', '--status', 'running', capture=True).stdout.split()
    try:
        if 'wordpress' in running:
            runtime.compose('stop', 'wordpress')
        raw_dump = scratch.state / 'source.sql'
        dump(runtime, raw_dump)
        copy_content(runtime.content, scratch.content)
        scratch.initialize()
        scratch.start_services()
        restore(scratch, raw_dump)
        scratch.cli_io(['eval-file', '/opt/studio-starter/sanitize.php'], sanitize=True)
        tree = scratch.state / 'package'
        tree.mkdir()
        clean_dump = tree / 'database/wordpress.sql'
        clean_dump.parent.mkdir()
        dump(scratch, clean_dump)
        sql = clean_dump.read_bytes()
        # No password hashes, sessions, license options or literal runtime secrets.
        require(not re.search(rb'(?:\$P\$[A-Za-z0-9./]{20}|\$wp\$2[aby]\$|session_tokens)', sql), 'Secrets ou hash de compte dans le SQL nettoyé.')
        for secret in ['database-password', 'root-password', 'admin-password']:
            require((runtime.state / secret).read_bytes() not in sql, 'Secret source détecté dans le SQL.')
        copy_content(scratch.content, tree / 'wordpress/wp-content')
        (tree / 'docker-compose.yml').write_bytes(COMPOSE.read_bytes())
        (tree / 'config').mkdir()
        config = {'runtime_format': LOCK['runtime_format'], 'source_origin': runtime.url, 'theme': THEME,
                  'plugins': LOCK['plugins'], 'source': LOCK}
        (tree / 'config/wordpress.json').write_bytes(json_bytes(config))
        if delivery is not None: (tree / delivery_config.PATH).write_bytes(json_bytes(delivery))
        index = {p.relative_to(tree).as_posix(): {'sha256': digest(p.read_bytes()), 'size': p.stat().st_size}
                 for p in sorted(tree.rglob('*')) if p.is_file()}
        manifest = {'format_version': 2 if delivery is not None else 1, 'package_type': 'full', 'package_id': str(uuid.uuid4()),
                    'project_id': before['project_id'], 'technical_version': 'starter-' + LOCK['commit'][:12],
                    'git_commit': LOCK['commit'], 'runtime_format': 1, 'versions': before['runtime'],
                    'content_revision': before['content_revision'], 'source_origin': runtime.url,
                    'signing_key_sha256': digest(public.read_bytes()), 'files': index}
        raw = json_bytes(manifest)
        (tree / 'manifest.json').write_bytes(raw)
        signature = tree / 'manifest.sig'
        subprocess.run(['openssl', 'dgst', '-sha256', '-sign', str(key), '-out', str(signature), str(tree / 'manifest.json')],
                       check=True, capture_output=True)
        destination = packages / (manifest['package_id'] + '.wpstudio')
        staged = scratch.state / 'validated-package.tmp'
        with private_file(staged) as stream, zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as zipped:
            for path in sorted(tree.rglob('*')):
                if path.is_file():
                    zipped.write(path, path.relative_to(tree).as_posix())
        require(runtime.report()['content_revision'] == before['content_revision']
                and account_fingerprint(runtime) == accounts_before, 'La source a changé pendant la capture ; package non validé.')
        # Authenticate our own result before reporting success.
        with tempfile.TemporaryDirectory(dir=packages) as temp:
            verify_package(staged, public, Path(temp))
        # Expose a package only after the source and archive checks have succeeded.
        os.link(staged, destination)
        (runtime.state / 'last-package.json').write_bytes(json_bytes({'path': str(destination), 'manifest': manifest,
            'source_accounts_unchanged': True, 'source_content_unchanged': True}))
        print('Package signé : ' + str(destination), flush=True)
        return destination
    finally:
        try:
            if scratch.envfile.exists():
                scratch.compose('down', '--volumes', '--remove-orphans')
        finally:
            try:
                shutil.rmtree(scratch.state)
            finally:
                if 'wordpress' in running:
                    runtime.compose('start', '--wait', '--wait-timeout', '90', 'wordpress')


def verify_package(archive, trusted_key, destination, expected_type="full"):
    require(expected_type in {"full", "technical"}, "Type de paquet non pris en charge.")
    require(archive.is_file() and not archive.is_symlink() and archive.stat().st_size <= MAX_TOTAL, 'Archive absente ou trop volumineuse.')
    require(trusted_key.is_file() and not trusted_key.is_symlink(), 'Clé de confiance explicite requise.')
    require(destination.is_dir() and not any(destination.iterdir()), 'Extraction vers un dossier vide uniquement.')
    with zipfile.ZipFile(archive) as zipped:
        infos = zipped.infolist()
        require(0 < len(infos) <= MAX_FILES, 'Nombre de fichiers hors limites.')
        names = [canonical_path(item.filename) for item in infos]
        require(len(names) == len(set(names)) and len({name.casefold() for name in names}) == len(names), 'Chemins dupliqués ou ambigus.')
        require(sum(item.file_size for item in infos) <= MAX_TOTAL, 'Archive décompressée trop volumineuse.')
        for item in infos:
            mode = (item.external_attr >> 16) & 0o170000
            require(not item.is_dir() and mode in {0, 0o100000} and not item.flag_bits & 1
                    and item.file_size <= MAX_FILE and item.file_size / max(1, item.compress_size) <= 500,
                    'Lien, chiffrement, type ou volume de fichier interdit.')
        require({'manifest.json', 'manifest.sig'} <= set(names), 'Signature et manifeste requis.')
        require(zipped.getinfo('manifest.json').file_size < 8 * 1024 * 1024 and zipped.getinfo('manifest.sig').file_size < 10240,
                'Métadonnées de signature trop volumineuses.')
        raw = zipped.read('manifest.json')
        (destination / 'manifest.json').write_bytes(raw)
        (destination / 'manifest.sig').write_bytes(zipped.read('manifest.sig'))
        result = subprocess.run(['openssl', 'dgst', '-sha256', '-verify', str(trusted_key), '-signature',
                                 str(destination / 'manifest.sig'), str(destination / 'manifest.json')], capture_output=True)
        require(result.returncode == 0, 'Signature invalide ou éditeur non approuvé. Aucun runtime lancé.')
        manifest = json.loads(raw)
        require(isinstance(manifest, dict) and isinstance(manifest.get('files'), dict), 'Structure du manifeste invalide.')
        format_version = manifest.get('format_version')
        if expected_type == 'full' and type(format_version) is int and format_version == 3:
            from native_package import verify
            return verify(zipped, manifest, destination, names, trusted_key)
        require(type(format_version) is int and format_version in ({1, 2} if expected_type == 'full' else {1}) and manifest.get('package_type') == expected_type
                and manifest.get('runtime_format') == 1 and (manifest.get('git_commit') if expected_type == 'full' else manifest.get('base_git_commit')) == LOCK['commit'], 'Format ou version technique non pris en charge.')
        require(manifest.get('versions', {}).get('wordpress') == LOCK['wordpress']
                and manifest.get('versions', {}).get('php', '').startswith(LOCK['php'] + '.'), 'Versions WordPress/PHP incompatibles.')
        require(manifest.get('signing_key_sha256') == digest(trusted_key.read_bytes()), 'Empreinte de clé différente.')
        require(set(names) == set(manifest['files']) | {'manifest.json', 'manifest.sig'}, 'Fichier non déclaré ou manquant.')
        required = {'database/wordpress.sql', 'docker-compose.yml', 'config/wordpress.json'} if expected_type == 'full' else set()
        if expected_type == 'full' and format_version == 2: required.add(delivery_config.PATH)
        if expected_type == 'full' and format_version == 1:
            require(delivery_config.PATH not in names, 'Livraison interdite dans un ancien format de paquet.')
        required_code = {'wordpress/wp-content/themes/' + THEME + '/' + name for name in ['style.css', 'functions.php', 'vendor/autoload.php']}
        required_code |= {'wordpress/wp-content/plugins/advanced-custom-fields-pro/acf.php',
                          'wordpress/wp-content/plugins/classic-editor/classic-editor.php',
                          'wordpress/wp-content/plugins/wp-static/wp-static.php',
                          'wordpress/wp-content/plugins/wp-webp/wp-webp.php',
                          'wordpress/wp-content/mu-plugins/studio-local.php'}
        if expected_type == 'technical': required_code.discard('wordpress/wp-content/mu-plugins/studio-local.php')
        require(required_code <= set(manifest['files']), 'Dépendances du thème ou ACF Pro absentes.')
        require(required <= set(manifest['files']), 'Package incomplet.')
        for name, metadata in manifest['files'].items():
            canonical_path(name)
            require(name in required or (content_allowed(name) if expected_type == 'full' else technical_allowed(name)), 'Fichier hors contrat : ' + name)
            require(Path(name).name not in {'.env', 'wp-config.php'} and not name.endswith(('.pem', '.wpstudio')), 'Fichier privé interdit.')
            data = zipped.read(name)
            require(metadata == {'sha256': digest(data), 'size': len(data)}, 'Hash ou taille invalide : ' + name)
            path = destination / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        if expected_type == 'technical':
            require(set(manifest) == {'format_version', 'package_type', 'package_id', 'project_id', 'technical_version',
                'base_technical_version', 'base_technical_revision', 'technical_revision', 'base_git_commit',
                'runtime_format', 'versions', 'migration_policy', 'signing_key_sha256', 'files'}, 'Contrat de mise à jour inconnu.')
            require(str(uuid.UUID(manifest['project_id'])) == manifest['project_id'], 'Projet invalide.')
            require(str(uuid.UUID(manifest['package_id'])) == manifest['package_id'], 'Identifiant de paquet invalide.')
            require(manifest['migration_policy'] == 'preserve-editorial-v1', 'Migration explicite non prise en charge.')
            require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,79}', manifest['technical_version'])
                and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._+-]{0,79}', manifest['base_technical_version'])
                and re.fullmatch(r'[0-9a-f]{64}', manifest['base_technical_revision']), 'Version de mise à jour invalide.')
            require(manifest['technical_revision'] == digest(json_bytes(manifest['files']))
                and manifest['technical_revision'] != manifest['base_technical_revision'], 'Révision technique invalide ou inchangée.')
            return manifest
        if format_version == 2:
            require(set(manifest) == {'format_version', 'package_type', 'package_id', 'project_id', 'technical_version',
                'git_commit', 'runtime_format', 'versions', 'content_revision', 'source_origin', 'signing_key_sha256', 'files'}, 'Contrat de livraison inconnu.')
            require(str(uuid.UUID(manifest['project_id'])) == manifest['project_id']
                    and str(uuid.UUID(manifest['package_id'])) == manifest['package_id']
                    and re.fullmatch(r'[0-9a-f]{64}', manifest['content_revision']), 'Identité du paquet livré invalide.')
            require(manifest['files'][delivery_config.PATH]['size'] <= 16384, 'Description de livraison trop volumineuse.')
            delivery_config.parse(json.loads((destination / delivery_config.PATH).read_text()), manifest['project_id'])
        require((destination / 'docker-compose.yml').read_bytes() == COMPOSE.read_bytes(), 'Runtime Compose non approuvé.')
        config = json.loads((destination / 'config/wordpress.json').read_text())
        require(config['theme'] == THEME and config['plugins'] == LOCK['plugins'] and config['source'] == LOCK,
                'Configuration technique incompatible.')
        origin = urlsplit(manifest['source_origin'])
        require(origin.scheme in {'http', 'https'} and origin.hostname and not origin.username and not origin.password
                and not origin.path and not origin.query and not origin.fragment and config['source_origin'] == manifest['source_origin'], 'Origine source invalide.')
        return manifest


def prepare_delivery_package(archive, trusted_key, signing_key, delivery):
    """Agency-only offline repackaging: never starts WP or changes the source archive."""
    require(signing_key.is_file() and not signing_key.is_symlink(), 'Clé privée agence explicite requise.')
    packages = ROOT / '.local/packages'; packages.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=packages) as temporary:
        tree = Path(temporary)
        manifest = verify_package(archive, trusted_key, tree)
        delivery = delivery_config.parse(delivery, manifest.get('project_id'))
        require(delivery['project_id'] == manifest.get('project_id'), 'Projet du paquet initial différent de la livraison.')
        (tree / delivery_config.PATH).write_bytes(json_bytes(delivery))
        manifest = {**manifest, 'format_version': 2, 'package_id': str(uuid.uuid4()),
                    'files': {**manifest['files'], delivery_config.PATH: {
                        'sha256': digest((tree / delivery_config.PATH).read_bytes()), 'size': (tree / delivery_config.PATH).stat().st_size}}}
        (tree / 'manifest.json').write_bytes(json_bytes(manifest))
        subprocess.run(['openssl', 'dgst', '-sha256', '-sign', str(signing_key), '-out', str(tree / 'manifest.sig'),
                        str(tree / 'manifest.json')], capture_output=True, check=True)
        staged = tree / 'delivery.tmp'
        with private_file(staged) as stream, zipfile.ZipFile(stream, 'w', compression=zipfile.ZIP_DEFLATED) as zipped:
            for name in sorted(set(manifest['files']) | {'manifest.json', 'manifest.sig'}): zipped.write(tree / name, name)
        with tempfile.TemporaryDirectory(dir=packages) as validated:
            verify_package(staged, trusted_key, Path(validated))
        destination = packages / (manifest['package_id'] + '.wpstudio')
        os.link(staged, destination)
        return destination


def import_package(archive, trusted_key, instance=None, engine=None):
    staging_parent = ROOT / '.local/package-imports'
    staging_parent.mkdir(exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=staging_parent) as temp:
        stage = Path(temp)
        manifest = verify_package(archive, trusted_key, stage)
        if manifest['format_version'] == 3:
            from native_package import install
            return install(stage, manifest, instance, engine)
        delivery = delivery_config.parse(json.loads((stage / delivery_config.PATH).read_text()), manifest['project_id']) if manifest['format_version'] == 2 else None
        if instance is None:
            require(delivery is not None, 'Instance explicite requise pour un ancien paquet.')
            instance = delivery_config.default_instance(delivery)
        if engine is None:
            from native_runtime import new_engine
            engine = new_engine(ROOT)
        require(engine in {'docker', 'native'}, 'Moteur WordPress inconnu.')
        target = StarterRuntime(instance, engine='native') if engine == 'native' else StarterRuntime(instance)
        require(not target.state.exists(), 'L’instance cible existe déjà : aucun remplacement effectué.')
        # No container or target directory exists before trust + integrity checks pass.
        target.state.mkdir(mode=0o700)
        copy_content(stage / 'wordpress/wp-content', target.content)
        target.initialize()
        try:
            if delivery is not None:
                from starter_release import write_state
                configuration = delivery_config.local_configuration(delivery, instance)
                site_config.parse(configuration)
                write_state(target.state / 'site.json', configuration)
            target.start_services()
            require(target.wp('core', 'is-installed', check=False).returncode != 0, 'La base cible est déjà installée.')
            restore(target, stage / 'database/wordpress.sql')
            target.wp('search-replace', manifest['source_origin'], target.url, '--all-tables-with-prefix',
                      '--skip-columns=guid', '--precise', '--quiet', '--skip-plugins', '--skip-themes')
            # New account, password, salts and DB credentials belong to the receiving runtime.
            target.wp('eval-file', '/opt/studio-starter/create-admin.php')
            target.wp('option', 'update', 'admin_email', 'studio@example.invalid')
            target.wp('rewrite', 'flush', '--hard')
            report = target.report()
            require(report['content_revision'] == manifest['content_revision'], 'La restauration ne correspond pas à la révision éditoriale attendue.')
            if delivery is not None: require(report['project_id'] == manifest['project_id'], 'Projet WordPress différent du paquet livré.')
            (target.state / 'import-receipt.json').write_bytes(json_bytes({'package_id': manifest['package_id'],
                'project_id': manifest['project_id'], 'content_revision': report['content_revision'],
                'signature_verified': True, 'trusted_key_sha256': digest(trusted_key.read_bytes()),
                **({'delivery_format': 1, 'site_id': delivery['site']['id'], 'publication_mode': 'managed', 'delivery_sha256': digest(json_bytes(delivery))} if delivery else {})}))
            print('Import vérifié : ' + target.url + '\nAdministration : ' + target.url + '/wp-admin/')
            print('Compte : studio ; mot de passe : ' + str(target.state / 'admin-password'))
            return target
        except Exception:
            target.compose('stop')
            # Preserve the failed isolated instance for diagnosis; never touch an existing site.
            (target.state / 'import-failed.txt').write_text('Import non validé. Services arrêtés ; instance conservée pour diagnostic.\n')
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['export', 'verify', 'import', 'deliver'])
    parser.add_argument('--instance')
    parser.add_argument('--engine', choices=['docker', 'native'], help='Moteur de la nouvelle copie, uniquement à l’import.')
    parser.add_argument('--delivery-config', type=Path)
    parser.add_argument('--signing-key', type=Path)
    parser.add_argument('--legacy', action='store_true')
    parser.add_argument('--package', type=Path)
    parser.add_argument('--trusted-key', type=Path, default=ROOT / '.local/package-keys/agency-test.public.pem')
    args = parser.parse_args()
    if args.command == 'export':
        export_package(StarterRuntime(args.instance or 'starter-demo'),
            json.loads(args.delivery_config.read_text()) if args.delivery_config else None, legacy=args.legacy)
    else:
        require(args.package is not None, '--package requis.')
        if args.command == 'deliver':
            require(args.delivery_config is not None and args.signing_key is not None, 'Description et clé de signature agence requises.')
            print(prepare_delivery_package(args.package.resolve(), args.trusted_key.resolve(), args.signing_key.resolve(),
                json.loads(args.delivery_config.read_text())))
        elif args.command == 'import':
            import_package(args.package.resolve(), args.trusted_key.resolve(), args.instance, engine=args.engine)
        else:
            with tempfile.TemporaryDirectory() as temp:
                manifest = verify_package(args.package.resolve(), args.trusted_key.resolve(), Path(temp))
                print('Signature et intégrité vérifiées : ' + manifest['package_id'])


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError, zipfile.BadZipFile) as error:
        print('Échec : ' + str(error), file=sys.stderr)
        sys.exit(1)
