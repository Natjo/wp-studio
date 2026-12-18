from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import starter_cloud as cloud


class BehaviourTests(unittest.TestCase):
    def provider(self, url, method='GET'):
        if method == 'POST': return 405, b'', {'Allow': 'GET, HEAD'}
        if method == 'HEAD': return 200, b'', {}
        query = urlsplit(url).query
        if query == 's=Actualit%C3%A9': return 200, 'Actualité Studio 5'.encode(), {}
        if query.startswith('s=%3Cscript'): return 200, b'&lt;script&gt;', {}
        if urlsplit(url).path == '/recherche/': return 400, b'', {}
        return 404, b'', {}

    def test_sequential_and_parallel_run_every_probe(self):
        for workers in (1, 8):
            with patch.object(cloud, 'http', side_effect=self.provider) as http:
                self.assertEqual(cloud.verify_behaviour('https://example.test', workers), [])
                self.assertEqual(http.call_count, 17)

    def test_parallel_checks_still_reject_private_access_and_unsafe_search(self):
        for target in ('/wp-admin/', '/recherche/?s=%3Cscript%3Ealert%281%29%3C%2Fscript%3E'):
            def provider(url, method='GET'):
                if url.endswith(target): return 200, b'<script>alert(1)</script>', {}
                return self.provider(url, method)
            with self.subTest(target=target), patch.object(cloud, 'http', side_effect=provider):
                with self.assertRaises(RuntimeError): cloud.verify_behaviour('https://example.test')


if __name__ == '__main__': unittest.main()
