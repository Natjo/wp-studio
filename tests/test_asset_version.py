from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import asset_version as assets
from starter_cloud import PREFIX


class AssetVersionTests(unittest.TestCase):
    def files(self):
        return {PREFIX + 'js/app.js': ('runtime.p="' + PREFIX + '";import("./chunks/a.js");').encode(),
            PREFIX + 'js/chunks/a.js': b'export default "a";',
            PREFIX + 'css/app.css': b'@font-face{src:url(../fonts/a.woff2)}', PREFIX + 'fonts/a.woff2': b'font'}

    def test_graph_keeps_relative_dependencies_and_rewrites_absolute_public_path(self):
        files = self.files(); result, version = assets.version(files, PREFIX)
        prefix = version['prefix']
        self.assertIn(('runtime.p="' + prefix + '"').encode(), result[prefix + 'js/app.js'])
        self.assertIn(b'import("./chunks/a.js")', result[prefix + 'js/app.js'])
        self.assertEqual(result[prefix + 'css/app.css'], files[PREFIX + 'css/app.css'])
        self.assertEqual(result[PREFIX + 'js/app.js'], files[PREFIX + 'js/app.js'])

    def test_any_dependency_change_versions_entire_graph_and_is_deterministic(self):
        files = self.files(); _, a = assets.version(files, PREFIX)
        _, same = assets.version(dict(reversed(list(files.items()))), PREFIX)
        self.assertEqual(a, same)
        files[PREFIX + 'fonts/a.woff2'] = b'new font'
        _, b = assets.version(files, PREFIX)
        self.assertNotEqual(a['prefix'], b['prefix'])

    def test_reference_preserves_queries_fragments_and_escaped_urls(self):
        value = PREFIX + 'a.svg#logo ' + PREFIX + 'app.css?ver=1 ' + PREFIX.replace('/', r'\/') + 'font.woff2'
        result = assets.reference(value, PREFIX, '/_studio/assets/hash/')
        self.assertIn('a.svg#logo', result); self.assertIn('app.css?ver=1', result)
        self.assertIn(r'\/_studio\/assets\/hash\/font.woff2', result)
        self.assertNotIn(PREFIX, result)

    def test_private_paths_never_enter_versioned_graph(self):
        for name in ['config.php', 'source.map', '.env', '../secret.js', 'admin/editor.js', 'data.sql', '.private/file.js']:
            files = self.files(); files[PREFIX + name] = b'private'
            with self.subTest(name=name), self.assertRaises(RuntimeError): assets.version(files, PREFIX)

    def test_empty_compiled_stubs_remain_valid(self):
        files = self.files(); files[PREFIX + 'js/empty.js'] = b''
        output, descriptor = assets.version(files, PREFIX)
        self.assertEqual(output[descriptor['prefix'] + 'js/empty.js'], b'')

    def test_audit_rejects_modified_versioned_bytes_even_if_manifest_hash_is_recomputed(self):
        files, descriptor = assets.version(self.files(), PREFIX)
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp)
            for name, content in files.items():
                path = bundle / 'public' / name.lstrip('/'); path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(content)
            page = bundle / 'public/index.html'; page.write_text('<html><body>ok</body></html>')
            data = {'asset_version': descriptor, 'files': {name: assets.digest(content) for name, content in files.items()},
                    'pages': {'/': {'file': 'index.html'}}}
            assets.audit(data, bundle, PREFIX)
            name = descriptor['prefix'] + 'js/app.js'
            (bundle / 'public' / name.lstrip('/')).write_bytes(b'changed content')
            data['files'][name] = assets.digest(b'changed content')
            with self.assertRaises(RuntimeError): assets.audit(data, bundle, PREFIX)


if __name__ == '__main__': unittest.main()
