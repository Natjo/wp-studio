import base64
import hashlib
import json
from pathlib import Path
import sys
import unittest
import tempfile
from urllib.parse import urlsplit, parse_qs
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import starter_cloud as cloud
from starter_cloud import strip_localization, rewrite, csp, dependency, Inspect

SOURCE = 'http://127.0.0.1:65461'
PUBLIC = 'https://starter.example'


class StarterCloudTests(unittest.TestCase):
    def test_media_cache_configuration_keeps_html_gateway_uncached(self):
        legacy = cloud.configuration(Path('/tmp/studio-test'))
        current = cloud.configuration(Path('/tmp/studio-test'), True)
        self.assertNotIn('cache', legacy)
        self.assertEqual(current['cache'], {'enabled': False, 'cross_version_cache': False})
        self.assertEqual(current['exports'], {'PublicMediaCache': {'type': 'worker',
            'cache': {'enabled': True}}})
        self.assertEqual(current['compatibility_date'], cloud.COMPATIBILITY)
        self.assertIn('ctx.exports.PublicMediaCache.fetch(new Request(request, { headers }))', cloud.entry_source(True))
    def test_preloads_follow_final_html_and_preserve_queries(self):
        document = '<head><link rel="stylesheet" href="/main.css?ver=2&amp;x=1"><link rel="preload" as="font" href="/main.woff2" crossorigin></head>'
        hints = cloud.preload_links(document, PUBLIC + '/', {'/main.css': '', '/main.woff2': ''})
        self.assertEqual(hints, ['</main.css?ver=2&x=1>; rel=preload; as=style',
                                '</main.woff2>; rel=preload; as=font; type="font/woff2"; crossorigin'])

    def test_preloads_exclude_conditional_remote_and_unpublished_resources(self):
        links = [
            '<link rel="stylesheet" href="https://other.example/main.css">',
            '<link rel="stylesheet" href="/missing.css">',
            '<link rel="stylesheet" href="/main.css" media="print">',
            '<link rel="stylesheet alternate" href="/main.css">',
            '<link rel="stylesheet" href="/main.css" disabled>',
            '<link rel="stylesheet" href="/main.css" data-do-not-generate-a-link-header>',
            '<link rel="stylesheet" href="/main.css?unsafe=&quot;bad&quot;">',
            '<link rel="preload" as="font" href="/main.woff2" crossorigin="use-credentials">',
            '<link rel="preload" as="image" href="/main.jpg" imagesrcset="/main.jpg 2x">',
            '<script src="/main.js"></script>',
        ]
        for link in links:
            with self.subTest(link=link):
                self.assertEqual(cloud.preload_links('<head>' + link + '</head>', PUBLIC + '/',
                    {'/main.css': '', '/main.woff2': '', '/main.jpg': '', '/main.js': ''}), [])
        self.assertEqual(cloud.preload_links('<body><link rel="stylesheet" href="/main.css"></body>', PUBLIC, {'/main.css': ''}), [])

    def test_preloads_are_deduplicated_and_bounded(self):
        links = ''.join('<link rel="stylesheet" href="/' + name + '.css">' for name in ['a', 'a', 'b', 'c'])
        hints = cloud.preload_links('<head>' + links + '</head>', PUBLIC, { '/' + name + '.css': '' for name in ['a', 'b', 'c']})
        self.assertEqual(hints, ['</a.css>; rel=preload; as=style', '</b.css>; rel=preload; as=style'])
        long_url = '/' + 'a' * 2100 + '.css'
        self.assertEqual(cloud.preload_links('<head><link rel="stylesheet" href="' + long_url + '"></head>', PUBLIC, {long_url: ''}), [])

    def localization(self, value=None):
        value = value or {'ajaxUrl': SOURCE + '/wp-admin/admin-ajax.php', 'nonce': '1234567890'}
        return '<script id="app-js-js-extra">/* <![CDATA[ */\nvar ParamsData = ' + json.dumps(value) + ';\n/* ]]> */</script>'

    def test_only_known_unused_localization_is_removed(self):
        document = '<h1>Test</h1>' + self.localization() + '<script src="/app.js"></script>'
        self.assertEqual(strip_localization(document, SOURCE), '<h1>Test</h1><script src="/app.js"></script>')
        for extra in ['<script>alert(1)</script>', '<script id="app-js-js-extra">evil()</script>',
                      self.localization({'ajaxUrl': 'https://other.invalid/', 'nonce': '1234567890'})]:
            with self.assertRaises(RuntimeError): strip_localization(extra, SOURCE)

    def test_public_rewrite_preserves_frontend_and_removes_backend(self):
        document = self.localization() + '<form class="search-form header-search" action="' + SOURCE + '/" method="get"><input name="s"></form><a href="' + SOURCE + '/actualites/page/1/">Un</a><img src="' + SOURCE + '/wp-content/uploads/a.png">'
        result = rewrite(document, SOURCE, PUBLIC, {'/wp-content/uploads/a.png': '/media/abc.png'})
        self.assertIn('action="/recherche/"', result)
        self.assertIn(PUBLIC + '/actualites/', result)
        self.assertIn(PUBLIC + '/media/abc.png', result)
        self.assertNotIn('ParamsData', result)
        for private in ['STUDIO_STARTER_PRIVATE_SENTINEL', 'STUDIO_STARTER_DRAFT_SENTINEL', SOURCE + '/wp-json/']:
            with self.assertRaises(RuntimeError): rewrite(private, SOURCE, PUBLIC, {})

    def test_csp_hashes_final_style_bytes_without_allowing_inline_scripts(self):
        body = 'a { color: red }\n'
        expected = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
        policy = csp('<style>' + body + '</style>')
        self.assertIn("'sha256-" + expected + "'", policy)
        self.assertIn("script-src 'self';", policy)
        self.assertNotEqual(policy, csp('<style>' + body.replace('red', 'blue') + '</style>'))

    def test_dependencies_reject_missing_routes_and_remote_resources(self):
        files = {'/app.js': 'sha'}; media = {'/media/a.png': {}}; routes = {'/': {}, '/actualites/': {}}
        for value in ['/app.js?ver=1', '/media/a.png', 'data:image/png;base64,abc', '#logo']:
            dependency(value, PUBLIC + '/', PUBLIC, files, media, routes)
        dependency('/actualites/', PUBLIC + '/', PUBLIC, files, media, routes, False)
        dependency('https://external.example/', PUBLIC + '/', PUBLIC, files, media, routes, False)
        for value, resource in [('/absent/', False), ('/wp-admin/', False), ('https://external.example/app.js', True), ('javascript:alert(1)', False)]:
            with self.assertRaises(RuntimeError): dependency(value, PUBLIC + '/', PUBLIC, files, media, routes, resource)

    def test_inspection_requires_supported_forms_and_scripts(self):
        for value in ['<form action="/contact/" method="post">', '<script>evil()</script>', '<img onerror="evil()">', '<iframe src="/">']:
            with self.assertRaises(RuntimeError): Inspect().feed(value)
        parsed = Inspect(); parsed.feed('<main><h1>Titre</h1><style>body{}</style><p>Texte</p></main><footer>Privé</footer>')
        self.assertEqual(parsed.main_text, ['Titre', 'Texte'])


