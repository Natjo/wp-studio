import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import prepared_publication as prepared
import starter_release as release


class PreparedPublicationTests(unittest.TestCase):
    def test_inputs_invalidate_content_code_options_and_tooling(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); content = root / 'wp-content'; state = root / 'state'; state.mkdir()
            for name in ('themes', 'plugins', 'mu-plugins'): (content / name).mkdir(parents=True)
            (root / 'prototype/starter').mkdir(parents=True); (root / 'scripts').mkdir()
            (root / 'cloud/starter-worker/src').mkdir(parents=True)
            (root / 'package.json').write_text('{}'); (root / 'package-lock.json').write_text('{}'); (root / 'prototype/starter/source.json').write_text('{}')
            theme = content / 'themes/index.php'; theme.write_text('first')
            report = {'content_revision': 'a', 'runtime': {'wordpress': '6'}}
            runtime = SimpleNamespace(content=content, state=state, url='http://localhost:1234', report=Mock(side_effect=lambda: report))
            with patch.object(prepared, 'ROOT', root):
                original = prepared.inputs(runtime)
                self.assertEqual(original, prepared.inputs(runtime))
                theme.write_text('second'); self.assertNotEqual(original, prepared.inputs(runtime)); theme.write_text('first')
                report['content_revision'] = 'b'; self.assertNotEqual(original, prepared.inputs(runtime)); report['content_revision'] = 'a'
                (state / 'export-options.json').write_text(json.dumps({'minify_html': True}))
                self.assertNotEqual(original, prepared.inputs(runtime)); (state / 'export-options.json').unlink()
                (root / 'scripts/export.py').write_text('new exporter'); self.assertNotEqual(original, prepared.inputs(runtime))

    def test_reuse_requires_matching_inputs_audit_and_complete_browser_proof(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp); runtime = SimpleNamespace(state=folder)
            data = {'release_id': 'starter-' + 'a' * 20, 'source_revision': 'revision'}
            marker = {'release': data['release_id'], 'source_revision': 'revision', 'input_fingerprint': 'fingerprint'}
            proof = folder / 'local-verification.json'
            proof.write_text(json.dumps({**data, 'status': 'verified', 'browser': 'passed'}))
            with patch.object(release, 'checked_bundle', return_value=(folder, data)):
                self.assertEqual(prepared.reusable(runtime, marker, 'fingerprint'), (folder, data))
                self.assertIsNone(prepared.reusable(runtime, marker, 'changed'))
                proof.write_text(json.dumps({**data, 'status': 'verified'}))
                self.assertIsNone(prepared.reusable(runtime, marker, 'fingerprint'))
            with patch.object(release, 'checked_bundle', side_effect=RuntimeError('tampered')):
                self.assertIsNone(prepared.reusable(runtime, marker, 'fingerprint'))


if __name__ == '__main__': unittest.main()
