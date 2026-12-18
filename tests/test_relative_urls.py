from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from starter_cloud import relative_documents, csp, require_relative

PUBLIC = 'https://site.example'


class RelativeUrlTests(unittest.TestCase):
    def convert(self, document): return relative_documents({'/': document}, PUBLIC)['/']

    def test_internal_navigation_assets_and_svg_become_root_relative(self):
        source = '<html><body><a href="https://site.example/about/?a=1&amp;b=2#team">À propos</a><script src="https://site.example/assets/app.js?ver=1"></script><img src="//site.example/media/a.webp"><svg><use xlink:href="https://site.example/assets/icons.svg#logo"></use></svg></body></html>'
        output = self.convert(source)
        for value in ['href="/about/?a=1&amp;b=2#team"', 'src="/assets/app.js?ver=1"',
                      'src="/media/a.webp"', 'xlink:href="/assets/icons.svg#logo"']:
            self.assertIn(value, output)
        self.assertNotIn('https://site.example', output)
        self.assertEqual(self.convert(output), output)

    def test_seo_external_urls_data_and_text_are_preserved(self):
        source = '<html><head><link rel="canonical" href="https://site.example/about/"><link rel="alternate" hreflang="en" href="https://site.example/en/"><meta property="og:image" content="https://site.example/media/a.webp"><script type="application/ld+json">{"url":"https://site.example/about/"}</script></head><body><a href="https://site.example.evil/">Externe</a><a href="mailto:a@site.example">Email</a><a href="#anchor">Ancre</a><img src="data:image/png;base64,abc"><p>Texte : https://site.example/about/</p></body></html>'
        self.assertEqual(self.convert(source), source)

    def test_srcset_data_urls_and_descriptors_are_preserved(self):
        source = '<img srcset="https://site.example/a.webp 320w, https://site.example/b.webp?q=1,2 640w, data:image/png;base64,AAAA 1x, https://other.example/c.webp 2x" data-src="https://site.example/lazy.webp">'
        output = self.convert(source)
        self.assertIn('srcset="/a.webp 320w, /b.webp?q=1,2 640w, data:image/png;base64,AAAA 1x, https://other.example/c.webp 2x"', output)
        self.assertIn('data-src="/lazy.webp"', output)

    def test_inline_css_is_transformed_before_csp_hashes(self):
        source = '<html><head><style>.hero{background:url("https://site.example/media/a.webp")}</style></head><body><p style="background:url(https://site.example/media/b.webp)">Test</p></body></html>'
        output = self.convert(source)
        self.assertIn('url("/media/a.webp")', output)
        self.assertIn('url(/media/b.webp)', output)
        self.assertNotEqual(csp(source), csp(output))

    def test_root_relative_audit_allows_external_and_seo_exclusions_only(self):
        for value in ['/assets/a.css', '../fonts/a.woff2', 'data:image/png;base64,abc', 'https://other.example/a']:
            require_relative(value, PUBLIC)
        for value in ['https://site.example/a.css', '//site.example/a.css']:
            with self.assertRaises(RuntimeError): require_relative(value, PUBLIC)


if __name__ == '__main__': unittest.main()
