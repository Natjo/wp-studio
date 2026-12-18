import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import r2_sync as sync


class R2SyncTests(unittest.TestCase):
    def fixture(self, folder):
        content = b'public image'; sha = hashlib.sha256(content).hexdigest()
        path = '/media/' + sha + '.png'; target = folder / path.lstrip('/')
        target.parent.mkdir(); target.write_bytes(content)
        data = {'release_id': 'starter-test', 'files': {}, 'media': {path: {
            'key': 'starter' + path, 'sha256': sha, 'size': len(content), 'type': 'image/png'}}}
        entry = sync.entries(data, folder)[0]
        row = {'key': entry['key'], 'size': len(content), 'etag': entry['md5'], 'http_metadata': {'contentType': 'image/png'}}
        return data, row

    def test_existing_object_does_not_invoke_upload(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp); data, row = self.fixture(folder)
            with patch.object(sync, 'Inventory') as inventory, patch.object(sync, 'wrangler') as upload:
                inventory.return_value.objects.return_value = {row['key']: row}
                report = sync.sync(data, folder)
                upload.assert_not_called()
                self.assertEqual((report['uploaded'], report['reused'], report['status']), (0, 1, 'verified'))

    def test_missing_and_corrupt_objects_are_uploaded_and_checked(self):
        for existing in (False, True):
            with self.subTest(existing=existing), tempfile.TemporaryDirectory() as temp:
                folder = Path(temp); data, row = self.fixture(folder)
                before = {row['key']: {**row, 'etag': '0' * 32}} if existing else {}
                with patch.object(sync, 'Inventory') as inventory, patch.object(sync, 'wrangler') as upload:
                    inventory.return_value.objects.side_effect = [before, {row['key']: row}]
                    report = sync.sync(data, folder)
                    self.assertEqual(report['uploaded'], 1)
                    self.assertEqual(report['repaired'], int(existing))
                    args = upload.call_args.args
                    manifest = json.loads(Path(args[args.index('--filename') + 1]).read_text())
                    self.assertEqual([item['key'] for item in manifest], [row['key']])
                    self.assertIn('--remote', args)

    def test_unconfirmed_upload_aborts(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp); data, _ = self.fixture(folder)
            with patch.object(sync, 'Inventory') as inventory, patch.object(sync, 'wrangler'):
                inventory.return_value.objects.return_value = {}
                with self.assertRaises(RuntimeError): sync.sync(data, folder)
                self.assertEqual(json.loads((folder / 'r2-sync-report.json').read_text())['status'], 'staging')

    def test_inventory_failure_does_not_upload(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp); data, _ = self.fixture(folder)
            with patch.object(sync, 'Inventory') as inventory, patch.object(sync, 'wrangler') as upload:
                inventory.return_value.objects.side_effect = RuntimeError('unavailable')
                with self.assertRaises(RuntimeError): sync.sync(data, folder)
                upload.assert_not_called()

    def test_changed_local_bytes_are_rejected_before_network(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp); data, _ = self.fixture(folder)
            (folder / next(iter(data['media'])).lstrip('/')).write_bytes(b'changed')
            with patch.object(sync, 'Inventory') as inventory:
                with self.assertRaises(RuntimeError): sync.sync(data, folder)
                inventory.assert_not_called()

    def test_wrong_mime_encoding_and_multipart_etag_are_not_reused(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp); data, row = self.fixture(folder); entry = sync.entries(data, folder)[0]
            for change in ({'etag': row['etag'] + '-2'}, {'size': 0},
                           {'http_metadata': {'contentType': 'text/html'}},
                           {'http_metadata': {'contentType': 'image/png', 'contentEncoding': 'gzip'}}):
                self.assertFalse(sync.matches(entry, {**row, **change}))
            self.assertTrue(sync.matches(entry, {**row, 'etag': '"' + row['etag'] + '"'}))

    def test_pagination_collects_all_pages_and_rejects_repeated_cursor(self):
        inventory = object.__new__(sync.Inventory)
        page = {'result': [{'key': 'starter/media/a'}], 'result_info': {'cursor': 'next', 'is_truncated': True}}
        end = {'result': [{'key': 'starter/media/b'}]}
        with patch.object(inventory, 'page', side_effect=[page, end]) as request:
            self.assertEqual(len(inventory.objects('starter/media/')), 2)
            self.assertEqual(request.call_args.args[1], 'next')
        with patch.object(inventory, 'page', side_effect=[page, {'result': [], 'result_info': page['result_info']}]):
            with self.assertRaises(RuntimeError): inventory.objects('starter/media/')


if __name__ == '__main__': unittest.main()
