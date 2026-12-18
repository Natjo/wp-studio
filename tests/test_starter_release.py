import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from contextlib import ExitStack

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import starter_release as release
import starter_cloud as cloud

OLD = {'release_id': 'starter-' + 'a' * 20, 'worker_version_id': '11111111-1111-4111-8111-111111111111',
       'config_hash': 'old', 'url': cloud.PUBLIC}
NEW = {**OLD, 'release_id': 'starter-' + 'b' * 20, 'worker_version_id': '22222222-2222-4222-8222-222222222222'}


class StarterReleaseTests(unittest.TestCase):
    def publication_attempt(self, point):
        with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
            folder = Path(temp) / 'starter-validated'; folder.mkdir(); runtime = SimpleNamespace(state=folder)
            (folder / 'entry.ts').write_text(cloud.entry_source())
            (folder / 'wrangler.json').write_text('{}')
            (folder / 'local-verification.json').write_text(json.dumps({'release_id': NEW['release_id'], 'status': 'verified', 'browser': 'passed'}))
            previous_date = {'published_at': '2026-01-01T12:00:00+00:00', 'worker_version_id': OLD['worker_version_id']}
            (folder / 'last-publication.json').write_text(json.dumps(previous_date))
            media = {'/media/a.png': {'key': 'starter/media/a.png', 'type': 'image/png'}} if point == 'media' else {}
            stack.enter_context(patch.object(release, 'directory', return_value=folder))
            stack.enter_context(patch.object(release, 'checked_bundle', return_value=(folder, {'release_id': NEW['release_id'], 'media': media})))
            stack.enter_context(patch.object(release, 'active', return_value=NEW if point == 'unchanged' else OLD))
            stack.enter_context(patch.object(release, 'http', return_value=(200, b'', {'X-Studio-Release': NEW['release_id'] if point == 'unchanged' else OLD['release_id']})))
            stack.enter_context(patch.object(release, 'save_receipt', return_value=NEW))
            stack.enter_context(patch.object(release.r2_sync, 'sync', side_effect=RuntimeError('R2 staging failed') if point in {'archive', 'media'} else None))
            rollback = stack.enter_context(patch.object(release, '_rollback'))
            verify = stack.enter_context(patch.object(release, 'verify', return_value={'status': 'verified'}, side_effect=None if point == 'success' else RuntimeError('Remote verification failed')))
            def provider(*args, **kwargs):
                if (point == 'media' and args[0] == 'r2') or (point == 'deploy' and args[0] == 'deploy' and '--dry-run' not in args):
                    raise RuntimeError('Provider failure')
                output = '' if point == 'ambiguous' else 'Current Version ID: ' + NEW['worker_version_id']
                return SimpleNamespace(stdout=output)
            stack.enter_context(patch.object(release, 'wrangler', side_effect=provider))
            if point == 'unchanged':
                result = release._publish(runtime, folder)
                self.assertTrue(result['unchanged'])
                self.assertEqual(json.loads((folder / 'last-publication.json').read_text()), previous_date)
                release.wrangler.assert_not_called()
            elif point == 'success':
                release._publish(runtime, folder)
                marker = json.loads((folder / 'last-publication.json').read_text())
                self.assertEqual(marker['worker_version_id'], NEW['worker_version_id'])
                self.assertNotEqual(marker['published_at'], previous_date['published_at'])
                self.assertEqual(json.loads((folder / 'deployment.json').read_text())['status'], 'deployed_verified')
            else:
                with self.assertRaises(RuntimeError): release._publish(runtime, folder)
                self.assertEqual(json.loads((folder / 'last-publication.json').read_text()), previous_date)
            return rollback.call_args_list, verify.call_count

    def test_same_release_checks_r2_without_redeploying_or_changing_date(self):
        rollback, checked = self.publication_attempt('unchanged')
        self.assertEqual(rollback, [])
        self.assertEqual(checked, 0)

    def test_only_a_verified_publication_records_a_new_date(self):
        rollback, checked = self.publication_attempt('success')
        self.assertEqual(rollback, [])
        self.assertEqual(checked, 1)

    def test_staging_failure_does_not_change_active_provider_version(self):
        rollback, checked = self.publication_attempt('media')
        self.assertEqual(rollback, [])
        self.assertEqual(checked, 0)

    def test_asset_archive_failure_does_not_deploy_or_update_publication_date(self):
        rollback, checked = self.publication_attempt('archive')
        self.assertEqual(rollback, [])
        self.assertEqual(checked, 0)

    def test_ambiguous_deployment_restores_previous_verified_version(self):
        rollback, checked = self.publication_attempt('deploy')
        self.assertEqual(rollback[0].args[1], OLD)
        self.assertEqual(checked, 0)

    def test_missing_provider_version_id_triggers_rollback(self):
        rollback, checked = self.publication_attempt('ambiguous')
        self.assertEqual(rollback[0].args[1], OLD)
        self.assertEqual(checked, 0)

    def test_failed_public_verification_triggers_rollback(self):
        rollback, checked = self.publication_attempt('verification')
        self.assertEqual(rollback[0].args[1], OLD)
        self.assertEqual(checked, 1)

    def test_failed_rollback_is_recorded_as_requiring_recovery(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / 'starter-validated'; folder.mkdir()
            with patch.object(release, 'checked_receipt', return_value=OLD), \
                 patch.object(release, 'directory', return_value=folder), \
                 patch.object(release, 'wrangler', side_effect=RuntimeError('Network failure')):
                with self.assertRaises(RuntimeError): release._rollback(SimpleNamespace(state=folder), OLD)
            self.assertEqual(json.loads((folder / 'deployment.json').read_text())['status'], 'recovery_required')

    def test_overlapping_operations_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = SimpleNamespace(state=Path(temp))
            with release.lock(runtime):
                with self.assertRaises(RuntimeError):
                    with release.lock(runtime): self.fail('Second lock acquired')
            with release.lock(runtime): pass

    def test_release_audit_uses_frozen_worker_even_when_current_code_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp); (bundle / 'public').mkdir()
            document = '<main><h1>Release conservée</h1></main>'
            (bundle / 'public/index.html').write_text(document)
            snapshot = b'export default { fetch() { return new Response("archive"); } };'
            data = {'public_origin': cloud.PUBLIC, 'pages': {'/': {'file': 'index.html', 'csp': cloud.csp(document), 'status': 200}},
                    'page_hashes': {'/': cloud.digest(document.encode())}, 'files': {}, 'media': {}, 'worker_hash': cloud.digest(snapshot)}
            data['release_id'] = 'starter-' + cloud.digest(cloud.json_bytes(data))[:20]
            (bundle / 'worker.ts').write_bytes(snapshot)
            (bundle / 'entry.ts').write_text(cloud.entry_source())
            (bundle / 'wrangler.json').write_bytes(cloud.json_bytes(cloud.configuration(bundle)))
            (bundle / 'release-data.json').write_bytes(cloud.json_bytes(data))
            with patch.object(cloud, 'WORKER', bundle / 'nonexistent-current-worker.ts'):
                self.assertEqual(cloud.audit(bundle)['release_id'], data['release_id'])
            (bundle / 'worker.ts').write_bytes(snapshot + b'// tampered')
            with self.assertRaises(RuntimeError): cloud.audit(bundle)


if __name__ == '__main__': unittest.main()