class StarterPropagationTests(unittest.TestCase):
    def test_immutable_cached_bytes_can_come_from_a_previous_release(self):
        response = (200, b'correct', {'X-Studio-Release': 'previous'})
        with patch.object(cloud, 'http', return_value=response) as http:
            self.assertEqual(cloud.checked_response('https://example.test', '/media/hash.png', 'current', 200,
                cloud.digest(b'correct'), immutable=True)[1], b'correct')
            http.assert_called_once()
        with patch.object(cloud, 'http', return_value=(304, b'', {'X-Studio-Release': 'previous', 'ETag': '"same"'})):
            self.assertEqual(cloud.checked_response('https://example.test', '/media/hash.png', 'current', 304,
                expected_etag='"same"', immutable=True)[0], 304)

    def test_immutable_response_still_requires_exact_bytes_and_conditional_etag(self):
        for status, body, etag, sha in [(200, b'corrupt', '"same"', cloud.digest(b'correct')),
                                      (304, b'', '"wrong"', None), (304, b'body forbidden', '"same"', None)]:
            with patch.object(cloud, 'http', return_value=(status, body, {'X-Studio-Release': 'previous', 'ETag': etag})), patch.object(cloud.time, 'sleep'):
                with self.assertRaises(RuntimeError):
                    cloud.checked_response('https://example.test', '/media/hash.png', 'current', status, sha,
                        expected_etag='"same"', immutable=True)
        with self.assertRaises(RuntimeError):
            cloud.checked_response('https://example.test', '/media/hash.png', 'current', 200, immutable=True)

    def test_conditional_request_waits_for_current_release(self):
        responses = [(404, b'previous worker', {'X-Studio-Release': 'old'}),
                     (304, b'', {'X-Studio-Release': 'old', 'ETag': '"asset"'}),
                     (304, b'', {'X-Studio-Release': 'current', 'ETag': 'W/"asset"'})]
        with patch.object(cloud, 'http', side_effect=responses) as http, patch.object(cloud.time, 'sleep'):
            result = cloud.checked_response('https://example.test', '/asset.css', 'current', 304,
                extra_headers={'If-None-Match': '"asset"'}, expected_etag='"asset"')
        self.assertEqual(http.call_count, 3)
        self.assertEqual(result[0], 304)

    def test_conditional_request_never_accepts_200_or_another_etag(self):
        for response in [(200, b'asset', {'X-Studio-Release': 'current', 'ETag': '"asset"'}),
                         (304, b'', {'X-Studio-Release': 'current', 'ETag': '"other"'})]:
            with self.subTest(response=response), patch.object(cloud, 'http', return_value=response), patch.object(cloud.time, 'sleep'):
                with self.assertRaises(RuntimeError):
                    cloud.checked_response('https://example.test', '/asset.css', 'current', 304, expected_etag='"asset"')

    def test_transient_network_failure_retries_without_weakening_hash_check(self):
        response = (200, b'correct', {'X-Studio-Release': 'current'})
        with patch.object(cloud, 'http', side_effect=[OSError('transient'), response]), patch.object(cloud.time, 'sleep'):
            result = cloud.checked_response('https://example.test', '/asset.css', 'current', 200, cloud.digest(b'correct'))
        self.assertEqual(result[1], b'correct')

    def run_verification(self, always_stale=False, cached_media=False):
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp) / 'releases' / 'test'; bundle.mkdir(parents=True)
            body = b'<h1>Same HTML in both versions</h1>'
            data = {'release_id': 'starter-' + 'a' * 20, 'public_origin': 'https://starter.example',
                    'pages': {'/': {'status': 200, 'csp': 'expected'}, '/__404/': {}, '/recherche/': {}},
                    'page_hashes': {'/': cloud.digest(body)}, 'files': {}, 'media': {}}
            state = Path(temp) / 'deployment.json'
            pending = {'release_id': data['release_id'], 'status': 'rollback_pending_verification'}
            state.write_text(json.dumps(pending))
            if cached_media:
                media_body = b'immutable image'
                media_path = '/media/' + cloud.digest(media_body) + '.png'
                data['media'][media_path] = {'sha256': cloud.digest(media_body), 'type': 'image/png'}
            root_calls = 0
            def provider(url, method='GET', extra_headers=None):
                nonlocal root_calls
                parts = urlsplit(url); query = parse_qs(parts.query)
                if cached_media and parts.path == media_path:
                    from email.message import Message
                    headers = Message()
                    for key, value in {'X-Studio-Release': 'previous', 'ETag': '"image"',
                                       'Content-Type': 'image/png', 'Cache-Control': 'public, max-age=31536000, immutable'}.items():
                        headers[key] = value
                    return (304, b'', headers) if extra_headers else (200, media_body, headers)
                if parts.path == '/' and not parts.query and method == 'GET':
                    root_calls += 1
                    stale = always_stale or root_calls == 1
                    return 200, body, {'X-Studio-Release': 'previous' if stale else data['release_id'], 'Content-Security-Policy': 'expected'}
                if parts.path == '/' and method == 'HEAD': return 200, b'', {}
                if parts.path == '/' and method == 'POST': return 405, b'', {'Allow': 'GET, HEAD'}
                if parts.path == '/recherche/':
                    if len(query.get('s', [])) > 1 or len(query.get('s', [''])[0]) > 120 or 'other' in query: return 400, b'', {}
                    if query.get('s') == ['Actualité']: return 200, 'Actualité Studio 5'.encode(), {}
                    return 200, b'&lt;script&gt;', {}
                return 404, b'', {}
            with patch.object(cloud, 'audit', return_value=data), patch.object(cloud, 'http', side_effect=provider), patch.object(cloud.time, 'sleep'):
                result = cloud.verify(bundle, data['public_origin'])
            self.assertEqual(json.loads(state.read_text()), pending, 'La vérification ne doit pas activer un déploiement concurrent.')
            return root_calls, result

    def test_full_verification_accepts_old_cached_image_and_still_waits_for_current_html(self):
        calls, result = self.run_verification(cached_media=True)
        self.assertEqual(calls, 2)
        self.assertEqual(result['status'], 'verified')

    def test_identical_bytes_do_not_skip_waiting_for_new_worker_version(self):
        calls, result = self.run_verification()
        self.assertEqual(calls, 2)
        self.assertEqual(result['status'], 'verified')

    def test_persistent_old_worker_version_is_never_confirmed(self):
        with self.assertRaises(RuntimeError): self.run_verification(always_stale=True)


if __name__ == '__main__': unittest.main()
