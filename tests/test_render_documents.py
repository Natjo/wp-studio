from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import starter_cloud as cloud


class RenderDocumentsTests(unittest.TestCase):
    def test_parallel_render_preserves_order_content_and_expected_404(self):
        barrier = threading.Barrier(4)
        calls = []; mutex = threading.Lock()
        def fetch(url, expected=200):
            with mutex: calls.append((url, expected))
            if expected == 200: barrier.wait(timeout=5)
            return ('<main>' + url + '</main>').encode(), 'text/html'
        routes = {'/d/', '/b/', '/', '/c/'}
        with patch.object(cloud, 'fetch', side_effect=fetch):
            documents = cloud.render_documents('http://localhost:1234', routes, cloud.PUBLIC, {}, '/_studio/assets/test/')
        self.assertEqual(list(documents), sorted(routes) + ['/__404/'])
        self.assertIn(('http://localhost:1234/__studio_public_missing__/', 404), calls)
        self.assertEqual(len(calls), 5)

    def test_failed_or_non_html_route_aborts_export(self):
        for result in (RuntimeError('HTTP 500'), (b'invalid', 'application/json')):
            with self.subTest(result=result), patch.object(cloud, 'fetch', side_effect=result if isinstance(result, Exception) else None,
                                                          return_value=result):
                with self.assertRaises(RuntimeError):
                    cloud.render_documents('http://localhost:1234', {'/'}, cloud.PUBLIC, {}, '/_studio/assets/test/')

    def test_sequential_and_parallel_outputs_are_identical(self):
        def fetch(url, expected=200): return ('<main>' + url + '</main>').encode(), 'text/html'
        with patch.object(cloud, 'fetch', side_effect=fetch):
            arguments = ('http://localhost:1234', {'/', '/a/', '/b/'}, cloud.PUBLIC, {}, '/_studio/assets/test/')
            self.assertEqual(cloud.render_documents(*arguments, workers=1), cloud.render_documents(*arguments))


if __name__ == '__main__': unittest.main()
