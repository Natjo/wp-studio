import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import site_config
import site_registry as registry
import studio_bridge as bridge


class SiteRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name); self.local = self.root / '.local'; self.store = self.local / 'studio'
        self.a = site_config.DEFAULT
        value = self.a.as_dict(); value.update(id='site-b', instance='starter-site-b', name='Site B')
        value['cloudflare'].update(worker_name='worker-b', media_bucket='bucket-b', public_origin='https://worker-b.example.workers.dev')
        self.b = site_config.parse(value)
        for site in (self.a, self.b):
            folder = self.local / site.instance; folder.mkdir(parents=True)
            (folder / 'site.json').write_text(json.dumps(site.as_dict()))
            (folder / 'import-receipt.json').write_text('{}')
        for patcher in (patch.object(registry, 'LOCAL', self.local), patch.object(bridge, 'ROOT', self.root), patch.object(bridge, 'STORE', self.store)):
            patcher.start(); self.addCleanup(patcher.stop)
        def runtime(instance):
            return SimpleNamespace(state=self.local / instance, url='http://127.0.0.1:' + ('10001' if instance == self.a.instance else '10002'))
        self.runtime_patch = patch.object(bridge, 'StarterRuntime', side_effect=runtime); self.runtime_patch.start(); self.addCleanup(self.runtime_patch.stop)

    def register_b(self):
        registry.read(self.store)
        registry.register(self.store, self.b.instance)

    def test_first_explicit_registration_does_not_require_the_demo_site(self):
        (self.local / self.a.instance / 'import-receipt.json').unlink()
        registry.register(self.store, self.b.instance)
        self.assertEqual(registry.active(self.store), self.b)
        self.assertEqual(len(registry.sites(self.store)), 1)

    def test_environment_buttons_only_expose_configured_registered_targets(self):
        self.register_b()
        links={'local':self.a.id,'prod':self.b.id,'recette':'not-installed'}
        for site,environment in ((self.a,'local'),(self.b,'prod')):
            value=site.as_dict();value.update(environment=environment,environments=links)
            (self.local/site.instance/'site.json').write_text(json.dumps(value))
        selected=registry.active(self.store)
        projects,environments=registry.navigation(self.store,selected)
        self.assertEqual(len(projects),1)
        self.assertEqual(environments,[{'name':'local','site_id':self.a.id},{'name':'prod','site_id':self.b.id}])
        bridge.request('select_site',{'id':self.b.id,'site_id':self.a.id})
        projects,environments=registry.navigation(self.store,registry.active(self.store))
        self.assertEqual(projects[0]['id'],self.b.id)
        self.assertEqual(len(environments),2)

    def test_registration_and_selection_are_persistent_and_do_not_create_services(self):
        self.assertEqual(registry.active(self.store), self.a)
        self.register_b(); self.assertEqual(len(registry.sites(self.store)), 2)
        self.assertEqual(bridge.request('select_site', {'id': self.b.id, 'site_id': self.a.id}), {'site_id': self.b.id})
        self.assertEqual(registry.active(self.store), self.b)
        link = bridge.request('link', {'target': 'public', 'site_id': self.b.id})
        self.assertEqual(link['url'], self.b.public_origin)
        self.assertEqual(bridge.request('link', {'target': 'local'})['url'], 'http://127.0.0.1:10002')
        bridge.request('select_site', {'id': self.a.id, 'site_id': self.b.id})
        self.assertEqual(bridge.request('link', {'target': 'public'})['url'], self.a.public_origin)

    def test_registration_refuses_shared_destinations_and_uninstalled_paths(self):
        value = self.b.as_dict(); value['cloudflare']['media_bucket'] = self.a.media_bucket
        (self.local / self.b.instance / 'site.json').write_text(json.dumps(value))
        with self.assertRaises(RuntimeError): self.register_b()
        for name in ('../escape', 'starter-absent'):
            with self.assertRaises(RuntimeError): registry.register(self.store, name)
        self.assertEqual(registry.active(self.store).id, self.a.id)

    def test_old_screen_cannot_publish_or_open_links_for_newly_selected_site(self):
        self.register_b(); bridge.request('select_site', {'id': self.b.id})
        with patch.object(bridge, 'launch') as launch:
            for action, payload in [('publish', {}), ('link', {'target': 'public'}), ('install_update', {'package_token': 'a' * 24})]:
                with self.assertRaises(ValueError): bridge.request(action, {**payload, 'site_id': self.a.id})
            launch.assert_not_called()

    def test_jobs_and_package_tokens_are_isolated_by_site(self):
        self.register_b()
        with bridge.project_context(self.a):
            bridge.setup(); a_package = bridge.package_path({'package_token': 'a' * 24})
            bridge.write_state(bridge.storage() / 'current-job.json', {'id': 'b' * 24})
            bridge.write_state(bridge.storage() / 'jobs' / ('b' * 24 + '.json'), {'id': 'b' * 24, 'status': 'succeeded', 'action': 'publish'})
            self.assertIsNotNone(bridge.current_job())
        with bridge.project_context(self.b):
            bridge.setup(); self.assertIsNone(bridge.current_job())
            self.assertNotEqual(a_package, bridge.package_path({'package_token': 'a' * 24}))
        with bridge.project_context(self.a): self.assertIsNotNone(bridge.current_job())

    def test_running_operation_blocks_switching_and_spawned_job_is_pinned(self):
        self.register_b()
        with patch.object(bridge, 'current_job', return_value={'status': 'running'}):
            with self.assertRaises(ValueError): bridge.request('select_site', {'id': self.b.id})
        self.assertEqual(registry.active(self.store), self.a)
        with patch.object(bridge.technical, 'status', return_value={'recovery_required':False}), patch.object(bridge.subprocess, 'Popen', return_value=SimpleNamespace(pid=123)) as spawn:
            job = bridge.request('refresh', {'site_id': self.a.id})
            command = spawn.call_args.args[0]
            self.assertEqual(command[-2:], ['--site-id', self.a.id])
            stored = json.loads((self.store / 'jobs' / (job['id'] + '.json')).read_text())
            self.assertEqual((stored['site_id'], stored['instance']), (self.a.id, self.a.instance))

    def test_profiles_are_stable_distinct_and_keep_the_existing_login(self):
        self.register_b()
        a = bridge.request('link', {'target': 'admin'})
        bridge.request('select_site', {'id': self.b.id})
        b = bridge.request('link', {'target': 'admin'})
        self.assertEqual(a['wordpress_profile'], '73a71000000040008000000000000003')
        self.assertNotEqual(a['wordpress_profile'], b['wordpress_profile'])
        self.assertEqual(b['wordpress_profile'], bridge.request('link', {'target': 'admin'})['wordpress_profile'])

    def test_foreign_job_cannot_run_in_another_project_even_with_matching_pid(self):
        self.register_b()
        import os
        with bridge.project_context(self.b):
            bridge.setup(); identifier = 'c' * 24
            bridge.write_state(bridge.storage() / 'jobs' / (identifier + '.json'), {'id': identifier, 'pid': os.getpid(),
                'status': 'queued', 'site_id': self.a.id, 'instance': self.a.instance})
            with self.assertRaises(ValueError): bridge.run_job(identifier)

    def test_parallel_requests_keep_their_own_project_context(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        self.register_b(); barrier = Barrier(2)
        def inspect(site):
            with bridge.project_context(site):
                barrier.wait(timeout=5)
                return bridge.runtime().state.name, str(bridge.package_path({'package_token':'d' * 24}))
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(inspect, self.a); b = pool.submit(inspect, self.b)
            result_a, result_b = a.result(), b.result()
        self.assertEqual(result_a[0], self.a.instance); self.assertEqual(result_b[0], self.b.instance)
        self.assertNotEqual(result_a[1], result_b[1]); self.assertIsNone(bridge.PROJECT.get())

    def test_mutation_without_project_identity_is_rejected(self):
        with patch.object(bridge, 'launch') as launch:
            with self.assertRaises(ValueError): bridge.request('publish', {})
            launch.assert_not_called()

    def test_staged_upload_rejects_a_stale_project(self):
        import io
        self.register_b(); bridge.request('select_site', {'id': self.b.id})
        with patch.object(bridge, 'stage_package') as stage:
            with self.assertRaises(ValueError): bridge.stage_for_active(io.BytesIO(b'x'), 1, self.a.id)
            stage.assert_not_called()


if __name__ == '__main__': unittest.main()
