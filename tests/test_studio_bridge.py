import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest.mock import patch
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import studio_bridge as bridge
import studio_server as server


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.store = Path(self.temp.name) / 'studio'
        self.patch = patch.object(bridge, 'STORE', self.store); self.patch.start(); self.addCleanup(self.patch.stop)

    def test_in_progress_deployment_is_not_a_recovery_failure(self):
        cached = {'active_version': 'a', 'online': {'status': 'live'}}
        job = {'action': 'publish', 'status': 'running'}
        for status in ('deployment_in_progress', 'deployed_pending_verification', 'rollback_pending_verification'):
            deployment = {'worker_version_id': 'a', 'status': status}
            self.assertNotEqual(bridge.online_status(deployment, cached, job)['status'], 'recovery_required')
            self.assertEqual(bridge.online_status(deployment, cached, {**job, 'status': 'failed'})['status'], 'recovery_required')
        self.assertEqual(bridge.online_status({'worker_version_id': 'a', 'status': 'deployed_verified'}, cached, None)['status'], 'live')

    def test_last_publication_ignores_newer_failed_deployments(self):
        r = SimpleNamespace(state=Path(self.temp.name))
        versions = [
            {'version': 'failed', 'verified': False, 'created_at': '2026-12-16T15:00:00+00:00'},
            {'version': 'verified', 'verified': True, 'created_at': '2026-12-16T14:00:00+00:00'},
        ]
        self.assertEqual(bridge.last_publication(r, versions)['published_at'], '2026-12-16T14:00:00+00:00')
        self.assertIsNone(bridge.last_publication(r, []))

    def test_failed_publication_remains_visible_after_status_refresh(self):
        bridge.setup()
        publication = {'id': 'a' * 24, 'action': 'publish', 'status': 'failed', 'error': 'Version précédente restaurée.',
                       'started_at': '2026-12-16T12:00:00+00:00', 'payload': {'private': 'hidden'}}
        refresh = {'id': 'b' * 24, 'action': 'refresh', 'status': 'succeeded', 'started_at': '2026-12-16T13:00:00+00:00'}
        for job in [publication, refresh]: bridge.write_state(self.store / 'jobs' / (job['id'] + '.json'), job)
        bridge.write_state(self.store / 'current-job.json', {'id': refresh['id']})
        result = bridge.last_publication_job()
        self.assertEqual(result['id'], publication['id'])
        self.assertEqual(result['status'], 'failed')
        self.assertNotIn('payload', result)

    def test_recorded_publication_date_is_independent_of_status_refresh(self):
        r = SimpleNamespace(state=Path(self.temp.name))
        versions = [{'version': 'verified', 'verified': True, 'created_at': '2026-12-16T14:00:00+00:00'}]
        folder = bridge.directory(r)
        bridge.write_state(folder / 'last-publication.json', {'worker_version_id': 'verified', 'published_at': '2026-12-16T14:01:00+00:00'})
        bridge.write_state(self.store / 'snapshot.json', {'checked_at': '2026-12-17T18:00:00+00:00'})
        self.assertEqual(bridge.last_publication(r, versions)['published_at'], '2026-12-16T14:01:00+00:00')

    def test_arbitrary_commands_and_non_object_payloads_are_rejected(self):
        for action, payload in [('shell', {}), ('publish', []), ('state', {'path': '/etc/passwd'}), ('link', {'target': 'file:///etc/passwd'})]:
            with self.assertRaises(ValueError): bridge.request(action, payload)

    def test_selected_package_is_private_and_never_uses_frontend_paths(self):
        plan = {'version': '2.0', 'changed_files': 2, 'removed_files': 0}
        with patch.object(bridge, 'runtime'), patch.object(bridge.technical, 'inspect_update', return_value=plan):
            result = bridge.stage_package(io.BytesIO(b'package'), 7)
        path = bridge.package_path({'package_token': result['package_token']})
        self.assertEqual(path.read_bytes(), b'package')
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(str(self.store), json.dumps(result))
        for payload in [{'path': str(path)}, {'package_token': '../escape'}, {'package_token': 'a' * 24, 'path': '/tmp/site'}]:
            with self.assertRaises(ValueError): bridge.package_path(payload)

    def test_invalid_or_incomplete_upload_is_removed(self):
        with patch.object(bridge, 'runtime'), patch.object(bridge.technical, 'inspect_update', side_effect=RuntimeError('invalid')):
            for content, size in [(b'bad', 3), (b'partial', 99)]:
                with self.assertRaises((ValueError, RuntimeError)): bridge.stage_package(io.BytesIO(content), size)
        self.assertEqual(list((self.store / 'technical-inbox').iterdir()), [])

    def test_install_job_uses_staged_package_and_never_publishes(self):
        bridge.setup(); identifier = 'a' * 24; token = 'b' * 24
        path = self.store / 'jobs' / (identifier + '.json')
        bridge.write_state(path, {'id': identifier, 'pid': os.getpid(), 'action': 'install_update',
                                 'payload': {'package_token': token}, 'status': 'queued'})
        runtime = SimpleNamespace(state=Path(self.temp.name))
        with patch.object(bridge, 'runtime', return_value=runtime), patch.object(bridge.technical, 'apply_update') as install, \
             patch.object(bridge, 'refresh'), patch.object(bridge, '_publish') as publish:
            bridge.run_job(identifier)
        self.assertEqual(install.call_args.args, (runtime, bridge.package_path({'package_token': token})))
        publish.assert_not_called()
        self.assertEqual(bridge.read_json(path)['status'], 'succeeded')

    def test_recovery_blocks_other_jobs(self):
        runtime = SimpleNamespace(state=Path(self.temp.name))
        with patch.object(bridge, 'runtime', return_value=runtime), \
             patch.object(bridge.technical, 'status', return_value={'recovery_required': True}), patch.object(bridge.subprocess, 'Popen') as spawn:
            for action in ['publish', 'start', 'stop', 'install_update', 'undo_update']:
                with self.assertRaises(ValueError): bridge.launch(action, {})
            spawn.assert_not_called()

    def test_parallel_jobs_do_not_spawn_a_second_publisher(self):
        with patch.object(bridge, 'runtime', return_value=SimpleNamespace(state=Path(self.temp.name))), patch.object(bridge, 'current_job', return_value={'status': 'running'}), patch.object(bridge.subprocess, 'Popen') as spawn:
            with self.assertRaises(ValueError): bridge.request('publish')
            spawn.assert_not_called()

    def test_rollback_rejects_extra_parameters_and_unknown_versions(self):
        with patch.object(bridge, 'runtime', return_value=SimpleNamespace(state=Path(self.temp.name))), patch.object(bridge, 'history', return_value=[]):
            for payload in [{'version': '11111111-1111-4111-8111-111111111111', 'path': '/tmp/arbitrary'}, {'version': '../elsewhere'}]:
                with self.assertRaises(ValueError): bridge.launch('rollback', payload)

    def test_failed_job_reports_no_secret_and_never_reports_success(self):
        bridge.setup(); identifier = 'a' * 24
        path = self.store / 'jobs' / (identifier + '.json')
        bridge.write_state(path, {'id': identifier, 'pid': os.getpid(), 'action': 'prepare', 'payload': {}, 'status': 'queued'})
        with patch.object(bridge, 'runtime', return_value=SimpleNamespace(state=Path(self.temp.name))), \
             patch.object(bridge, 'build', side_effect=RuntimeError('sensitive-fixture-password')), \
             patch.object(bridge, 'refresh'), redirect_stderr(io.StringIO()):
            bridge.run_job(identifier)
        result = bridge.safe_job(json.loads(path.read_text()))
        self.assertEqual(result['status'], 'failed')
        self.assertNotIn('sensitive-fixture-password', json.dumps(result))
        self.assertNotIn('payload', result)
        self.assertNotIn('pid', result)


class LocalServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = server.Server(0); cls.origin = cls.server.origin
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True); cls.thread.start()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown(); cls.server.server_close(); cls.thread.join()
    def http(self, path, headers=None, value=None, method=None):
        body = json.dumps(value).encode() if value is not None else None
        req = urllib.request.Request(self.origin + path, data=body, headers=headers or {}, method=method)
        try: result = urllib.request.urlopen(req, timeout=3)
        except urllib.error.HTTPError as error: result = error
        with result: return result.status, result.read(), result.headers
    def valid_headers(self):
        return {'Origin': self.origin, 'Content-Type': 'application/json', 'X-Studio-Token': self.server.token}

    def test_host_rebinding_and_cross_origin_requests_are_rejected(self):
        for headers in [{'Host': 'attacker.example'}, {'Origin': 'https://attacker.example'}]:
            self.assertEqual(self.http('/api/state', headers)[0], 403)
        with patch.object(server, 'request') as request:
            for headers in [{}, {'Origin': 'https://attacker.example', 'X-Studio-Token': self.server.token}, {'Origin': self.origin}]:
                self.assertEqual(self.http('/api/action', headers, {'action': 'publish', 'payload': {}})[0], 403)
            request.assert_not_called()

    def test_authenticated_loopback_action_reaches_only_the_closed_bridge(self):
        with patch.object(server, 'request', return_value={'status': 'queued'}) as request:
            code, body, headers = self.http('/api/action', self.valid_headers(), {'action': 'prepare', 'payload': {}})
            self.assertEqual(code, 200); self.assertTrue(json.loads(body)['ok'])
            request.assert_called_once_with('prepare', {})
            self.assertIsNone(headers.get('Access-Control-Allow-Origin'))
            self.assertEqual(headers['X-Frame-Options'], 'DENY')

    def test_static_host_never_serves_private_files(self):
        for path in ['/../.local/starter-validated/admin-password', '/.local/studio/snapshot.json', '/scripts/studio_bridge.py']:
            self.assertEqual(self.http(path)[0], 404)
        self.assertEqual(self.http('/api/action', {**self.valid_headers(), 'Content-Type': 'text/plain'}, {'action': 'prepare', 'payload': {}})[0], 415)
        self.assertEqual(self.http('/api/action', self.valid_headers(), {'action': 'prepare', 'payload': {}, 'shell': 'anything'})[0], 409)

    def test_binary_upload_requires_session_and_rejects_bad_size(self):
        headers = {**self.valid_headers(), 'Content-Type': 'application/octet-stream'}
        with patch.object(server, 'stage_for_active', return_value={'version': '2'}) as stage:
            self.assertEqual(self.http('/api/technical-package', {}, {'package': 'x'})[0], 403)
            self.assertEqual(self.http('/api/technical-package', self.valid_headers(), {'package': 'x'})[0], 415)
            self.assertEqual(self.http('/api/technical-package', {**headers, 'Content-Length': str(bridge.MAX_TOTAL + 1)}, method='POST')[0], 413)
            stage.assert_not_called()
            code, body, _ = self.http('/api/technical-package', headers, {'package': 'x'})
            self.assertEqual(code, 200); self.assertTrue(json.loads(body)['ok'])
            stage.assert_called_once()


if __name__ == '__main__': unittest.main()
