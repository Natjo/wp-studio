import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import technical_update as update
from starter_cloud import require_technical_ready
from starter import LOCK, THEME
from static_build import digest, json_bytes
from studio_package import technical_allowed, verify_package


class TechnicalUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys = tempfile.TemporaryDirectory()
        cls.private = Path(cls.keys.name) / 'private.pem'
        cls.public = Path(cls.keys.name) / 'public.pem'
        subprocess.run(['openssl', 'genrsa', '-out', str(cls.private), '2048'], capture_output=True, check=True)
        subprocess.run(['openssl', 'rsa', '-in', str(cls.private), '-pubout', '-out', str(cls.public)], capture_output=True, check=True)

    @classmethod
    def tearDownClass(cls):
        cls.keys.cleanup()

    def package(self, root, change=None):
        prefix = update.PREFIX
        files = {prefix + 'themes/' + THEME + '/' + name: b'<?php // candidate'
                 for name in ['style.css', 'functions.php', 'vendor/autoload.php']}
        for plugin, main in [('advanced-custom-fields-pro', 'acf.php'), ('classic-editor', 'classic-editor.php'),
                             ('wp-static', 'wp-static.php'), ('wp-webp', 'wp-webp.php')]:
            files[prefix + 'plugins/' + plugin + '/' + main] = b'<?php // plugin'
        manifest = {'format_version': 1, 'package_type': 'technical', 'package_id': str(uuid.uuid4()),
            'project_id': str(uuid.uuid4()), 'technical_version': '2.0.0', 'base_technical_version': '1.0.0',
            'base_technical_revision': 'a' * 64, 'base_git_commit': LOCK['commit'],
            'runtime_format': 1, 'versions': {'wordpress': LOCK['wordpress'], 'php': LOCK['php'] + '.37'},
            'migration_policy': 'preserve-editorial-v1', 'signing_key_sha256': digest(self.public.read_bytes())}
        if change: change(manifest, files)
        manifest['files'] = {name: {'sha256': digest(data), 'size': len(data)} for name, data in files.items()}
        manifest['technical_revision'] = update.revision(manifest['files'])
        (root / 'manifest.json').write_bytes(json_bytes(manifest))
        subprocess.run(['openssl', 'dgst', '-sha256', '-sign', str(self.private), '-out', str(root / 'manifest.sig'),
                        str(root / 'manifest.json')], capture_output=True, check=True)
        archive = root / 'update.wpstudio'
        with zipfile.ZipFile(archive, 'w') as stream:
            for name in ['manifest.json', 'manifest.sig']: stream.write(root / name, name)
            for name, data in files.items(): stream.writestr(name, data)
        return archive, manifest

    def verify(self, root, archive, kind='technical'):
        destination = root / 'verified'; destination.mkdir()
        return verify_package(archive, self.public, destination, expected_type=kind)

    def test_signed_code_only_update(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); archive, manifest = self.package(root)
            self.assertEqual(self.verify(root, archive)['technical_revision'], manifest['technical_revision'])

    def test_even_signed_editorial_or_private_files_are_rejected(self):
        for name in ['database/wordpress.sql', update.PREFIX + 'uploads/photo.jpg',
                     update.PREFIX + 'mu-plugins/studio-local.php', update.PREFIX + 'themes/' + THEME + '/.env',
                     update.PREFIX + 'plugins/wp-static/backup.sql', update.PREFIX + 'themes/' + THEME + '/nested/private.key']:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                archive, _ = self.package(root, lambda manifest, files: files.update({name: b'forbidden'}))
                with self.assertRaises(RuntimeError): self.verify(root, archive)

    def test_unsupported_migration_runtime_and_manifest_are_rejected(self):
        for change in [lambda m, f: m.update(migration_policy='replace-database'),
                       lambda m, f: m.update(versions={'wordpress': '7.0', 'php': '8.3.37'}),
                       lambda m, f: m.update(arbitrary_command='exec'),
                       lambda m, f: m.update(base_technical_revision='invalid')]:
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp); archive, _ = self.package(root, change)
                with self.assertRaises(RuntimeError): self.verify(root, archive)

    def test_initial_import_rejects_update_type(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); archive, _ = self.package(root)
            with self.assertRaises(RuntimeError): self.verify(root, archive, 'full')

    def test_project_publisher_and_local_drift_are_checked(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); _, manifest = self.package(root)
            runtime = SimpleNamespace(state=root, content=root / 'wp-content')
            receipt = {'signature_verified': True, 'project_id': manifest['project_id'],
                       'trusted_key_sha256': digest(self.public.read_bytes())}
            (root / 'import-receipt.json').write_text(json.dumps(receipt))
            for key, value in [('project_id', str(uuid.uuid4())), ('trusted_key_sha256', '0' * 64)]:
                with self.subTest(key=key):
                    changed = dict(receipt, **{key: value})
                    with patch.object(update, 'load', return_value=changed), self.assertRaises(RuntimeError):
                        update.check_target(runtime, manifest, self.public)
            with patch.object(update, 'code_index', return_value={}), self.assertRaises(RuntimeError):
                update.check_target(runtime, manifest, self.public)

    def test_modified_backup_is_never_restored(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root / 'database.sql').write_bytes(b'changed')
            with self.assertRaises(RuntimeError):
                update.check_backup(root, {'sql_hash': digest(b'original'), 'content_files': {}})

    def test_interrupted_transaction_requires_recovery(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = SimpleNamespace(state=Path(temp))
            folder = update.folder(runtime); folder.mkdir()
            (folder / 'current.json').write_text(json.dumps({'version': '2', 'rollback_to': 'a' * 24}))
            for phase in ['backing_up', 'installing', 'restoring', 'recovery_required']:
                (folder / 'pending.json').write_text(json.dumps({'state': phase}))
                self.assertTrue(update.status(runtime)['recovery_required'])
                self.assertFalse(update.status(runtime)['can_rollback'])
            (folder / 'pending.json').write_text(json.dumps({'state': 'applied'}))
            self.assertTrue(update.status(runtime)['can_rollback'])

    def test_managed_roots_are_bounded(self):
        self.assertTrue(technical_allowed(update.PREFIX + 'themes/' + THEME + '/assets/.rspack-assets.json'))
        self.assertFalse(technical_allowed(update.PREFIX + 'plugins/unknown/plugin.php'))

    def test_unknown_active_plugin_is_rejected(self):
        options = {'stylesheet': THEME, 'template': THEME, 'active_plugins': sorted(update.ACTIVE_PLUGINS)}
        update.check_runtime_scope({'content': {'options': options}})
        options['active_plugins'].append('other/plugin.php')
        with self.assertRaises(RuntimeError): update.check_runtime_scope({'content': {'options': options}})

    def test_publication_is_blocked_during_incomplete_update(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = SimpleNamespace(state=Path(temp))
            folder = update.folder(runtime); folder.mkdir()
            require_technical_ready(runtime)
            (folder / 'pending.json').write_text(json.dumps({'state': 'installing'}))
            with self.assertRaises(RuntimeError): require_technical_ready(runtime)
            (folder / 'pending.json').write_text(json.dumps({'state': 'recovered'}))
            require_technical_ready(runtime)

    def test_manual_rollback_uses_current_database_and_old_code(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = SimpleNamespace(state=Path(temp), content=Path(temp) / 'live-code')
            identifier = 'a' * 24
            backup = update.folder(runtime) / 'backups' / identifier
            current = {'technical_revision': update.revision({}), 'rollback_to': identifier}
            meta = {'previous_registry': {'version': '1.0'}}
            with patch.object(update, 'lock') as locked, patch.object(update, 'status', return_value={'recovery_required': False}), \
                 patch.object(update, 'load', side_effect=[current, meta]), patch.object(update, 'check_backup'), \
                 patch.object(update, 'code_index', return_value={}), patch.object(update, 'transaction') as transaction, \
                 patch.object(update, 'restore') as restore_database:
                update.rollback_update(runtime)
            self.assertEqual(transaction.call_args.args[1], backup / 'wp-content')
            self.assertEqual(transaction.call_args.args[2], '1.0')
            restore_database.assert_not_called()

    def test_recovery_restores_only_if_code_mutation_started(self):
        for mutated in [False, True]:
            with self.subTest(mutated=mutated), tempfile.TemporaryDirectory() as temp:
                runtime = SimpleNamespace(state=Path(temp), compose=unittest.mock.Mock())
                folder = update.folder(runtime); folder.mkdir()
                identifier = 'a' * 24
                journal = {'id': identifier, 'state': 'installing', 'running': ['database', 'wordpress'],
                           'mutation_started': mutated}
                (folder / 'pending.json').write_text(json.dumps(journal))
                with patch.object(update, 'lock'), patch.object(update, 'restore_snapshot') as restore_snapshot:
                    update.recover(runtime)
                self.assertEqual(restore_snapshot.call_count, int(mutated))
                if mutated: restore_snapshot.assert_called_once_with(runtime, folder / 'backups' / identifier)
                self.assertFalse(update.status(runtime)['recovery_required'])
                self.assertEqual(runtime.compose.call_args_list[0].args, ('up', '--detach', '--wait', '--wait-timeout', '120', 'database'))
                self.assertEqual(runtime.compose.call_args_list[-1].args, ('start', '--wait', '--wait-timeout', '120', 'wordpress'))


if __name__ == '__main__': unittest.main()
