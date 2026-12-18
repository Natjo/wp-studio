"""Fail-closed export checks, independent of Docker and WordPress."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from static_build import Document, References, audit, css_rewrite, digest, page_file, public_origin, safe_path, scan_bytes


class StaticExportTests(unittest.TestCase):
    def refs(self, assets=None, files=None):
        return References('http://127.0.0.1:8787', 'https://studio-demo.example', '/actualites/',
                          ['/', '/actualites/', '/actualites/page/2/'], assets=assets, files=files)

    def test_paths_and_origin_cannot_escape(self):
        for path in ['/../secret', '/%2e%2e/secret', '/%252e%252e/secret', '/a\\b', '//a', '/a/./b']:
            with self.subTest(path=path), self.assertRaises(RuntimeError):
                safe_path(path)
        for origin in ['http://example.org', 'https://localhost', 'https://demo.code', 'https://user:pass@example.org', 'https://example.org/path']:
            with self.subTest(origin=origin), self.assertRaises(RuntimeError):
                public_origin(origin)
        self.assertEqual(page_file('/'), 'index.html')

    def test_url_rewrite_collects_all_responsive_images(self):
        assets = set()
        parser = Document(self.refs(assets), 'https://studio-demo.example/actualites/')
        parser.feed('<head></head><a href="http://127.0.0.1:8787/actualites/page/2/">Suite</a>'
                    '<img src="/wp-content/uploads/a.png" srcset="/wp-content/uploads/a.png 300w, /wp-content/uploads/b.png 640w">')
        output = ''.join(parser.output)
        self.assertNotIn('127.0.0.1', output)
        self.assertIn('href="/actualites/page/2/"', output)
        self.assertIn('rel="canonical"', output)
        self.assertEqual(assets, {'/wp-content/uploads/a.png', '/wp-content/uploads/b.png'})

    def test_dynamic_or_unknown_links_are_rejected(self):
        for url in ['/wp-json/wp/v2/news', '/?s=test', '/unlisted/', 'javascript:alert(1)', 'https://third-party.example/a']:
            with self.subTest(url=url), self.assertRaises(RuntimeError):
                self.refs()(url)
        for tag in ['<form>', '<iframe src="/">', '<script>alert(1)</script>', '<a onclick="send()">']:
            with self.subTest(tag=tag), self.assertRaises(RuntimeError):
                Document(self.refs()).feed(tag)

    def test_asset_contract_blocks_php_and_unhandled_queries(self):
        for value in ['/wp-config.php', '/wp-content/uploads/file.php', '/wp-content/uploads/a.png?token=secret']:
            with self.subTest(value=value), self.assertRaises(RuntimeError):
                self.refs(set())(value, asset=True)
        self.assertEqual(self.refs(set())('/wp-content/uploads/a.png?ver=1', asset=True), '/wp-content/uploads/a.png')

    def test_css_dependencies_are_checked(self):
        assets = set()
        text = css_rewrite('a{background:url("/wp-content/uploads/a.png")}', lambda url: self.refs(assets)(url, asset=True))
        self.assertIn('/wp-content/uploads/a.png', text)
        self.assertEqual(assets, {'/wp-content/uploads/a.png'})
        with self.assertRaises(RuntimeError):
            css_rewrite('@import "missing.css";', lambda url: url)

    def test_private_markers_secrets_and_local_addresses_are_rejected(self):
        for data in [b'STUDIO_DRAFT_SENTINEL', b'STUDIO_PRIVATE_SENTINEL', b'<?php echo 1;',
                     b'http://127.0.0.1:8787/a', b'http://localhost/a', b'/wp-admin/', b'SECRET_VALUE']:
            with self.subTest(data=data), self.assertRaises(RuntimeError):
                scan_bytes(data, [b'SECRET_VALUE'])

    def fixture(self, root):
        files = {'index.html': b'<!doctype html><head></head><a href="/">Accueil</a>',
                 '404.html': b'<h1>Introuvable</h1>', 'robots.txt': b'User-agent: *\nDisallow: /\n',
                 'sitemap.xml': b'<?xml version="1.0"?><urlset></urlset>'}
        for name, data in files.items():
            (root / name).write_bytes(data)
        return {'public_origin': 'https://studio-demo.example', 'routes': ['/'], 'assets': [],
                'files': {name: {'sha256': digest(data), 'size': len(data)} for name, data in files.items()}}

    def test_audit_rejects_file_injection_and_tampering(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = self.fixture(root)
            self.assertTrue(audit(root, manifest)['passed'])
            (root / 'wp-config.php').write_text('private')
            with self.assertRaises(RuntimeError):
                audit(root, manifest)
            (root / 'wp-config.php').unlink()
            (root / 'index.html').write_text('tampered')
            with self.assertRaises(RuntimeError):
                audit(root, manifest)

    def test_audit_checks_references_even_if_hash_is_updated(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = self.fixture(root)
            data = b'<img src="/wp-content/uploads/missing.png">'
            (root / 'index.html').write_bytes(data)
            manifest['files']['index.html'] = {'sha256': digest(data), 'size': len(data)}
            with self.assertRaises(RuntimeError):
                audit(root, manifest)

    def test_audit_rejects_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            manifest = self.fixture(root)
            (root / 'alias').symlink_to(root / 'index.html')
            with self.assertRaises(RuntimeError):
                audit(root, manifest)


if __name__ == '__main__':
    unittest.main()
