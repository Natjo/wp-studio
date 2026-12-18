import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import uuid
import zipfile
import sys
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import test_studio_package as fixtures
from prototype import ROOT
from static_build import digest,json_bytes
from studio_package import verify_package
import site_profile
import native_package
import source_snapshot


class NativePackageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):fixtures.PackageTests.setUpClass();cls.private=fixtures.PackageTests.private;cls.public=fixtures.PackageTests.public
    @classmethod
    def tearDownClass(cls):fixtures.PackageTests.tearDownClass()
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.project='11111111-1111-4111-8111-111111111111'
        self.core={f'wp-includes/site-core-{i}.php':b'<?php // core' for i in range(1000)}
        self.core.update({'index.php':b'<?php','wp-load.php':b'<?php','wp-settings.php':b'<?php','wp-login.php':b'<?php',
            'wp-includes/version.php':b"<?php $wp_version = '7.1.5';"})
        self.profile={'profile_format':1,'wordpress':'7.1.5','php':'8.3','table_prefix':'ndr_','theme':'client-theme','template':'client-theme',
            'plugins':['client-plugin/plugin.php'],'project_id':self.project,'core_files':{n:digest(b) for n,b in self.core.items()}}

    def archive(self,change=None,tamper=None):
        files={'wordpress/'+n:b for n,b in self.core.items()}
        files.update({'wordpress/wp-content/themes/client-theme/style.css':b'/* Theme Name: Client */',
            'wordpress/wp-content/themes/client-theme/functions.php':b'<?php','wordpress/wp-content/plugins/client-plugin/plugin.php':b'<?php',
            'wordpress/wp-content/mu-plugins/'+site_profile.LOCAL_PLUGIN:(ROOT/'runtime/site-local.php').read_bytes(),
            'database/wordpress.sql':b'CREATE TABLE ndr_posts (ID INTEGER);','config/wordpress.json':json_bytes(self.profile),
            'config/delivery.json':json_bytes({'delivery_format':1,'agency_id':'agency-main','service_id':'studio-private-api',
                'project_id':self.project,'site':{'id':'another-site','name':'Another site','subtitle':'Client','public_origin':'https://client.example'},
                'runtime_format':1,'access_policy':'membership-required-v1'})})
        if change:change(files)
        manifest={'format_version':3,'package_type':'full','package_id':str(uuid.uuid4()),'project_id':self.project,'technical_version':'site-test',
            'git_commit':'b'*40,'runtime_format':1,'versions':{'wordpress':'7.1.5','php':'8.3.37','acf':None},'content_revision':'a'*64,
            'source_origin':'http://127.0.0.1:12345','signing_key_sha256':digest(self.public.read_bytes()),
            'files':{n:{'sha256':digest(b),'size':len(b)} for n,b in files.items()}}
        raw=json_bytes(manifest);(self.root/'manifest').write_bytes(raw)
        subprocess.run(['openssl','dgst','-sha256','-sign',str(self.private),'-out',str(self.root/'sig'),str(self.root/'manifest')],capture_output=True,check=True)
        files.update({'manifest.json':raw,'manifest.sig':(self.root/'sig').read_bytes()})
        if tamper:tamper(files)
        archive=self.root/'client.wpstudio'
        with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as zipped:
            for n,b in files.items():zipped.writestr(n,b)
        return archive

    def verify(self,archive):
        destination=self.root/'out';destination.mkdir()
        return verify_package(archive,self.public,destination)

    def test_signed_distinct_theme_and_wordpress_are_accepted_without_starting_a_runtime(self):
        with patch.object(native_package,'install') as install:
            result=self.verify(self.archive())
        self.assertEqual(result['format_version'],3);install.assert_not_called()
        self.assertTrue((self.root/'out/wordpress/wp-includes/version.php').exists())

    def test_tampering_is_rejected_after_signature_before_installation(self):
        with self.assertRaises(RuntimeError):self.verify(self.archive(tamper=lambda f:f.update({'wordpress/wp-load.php':b'changed'})))

    def test_even_signed_private_files_and_host_binaries_are_rejected(self):
        for name in ['wordpress/wp-config.php','wordpress/wp-content/plugins/client-plugin/private.pem','wordpress/wp-content/plugins/client-plugin/tool.dylib']:
            with self.subTest(name=name):
                out=self.root/'out'
                if out.exists():__import__('shutil').rmtree(out)
                with self.assertRaises(RuntimeError):self.verify(self.archive(change=lambda f:f.update({name:b'private'})))

    def test_a_missing_active_plugin_is_rejected(self):
        with self.assertRaises(RuntimeError):self.verify(self.archive(change=lambda f:f.pop('wordpress/wp-content/plugins/client-plugin/plugin.php')))

    def test_unapproved_local_guard_is_rejected_even_when_signed(self):
        with self.assertRaises(RuntimeError):self.verify(self.archive(change=lambda f:f.update({'wordpress/wp-content/mu-plugins/'+site_profile.LOCAL_PLUGIN:b'<?php // no guard'})))

    def test_profile_cannot_change_commands_prefix_or_core_scope(self):
        for change in [{'command':'sh'},{'table_prefix':"ndr_;DROP DATABASE studio;"},{'core_files':{'../escape.php':'a'*64}}]:
            with self.subTest(change=change),self.assertRaises((RuntimeError,ValueError)):site_profile.parse({**self.profile,**change})

    def test_snapshot_identity_is_read_only_and_ignores_heartbeat_and_session_changes(self):
        query=source_snapshot.query('ndr_')
        self.assertIn("'_edit_lock','_edit_last'",query)
        self.assertNotIn('usermeta',query)
        for command in ['UPDATE ','DELETE ','INSERT ','DROP ']:self.assertNotIn(command,query)
        with self.assertRaises(RuntimeError):source_snapshot.query('x;DROP DATABASE x')

if __name__=='__main__':unittest.main()
