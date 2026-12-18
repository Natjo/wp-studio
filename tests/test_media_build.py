import copy
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from media_build import derive_public, solid_png
from static_build import audit, digest


class MediaBuildTests(unittest.TestCase):
    def fixture(self, root):
        public = root / 'public'
        public.mkdir()
        files = {'index.html': '<h1>Actualité 1</h1><img src="/wp-content/uploads/demo.png" srcset="/wp-content/uploads/demo.png 640w">'.encode(),
                 '404.html': b'<h1>Introuvable</h1>', 'robots.txt': b'User-agent: *\nDisallow: /\n',
                 'sitemap.xml': b'<?xml version="1.0"?><urlset></urlset>',
                 'wp-content/uploads/demo.png': solid_png(640, 360, (115, 98, 183))}
        for name, data in files.items():
            path = public / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        manifest = {'release_id': 'static-demo', 'public_origin': 'https://studio-demo.example', 'routes': ['/'],
                    'assets': ['/wp-content/uploads/demo.png'],
                    'files': {name: {'sha256': digest(data), 'size': len(data)} for name, data in files.items()}}
        projection = {'posts': [{'id': 11, 'date_gmt': '2026-01-01', 'title': {'rendered': 'Actualité 1'}}]}
        return manifest, projection

    def save(self, root, files, media):
        for prefix, payloads in [('public', files), ('media', media)]:
            for name, data in payloads.items():
                path = root / prefix / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)

    def test_r2_graph_has_no_uploads_copy_and_preserves_responsive_images(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, projection = self.fixture(root)
            files, media, graph, result, change = derive_public(root, manifest, projection, 'r2')
            self.assertNotIn('wp-content/uploads/demo.png', files)
            self.assertEqual(len(media), 1)
            url = next(iter(graph['external_assets']))
            self.assertEqual(files['index.html'].count(url.encode()), 2)
            self.assertEqual(result, projection)
            self.assertIsNone(change)
            self.save(root / 'derived', files, media)
            self.assertTrue(audit(root / 'derived/public', graph, media_dir=root / 'derived/media')['passed'])

    def test_candidate_changes_html_api_and_media_without_editorial_writes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, projection = self.fixture(root)
            original = copy.deepcopy(projection)
            base = derive_public(root, manifest, projection, 'r2', 'base')
            candidate = derive_public(root, manifest, projection, 'r2', 'second')
            files, media, graph, result, change = candidate
            self.assertNotEqual(base[2]['release_id'], graph['release_id'])
            self.assertNotEqual(set(base[1]), set(media))
            self.assertEqual(projection, original)
            self.assertEqual(result['posts'][0]['title']['rendered'], change['after'])
            self.assertIn(change['after'].encode(), files['index.html'])
            self.assertNotIn(b'Version de test 2', (root / 'public/index.html').read_bytes())
            self.save(root / 'derived', files, media)
            audit(root / 'derived/public', graph, media_dir=root / 'derived/media')

    def test_missing_or_corrupted_external_media_blocks_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest, projection = self.fixture(root)
            files, media, graph, _, _ = derive_public(root, manifest, projection, 'r2')
            self.save(root / 'derived', files, media)
            with self.assertRaises(RuntimeError):
                audit(root / 'derived/public', graph)
            (root / 'derived/media' / next(iter(media))).write_bytes(b'corrupted')
            with self.assertRaises(RuntimeError):
                audit(root / 'derived/public', graph, media_dir=root / 'derived/media')


if __name__ == '__main__':
    unittest.main()
