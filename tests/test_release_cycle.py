from contextlib import ExitStack
import json
from pathlib import Path
from urllib.parse import urlsplit
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import release_cycle


class ReleaseFailureTests(unittest.TestCase):
    def verify_propagation(self, always_stale=False):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            projection = {'posts': [{'id': 1, 'title': {'rendered': 'Version attendue'}}]}
            (root / 'projection.json').write_text(json.dumps(projection))
            bodies = {'/': b'<h1>Version attendue</h1>', '/robots.txt': b'User-agent: *', '/sitemap.xml': b'<urlset/>'}
            manifest = {'routes': ['/'], 'assets': [], 'files': {
                'index.html': {'sha256': release_cycle.digest(bodies['/'])},
                'robots.txt': {'sha256': release_cycle.digest(bodies['/robots.txt'])},
                'sitemap.xml': {'sha256': release_cycle.digest(bodies['/sitemap.xml'])}}}
            stack.enter_context(patch.object(release_cycle, 'load_bundle', return_value=(root, {'public_origin': 'https://prototype.example'})))
            stack.enter_context(patch.object(release_cycle, 'public_manifest', return_value=manifest))
            stack.enter_context(patch.object(release_cycle.time, 'sleep'))
            root_calls = 0

            def provider(url):
                nonlocal root_calls
                path = urlsplit(url).path
                if path.startswith('/wp-json'):
                    return 200, json.dumps(projection['posts']).encode(), {'X-Studio-Release': 'cf-new'}
                if path == '/':
                    root_calls += 1
                    if always_stale or root_calls == 1:
                        return 200, b'<h1>Ancienne version</h1>', {}
                return 200, bodies[path], {}

            stack.enter_context(patch.object(release_cycle, 'http', side_effect=provider))
            return release_cycle.verify(object(), 'cf-new')

    def test_asset_propagation_is_waited_for_without_accepting_stale_html(self):
        result = self.verify_propagation()
        self.assertEqual(result['propagation_retries'], {'/': 1})

    def test_persistent_mismatch_is_rejected(self):
        with self.assertRaises(RuntimeError):
            self.verify_propagation(always_stale=True)

    def test_selecting_retained_release_updates_graph_and_removes_stale_r2_binding(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config_path = root / 'wrangler.local.json'
            config_path.write_text(json.dumps({'vars': {'RELEASE_ID': 'cf-second'},
                'assets': {'directory': '/second/public'}, 'r2_buckets': [{'binding': 'PUBLIC_MEDIA', 'bucket_name': 'local'}]}))
            with patch.object(release_cycle, 'paths', return_value=(root, config_path, None)), \
                 patch.object(release_cycle, 'load_bundle', return_value=(root / 'first', {'media_storage': 'assets'})), \
                 patch.object(release_cycle, 'remote_config') as remote:
                release_cycle.select(object(), 'cf-first')
            selected = json.loads(config_path.read_text())
            self.assertEqual(selected['vars']['RELEASE_ID'], 'cf-first')
            self.assertEqual(selected['assets']['directory'], str(root / 'first/public'))
            self.assertNotIn('r2_buckets', selected)
            self.assertEqual((root / 'current').read_text().strip(), 'cf-first')
            remote.assert_called_once()

    def run_failure(self, failure_at):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            root = Path(directory)
            config = {'vars': {'RELEASE_ID': 'cf-old'}}
            (root / 'wrangler.remote.json').write_text(json.dumps(config))
            old = {'worker_version_id': '11111111-1111-4111-8111-111111111111', 'release_id': 'cf-old', 'config': config}
            stack.enter_context(patch.object(release_cycle, 'paths', return_value=(root, None, None)))
            stack.enter_context(patch.object(release_cycle, 'resources', return_value=old))
            stack.enter_context(patch.object(release_cycle, 'save_receipt', return_value=old))
            stack.enter_context(patch.object(release_cycle, 'select'))
            stack.enter_context(patch.object(release_cycle, 'load_bundle', return_value=(root, {})))
            stack.enter_context(patch.object(release_cycle, 'public_manifest', return_value={}))
            restored = stack.enter_context(patch.object(release_cycle, 'activate_record'))
            rollback = stack.enter_context(patch.object(release_cycle, 'rollback'))
            calls = 0

            def provider(*args, **kwargs):
                nonlocal calls
                calls += 1
                if calls == failure_at:
                    raise RuntimeError('Défaillance du fournisseur simulée')
                return SimpleNamespace(stdout='')

            stack.enter_context(patch.object(release_cycle, 'wrangler', side_effect=provider))
            with self.assertRaises(RuntimeError):
                release_cycle.publish(object(), 'cf-new')
            return restored.call_args_list, rollback.call_args_list

    def test_import_failure_restores_local_active_record_without_rollback(self):
        restored, rolled_back = self.run_failure(1)
        self.assertEqual(len(restored), 1)
        self.assertEqual(restored[0].args[1]['release_id'], 'cf-old')
        self.assertEqual(rolled_back, [])

    def test_ambiguous_deployment_failure_restores_provider_version(self):
        restored, rolled_back = self.run_failure(3)
        self.assertEqual(restored, [])
        self.assertEqual(len(rolled_back), 1)
        self.assertEqual(rolled_back[0].args[1]['release_id'], 'cf-old')


if __name__ == '__main__':
    unittest.main()
