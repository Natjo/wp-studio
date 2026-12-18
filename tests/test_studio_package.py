import json
import uuid
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from prototype import Prototype
from starter import LOCK, THEME, COMPOSE, StarterRuntime
from static_build import digest, json_bytes
from studio_package import canonical_path, verify_package, import_package, prepare_delivery_package
import studio_package as package_module
import site_config
import delivery_config


class PackageTests(unittest.TestCase):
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

    def delivery(self):
        return {'delivery_format':1, 'agency_id':'agency-main', 'service_id':'studio-private-api',
            'project_id':'23f8f09d-ae39-4212-9a39-730f0fde967b',
            'site':{'id':'site-unit', 'name':'Mon site', 'subtitle':'Client', 'public_origin':'https://example.com'},
            'runtime_format':1, 'access_policy':'membership-required-v1'}

    def package(self, root, mutate=None, version=1, delivery=None, manifest_change=None):
        theme = 'wordpress/wp-content/themes/' + THEME + '/'
        files = {'database/wordpress.sql': b'CREATE TABLE example (id INTEGER);',
                 'docker-compose.yml': COMPOSE.read_bytes(),
                 'config/wordpress.json': json_bytes({'theme': THEME, 'plugins': LOCK['plugins'],
                     'source': LOCK, 'source_origin': 'http://127.0.0.1:8890'}),
                 theme + 'style.css': b'/* Theme Name: Test */', theme + 'functions.php': b'<?php // test',
                 theme + 'vendor/autoload.php': b'<?php // test',
                 'wordpress/wp-content/mu-plugins/studio-local.php': b'<?php // test'}
        for plugin, main in [('advanced-custom-fields-pro', 'acf.php'), ('classic-editor', 'classic-editor.php'),
                             ('wp-static', 'wp-static.php'), ('wp-webp', 'wp-webp.php')]:
            files['wordpress/wp-content/plugins/' + plugin + '/' + main] = b'<?php // test'
        if version == 2 and delivery is not False:
            files[delivery_config.PATH] = json_bytes(delivery if delivery is not None else self.delivery())
        manifest = {'format_version': version, 'package_type': 'full', 'runtime_format': 1,
                    'package_id':str(uuid.uuid4()), 'project_id':self.delivery()['project_id'],
                    'technical_version':'starter-test', 'content_revision':'a' * 64,
                    'versions': {'wordpress': '6.8.3', 'php': '8.3.37'}, 'git_commit': LOCK['commit'],
                    'source_origin': 'http://127.0.0.1:8890', 'signing_key_sha256': digest(self.public.read_bytes()),
                    'files': {name: {'sha256': digest(data), 'size': len(data)} for name, data in files.items()}}
        if manifest_change: manifest_change(manifest)
        path = root / 'manifest.json'
        path.write_bytes(json_bytes(manifest))
        signature = root / 'manifest.sig'
        subprocess.run(['openssl', 'dgst', '-sha256', '-sign', str(self.private), '-out', str(signature), str(path)], capture_output=True, check=True)
        entries = {**files, 'manifest.json': path.read_bytes(), 'manifest.sig': signature.read_bytes()}
        if mutate:
            mutate(entries)
        archive = root / 'test.wpstudio'
        with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as zipped:
            for name, data in entries.items():
                zipped.writestr(name, data)
        return archive

    def verify(self, archive, root):
        destination = root / 'result'
        destination.mkdir()
        return verify_package(archive, self.public, destination)

    def test_v2_delivery_is_signed_and_validated(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); archive = self.package(root, version=2)
            manifest = self.verify(archive, root)
            self.assertEqual(manifest['format_version'], 2)
            self.assertEqual(json.loads((root / 'result' / delivery_config.PATH).read_text()), self.delivery())

    def test_delivery_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = self.package(root, version=2, mutate=lambda files: files.update({delivery_config.PATH:b'{}'}))
            with self.assertRaises(RuntimeError): self.verify(archive, root)

    def test_signed_invalid_delivery_or_project_is_rejected_before_start(self):
        for change in ({'project_id':str(uuid.uuid4())}, {'access_policy':'administrator'},
                       {'token':'secret'}, {'service_id':'https://evil.example.com'},
                       {'site':{**self.delivery()['site'], 'public_origin':'http://example.com'}},
                       {'site':{**self.delivery()['site'], 'cloudflare':{'account_id':'a' * 32}}}):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temp:
                root = Path(temp); archive = self.package(root, version=2, delivery={**self.delivery(), **change})
                with patch.object(package_module, 'StarterRuntime') as runtime:
                    with self.assertRaises((RuntimeError, ValueError)): import_package(archive, self.public)
                    runtime.assert_not_called()

    def test_v2_requires_description_and_v1_does_not_accept_one(self):
        for version, delivery, manifest_change in [(2, False, None), (2, None, lambda manifest:manifest.update(format_version=1))]:
            with self.subTest(version=version, delivery=delivery), tempfile.TemporaryDirectory() as temp:
                root=Path(temp); archive=self.package(root, version=version, delivery=delivery, manifest_change=manifest_change)
                with self.assertRaises(RuntimeError): self.verify(archive,root)

    def test_offline_agency_preparation_preserves_the_original_package(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); archive=self.package(root); before=digest(archive.read_bytes())
            with patch.object(package_module,'ROOT',root):
                prepared=prepare_delivery_package(archive,self.public,self.private,self.delivery())
            self.assertEqual(digest(archive.read_bytes()),before)
            manifest=self.verify(prepared,root)
            self.assertEqual(manifest['format_version'],2)
            self.assertEqual(manifest['project_id'],self.delivery()['project_id'])
            self.assertEqual(prepared.stat().st_mode & 0o777,0o600)

    def test_wrong_signing_key_does_not_expose_a_delivery_package(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);archive=self.package(root);wrong=root/'wrong.pem'
            subprocess.run(['openssl','genrsa','-out',str(wrong),'2048'],capture_output=True,check=True)
            with patch.object(package_module,'ROOT',root),self.assertRaises(RuntimeError):
                prepare_delivery_package(archive,self.public,wrong,self.delivery())
            self.assertEqual(list((root/'.local/packages').glob('*.wpstudio')),[])

    def test_import_rejects_restored_database_from_a_different_project(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);(root/'.local').mkdir();archive=self.package(root,version=2)
            runtime=self.fake_runtime(root,'starter-wrong-project')
            runtime.report.return_value['project_id']=str(uuid.uuid4())
            with patch.object(package_module,'ROOT',root),patch.object(package_module,'StarterRuntime',return_value=runtime),patch.object(package_module,'restore'):
                with self.assertRaises(RuntimeError):import_package(archive,self.public,'starter-wrong-project')
            self.assertFalse((runtime.state/'import-receipt.json').exists())
            self.assertTrue((runtime.state/'import-failed.txt').exists());runtime.compose.assert_called_with('stop')

    def fake_runtime(self, root, instance):
        state=root/'.local'/instance
        runtime=SimpleNamespace(state=state,content=state/'wordpress/wp-content',envfile=state/'compose.env',url='http://127.0.0.1:12345')
        from unittest.mock import Mock
        runtime.initialize=Mock(side_effect=lambda:runtime.envfile.write_text('fixture'))
        runtime.start_services=Mock(); runtime.compose=Mock(); runtime.wp=Mock(return_value=SimpleNamespace(returncode=1))
        runtime.report=Mock(return_value={'content_revision':'a' * 64,'project_id':self.delivery()['project_id']})
        return runtime

    def test_import_generates_managed_configuration_without_cloud_credentials(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); (root/'.local').mkdir(); archive=self.package(root,version=2)
            instance=delivery_config.default_instance(self.delivery()); runtime=self.fake_runtime(root,instance)
            with patch.object(package_module,'ROOT',root), patch.object(package_module,'StarterRuntime',return_value=runtime) as constructor, patch.object(package_module,'restore'):
                imported=import_package(archive,self.public)
                constructor.assert_called_once_with(instance)
                self.assertIs(imported,runtime); runtime.start_services.assert_called_once()
                with self.assertRaises(RuntimeError): import_package(archive,self.public)
            site=site_config.load(runtime)
            self.assertTrue(site.managed); self.assertEqual(site.name,'Mon site'); self.assertIsNone(site.account_id)
            self.assertEqual(site.public_origin,'https://example.com')
            self.assertEqual((runtime.state/'site.json').stat().st_mode & 0o777,0o600)
            receipt=json.loads((runtime.state/'import-receipt.json').read_text())
            self.assertEqual(receipt['publication_mode'],'managed'); self.assertTrue(receipt['signature_verified'])
            self.assertNotIn('cloudflare',site.as_dict())

    def test_legacy_import_does_not_invent_delivery_configuration(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp); (root/'.local').mkdir(); archive=self.package(root)
            runtime=self.fake_runtime(root,'starter-legacy-test')
            with patch.object(package_module,'ROOT',root), patch.object(package_module,'StarterRuntime',return_value=runtime), patch.object(package_module,'restore'):
                import_package(archive,self.public,'starter-legacy-test')
            self.assertFalse((runtime.state/'site.json').exists())
            self.assertNotIn('publication_mode',json.loads((runtime.state/'import-receipt.json').read_text()))

    def test_signed_package_is_verified_and_extracted(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = self.package(root)
            manifest = self.verify(archive, root)
            self.assertEqual(manifest['package_type'], 'full')
            self.assertTrue((root / 'result/database/wordpress.sql').exists())

    def test_changed_payload_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = self.package(root, lambda files: files.update({'database/wordpress.sql': b'DROP TABLE example;'}))
            with self.assertRaises(RuntimeError):
                self.verify(archive, root)

    def test_changed_manifest_is_rejected_before_target_creation(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = self.package(root, lambda files: files.update({'manifest.json': files['manifest.json'] + b' '}))
            with patch.object(StarterRuntime, 'start_services') as start, self.assertRaises(RuntimeError):
                import_package(archive, self.public, 'starter-untrusted-unit')
            start.assert_not_called()

    def test_extra_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = self.package(root, lambda files: files.update({'wordpress/wp-config.php': b'private'}))
            with self.assertRaises(RuntimeError):
                self.verify(archive, root)

    def test_paths_and_symlink_are_rejected(self):
        for name in ['../escape', '/absolute', 'folder/../escape', 'C:/escape', 'folder\\escape', 'a//b', './a']:
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                canonical_path(name)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = self.package(root)
            with zipfile.ZipFile(archive, 'a') as zipped:
                info = zipfile.ZipInfo('link')
                info.create_system = 3
                info.external_attr = (stat.S_IFLNK | 0o777) << 16
                zipped.writestr(info, '/tmp/escape')
            with self.assertRaises(RuntimeError):
                self.verify(archive, root)

    def test_case_ambiguous_names_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = self.package(root, lambda files: files.update({'MANIFEST.JSON': files['manifest.json']}))
            with self.assertRaises(RuntimeError):
                self.verify(archive, root)

    def test_runtime_secrets_are_redacted_on_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = Prototype('unused-unit')
            runtime.state = Path(temp)
            secret = 'temporary-unit-secret-that-must-not-leak'
            (runtime.state / 'admin-password').write_text(secret)
            result = SimpleNamespace(returncode=1, stderr='failed', stdout='--user_pass=' + secret)
            with patch.object(runtime, 'compose', return_value=result):
                with self.assertRaises(RuntimeError) as raised:
                    runtime.wp('user', 'create')
            self.assertNotIn(secret, str(raised.exception))
            self.assertIn('[secret local masqué]', str(raised.exception))


if __name__ == '__main__':
    unittest.main()
