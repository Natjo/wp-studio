import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import export_options
import studio_bridge as bridge
from starter_cloud import optimize_documents, csp


class HtmlMinifyTests(unittest.TestCase):
    def test_disabled_option_keeps_every_byte(self):
        source = {'/': '<html>\n   <!-- keep while disabled -->\n <p> hello </p></html>'}
        with patch.object(bridge.subprocess, 'run') as process:
            output, sizes = optimize_documents(source, False)
        process.assert_not_called()
        self.assertEqual(source, output)
        self.assertEqual(sizes['input_bytes'], sizes['output_bytes'])

    def test_sensitive_blocks_svg_inline_spaces_and_search_marker_are_preserved(self):
        blocks = ['<style> a { color: red }\n</style>',
                  '<script type="application/ld+json">\n {"name": "A  B"}\n</script>',
                  '<pre class="code">\n  a   b\n    c</pre>', '<textarea>\n  message   exact\n</textarea>',
                  '<svg viewBox="0 0 4 4"><svg><text xml:space="preserve"> a  b </text></svg></svg>']
        document = '<!doctype html>\n<html><head>' + ''.join(blocks[:2]) + '</head>\n<body>\n<!-- ordinary comment -->\n<p>Bonjour <strong>le monde</strong> !</p>' + ''.join(blocks[2:]) + '<!--STUDIO_SEARCH_MAIN--></body></html>'
        output, sizes = optimize_documents({'/': document}, True)
        for block in blocks: self.assertIn(block, output['/'])
        self.assertIn('Bonjour <strong>le monde</strong> !', output['/'])
        self.assertIn('<!--STUDIO_SEARCH_MAIN-->', output['/'])
        self.assertNotIn('ordinary comment', output['/'])
        self.assertNotIn('STUDIO_RAW_', output['/'])
        self.assertEqual(csp(document), csp(output['/']))
        self.assertLess(sizes['output_bytes'], sizes['input_bytes'])
        repeated, _ = optimize_documents(output, True)
        self.assertEqual(output, repeated)

    def test_minifier_failure_stops_export(self):
        with patch.object(bridge.subprocess, 'run', return_value=SimpleNamespace(returncode=1)):
            with self.assertRaises(RuntimeError): optimize_documents({'/': '<html></html>'}, True)

    def test_local_preference_defaults_off_and_roundtrips(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = SimpleNamespace(state=Path(temp))
            self.assertEqual(export_options.read(runtime), {'minify_html': False})
            for enabled in [True, False]:
                export_options.save(runtime, enabled)
                self.assertEqual(export_options.read(runtime), {'minify_html': enabled})
            with self.assertRaises(ValueError): export_options.save(runtime, 1)

    def test_frontend_accepts_only_boolean_and_no_remote_or_file_parameters(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(bridge, 'runtime', return_value=SimpleNamespace(state=Path(temp))), \
             patch.object(bridge.subprocess, 'Popen') as spawn:
            for payload in [{'enabled': 1}, {'enabled': 'true'}, {'enabled': True, 'path': '/tmp/other'}, {'enabled': True, 'zone_id': 'a' * 32}]:
                with self.assertRaises(ValueError): bridge.launch('set_html_minify', payload)
            spawn.assert_not_called()

    def test_preference_job_persists_without_network_or_publication(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = SimpleNamespace(state=Path(temp) / 'project')
            with patch.object(bridge, 'STORE', Path(temp) / 'studio'), patch.object(bridge, 'runtime', return_value=runtime), \
                 patch.object(bridge, 'refresh') as refresh, patch.object(bridge, '_publish') as publish, \
                 patch.object(bridge.settings, 'credentials') as credentials:
                bridge.setup(); identifier = 'a' * 24
                path = bridge.STORE / 'jobs' / (identifier + '.json')
                bridge.write_state(path, {'id': identifier, 'pid': os.getpid(), 'action': 'set_html_minify',
                    'payload': {'enabled': True}, 'status': 'queued'})
                bridge.write_state(bridge.STORE / 'prepared.json', {'previous': True})
                bridge.run_job(identifier)
                self.assertEqual(export_options.read(runtime), {'minify_html': True})
                self.assertEqual(bridge.read_json(path)['status'], 'succeeded')
                self.assertFalse((bridge.STORE / 'prepared.json').exists())
                refresh.assert_not_called(); publish.assert_not_called(); credentials.assert_not_called()


if __name__ == '__main__': unittest.main()
