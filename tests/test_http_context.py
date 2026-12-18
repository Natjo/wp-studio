from pathlib import Path
import ssl
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import cloudflare


class HTTPContextTests(unittest.TestCase):
    def tearDown(self): cloudflare.tls_context.cache_clear()

    def test_trust_store_is_loaded_once_per_process(self):
        cloudflare.tls_context.cache_clear()
        with patch.object(cloudflare.ssl, 'create_default_context', return_value=object()) as create:
            self.assertIs(cloudflare.tls_context(), cloudflare.tls_context())
            create.assert_called_once()

    def test_reused_context_still_requires_valid_certificates_and_hostname(self):
        cloudflare.tls_context.cache_clear()
        context = cloudflare.tls_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)


if __name__ == '__main__': unittest.main()
