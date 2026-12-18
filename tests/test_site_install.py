import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch,Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import test_studio_package as fixtures
import studio_package
import site_install as install
import site_registry as registry
import studio_bridge as bridge
import site_config
from static_build import digest


class SiteInstallTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.PackageTests.setUpClass()
    @classmethod
    def tearDownClass(cls):fixtures.PackageTests.tearDownClass()

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.local=self.root/'.local';self.local.mkdir();self.store=self.local/'studio'
        self.fixture=fixtures.PackageTests('test_signed_package_is_verified_and_extracted')
        self.archive=self.fixture.package(self.root,version=2)
        self.runtimes={}
        def runtime(instance):
            if instance not in self.runtimes:self.runtimes[instance]=self.fixture.fake_runtime(self.root,instance)
            return self.runtimes[instance]
        self.factory=Mock(side_effect=runtime)
        for patcher in (patch.object(install,'TRUST',self.fixture.public),patch.object(install,'ROOT',self.root),
            patch.object(registry,'LOCAL',self.local),patch.object(bridge,'ROOT',self.root),patch.object(bridge,'STORE',self.store),
            patch.object(studio_package,'ROOT',self.root),patch.object(studio_package,'StarterRuntime',self.factory),
            patch.object(install,'StarterRuntime',self.factory),patch.object(bridge,'StarterRuntime',self.factory),
            patch.object(studio_package,'restore'),patch.object(bridge,'refresh'),patch.object(install,'docker_ready',return_value=True)):
            patcher.start();self.addCleanup(patcher.stop)

    def stage(self):
        data=self.archive.read_bytes();return install.stage(self.store,io.BytesIO(data),len(data))

    def job(self,plan):
        identifier='a'*24
        value={'id':identifier,'action':'install_site','status':'queued','package_token':plan['package_token'],'pid':os.getpid()}
        bridge.write_state(self.store/'site-install-jobs'/(identifier+'.json'),value)
        bridge.write_state(self.store/'site-install-job.json',{'id':identifier})
        return identifier

    def test_inspection_requires_confirmation_and_never_starts_wordpress(self):
        plan=self.stage()
        self.assertTrue(plan['signature_verified']);self.assertTrue(plan['can_install']);self.assertIsNone(plan['existing_site_id'])
        self.factory.assert_not_called();self.assertEqual(list(self.local.glob('starter-*')),[])
        self.assertNotIn(str(self.root),json.dumps(plan))
        install.discard(self.store,plan['package_token'])
        self.assertFalse(install.package_path(self.store,plan['package_token']).exists())

    def test_install_registers_and_selects_verified_site(self):
        plan=self.stage();identifier=self.job(plan);install.run(self.store,identifier)
        job=install.current(self.store)
        self.assertEqual(job['status'],'succeeded')
        site=registry.active(self.store);self.assertEqual(site.id,'site-unit');self.assertTrue(site.managed)
        self.assertEqual(job['result_site_id'],site.id)
        self.assertTrue((self.local/site.instance/'import-receipt.json').is_file())
        self.assertFalse(install.package_path(self.store,plan['package_token']).exists())

    def test_existing_site_is_opened_without_import_or_docker_preflight(self):
        plan=self.stage();install.run(self.store,self.job(plan))
        site=registry.active(self.store);note=self.local/site.instance/'editorial-note';note.write_text('keep my edits')
        with patch.object(install,'docker_ready',side_effect=AssertionError('No Docker needed')):
            plan=self.stage();self.assertEqual(plan['existing_site_id'],site.id)
            identifier=self.job(plan)
            with patch.object(install,'import_package') as importer:install.run(self.store,identifier)
            importer.assert_not_called()
        self.assertEqual(note.read_text(),'keep my edits');self.assertEqual(install.current(self.store)['status'],'succeeded')

    def test_invalid_or_legacy_package_is_rejected_without_target(self):
        for version in (1,2):
            folder=self.root/('bad-'+str(version));folder.mkdir()
            archive=self.fixture.package(folder,version=version,mutate=None if version==1 else lambda files:files.update({'manifest.sig':b'broken'}))
            with self.subTest(version=version),self.assertRaises(install.InstallError):
                install.stage(self.store,io.BytesIO(archive.read_bytes()),archive.stat().st_size)
        self.factory.assert_not_called();self.assertEqual(list((self.store/'site-inbox').glob('*.wpstudio')),[])

    def test_archive_cannot_change_after_review(self):
        plan=self.stage();path=install.package_path(self.store,plan['package_token']);path.write_bytes(path.read_bytes()+b'changed')
        with patch.object(install.subprocess,'Popen') as spawn,self.assertRaises(install.InstallError):install.launch(self.store,plan['package_token'])
        spawn.assert_not_called();self.factory.assert_not_called()

    def test_failure_keeps_previous_selection_and_hides_internal_error(self):
        previous=self.factory(site_config.DEFAULT.instance);previous.state.mkdir()
        (previous.state/'site.json').write_text(json.dumps(site_config.DEFAULT.as_dict()))
        (previous.state/'import-receipt.json').write_text(json.dumps({'project_id':'11111111-1111-4111-8111-111111111111','signature_verified':True,'trusted_key_sha256':digest(self.fixture.public.read_bytes())}))
        registry.register(self.store,site_config.DEFAULT.instance)
        before=(previous.state/'site.json').read_bytes();plan=self.stage();identifier=self.job(plan)
        with patch.object(install,'import_package',side_effect=RuntimeError('private-diagnostic-path')):install.run(self.store,identifier)
        self.assertEqual(install.current(self.store)['status'],'failed')
        self.assertNotIn('private-diagnostic-path',install.safe(install.current(self.store))['error'])
        self.assertEqual(registry.active(self.store).id,site_config.DEFAULT.id)
        self.assertEqual((previous.state/'site.json').read_bytes(),before)

    def test_racing_existing_instance_is_never_stopped_or_overwritten(self):
        plan=self.stage();identifier=self.job(plan)
        target=self.factory('starter-23f8f09dae394212');target.state.mkdir();target.envfile.write_text('other installation')
        with patch.object(install,'existing',return_value=None),patch.object(install,'import_package') as importer:
            install.run(self.store,identifier)
        importer.assert_not_called();target.compose.assert_not_called()
        self.assertEqual(target.envfile.read_text(),'other installation')
        self.assertEqual(install.current(self.store)['status'],'failed')

    def test_running_install_blocks_other_jobs_selection_and_discard(self):
        previous=self.factory(site_config.DEFAULT.instance);previous.state.mkdir()
        (previous.state/'site.json').write_text(json.dumps(site_config.DEFAULT.as_dict()))
        (previous.state/'import-receipt.json').write_text('{}');registry.register(self.store,previous.state.name)
        plan=self.stage();self.job(plan)
        for action,payload in [('refresh',{}),('select_site',{'id':site_config.DEFAULT.id})]:
            with self.subTest(action=action),self.assertRaises(ValueError):bridge.request(action,{'site_id':site_config.DEFAULT.id,**payload})
        with self.assertRaises(install.InstallError):install.discard(self.store,plan['package_token'])
        self.assertTrue(install.package_path(self.store,plan['package_token']).exists())

    def test_missing_docker_is_reported_before_installation(self):
        with patch.object(install,'docker_ready',return_value=False):
            plan=self.stage();self.assertFalse(plan['can_install']);self.assertIn('Docker',plan['requirement_message'])
            install.run(self.store,self.job(plan))
        self.assertEqual(install.current(self.store)['status'],'failed');self.factory.assert_not_called()

    def test_empty_app_state_still_allows_add_site(self):
        state=bridge.request('state')
        self.assertIsNone(state['project']['id']);self.assertEqual(state['sites'],[])
        self.assertFalse(state['project']['publication_available'])


if __name__=='__main__':unittest.main()
