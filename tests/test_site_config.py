import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import site_config as sites
import starter_cloud as cloud
import starter_release as release
import cloud_settings as settings
import r2_sync


def second_site():
    value = sites.DEFAULT.as_dict()
    value.update(id='second-site', name='Second site', subtitle='Projet de test', instance='starter-second')
    value['cloudflare'] = {'account_id': 'a' * 32, 'worker_name': 'second-site-worker',
                           'media_bucket': 'second-site-media', 'public_origin': 'https://second-site-worker.example.workers.dev'}
    return sites.parse(value)


class SiteConfigTests(unittest.TestCase):
    def test_strict_schema_rejects_credentials_invalid_origins_and_wrong_worker(self):
        for change in ({'token': 'secret'}, {'cloudflare': {**sites.DEFAULT.as_dict()['cloudflare'], 'public_origin': 'http://example.com'}},
                       {'cloudflare': {**sites.DEFAULT.as_dict()['cloudflare'], 'public_origin': 'https://other.example.workers.dev'}},
                       {'instance': '../escape'}, {'version': True}):
            with self.subTest(change=change), self.assertRaises((RuntimeError, ValueError)):
                sites.parse({**sites.DEFAULT.as_dict(), **change})

    def test_environment_names_and_current_destination_are_validated(self):
        for extras in ({'environment':'unknown'}, {'environment':None}, {'environment':'local','environments':{'prod':sites.DEFAULT.id}},
                       {'environment':'local','environments':{'local':'another-id'}}):
            with self.subTest(extras=extras),self.assertRaises(RuntimeError):sites.parse({**sites.DEFAULT.as_dict(),**extras})
        value={**sites.DEFAULT.as_dict(),'environment':'local','environments':{'local':sites.DEFAULT.id}}
        self.assertEqual(sites.parse(value).as_dict(),value)

    def test_initialization_is_idempotent_and_does_not_replace_configuration(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / sites.DEFAULT.instance; state.mkdir(); runtime = SimpleNamespace(state=state)
            self.assertEqual(sites.initialize(runtime), sites.DEFAULT)
            value = sites.DEFAULT.as_dict(); value['name'] = 'Mon site'
            (state / 'site.json').write_text(json.dumps(value))
            self.assertEqual(sites.initialize(runtime).name, 'Mon site')
            self.assertEqual((state / 'site.json').read_text(), json.dumps(value))

    def test_missing_other_site_config_cannot_be_initialized_or_published(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp) / 'starter-second'; state.mkdir(); runtime = SimpleNamespace(state=state)
            with self.assertRaises(RuntimeError): sites.initialize(runtime)
            with patch.object(release, 'require_technical_ready'), patch.object(release, 'http') as remote:
                with self.assertRaises(RuntimeError): release._publish(runtime, state)
                remote.assert_not_called()

    def test_configuration_belongs_to_its_local_instance_and_rejects_symlinks(self):
        with tempfile.TemporaryDirectory() as temp:
            state = Path(temp); runtime = SimpleNamespace(state=state)
            (state / 'site.json').write_text(json.dumps(second_site().as_dict()))
            with self.assertRaises(RuntimeError): sites.load(runtime)
            (state / 'site.json').unlink(); (state / 'site.json').symlink_to(state / 'absent')
            with self.assertRaises(RuntimeError): sites.load(runtime)

    def test_wrangler_target_and_zone_validation_follow_the_configured_site(self):
        site = second_site(); config = cloud.configuration(Path('/tmp/example'), True, site)
        self.assertEqual((config['name'], config['account_id'], config['r2_buckets'][0]['bucket_name']),
                         (site.worker_name, site.account_id, site.media_bucket))
        zone = {'id': 'b' * 32, 'name': 'example.com', 'status': 'active', 'account': {'id': site.account_id}}
        self.assertEqual(settings.valid_zone(zone, site.account_id)['name'], 'example.com')
        with self.assertRaises(settings.SettingsError): settings.valid_zone(zone, sites.DEFAULT.account_id)

    def test_snapshot_origin_and_site_must_match(self):
        site = second_site()
        with self.assertRaises(RuntimeError): sites.for_release({'site_config': site.as_dict(), 'public_origin': sites.DEFAULT.public_origin})
        self.assertEqual(sites.for_release({'public_origin': sites.DEFAULT.public_origin}), sites.DEFAULT)

    def test_archived_release_audits_its_snapshot_but_cannot_be_used_by_another_site(self):
        with tempfile.TemporaryDirectory() as temp:
            site = second_site(); runtime = SimpleNamespace(state=Path(temp).resolve() / site.instance)
            bundle = release.directory(runtime) / 'releases' / ('starter-' + '0' * 20)
            (bundle / 'public').mkdir(parents=True)
            document = '<main><h1>Second site</h1></main>'; worker = b'export default {fetch(){return new Response("archive")}};'
            data = {'site_config': site.as_dict(), 'public_origin': site.public_origin,
                    'pages': {'/': {'file': 'index.html', 'csp': cloud.csp(document), 'status': 200}},
                    'page_hashes': {'/': cloud.digest(document.encode())}, 'files': {}, 'media': {}, 'worker_hash': cloud.digest(worker)}
            data['release_id'] = 'starter-' + cloud.digest(cloud.json_bytes(data))[:20]
            target = bundle.parent / data['release_id']; bundle.rename(target); bundle = target
            (bundle / 'public/index.html').write_text(document); (bundle / 'worker.ts').write_bytes(worker)
            (bundle / 'entry.ts').write_text(cloud.entry_source())
            (bundle / 'wrangler.json').write_bytes(cloud.json_bytes(cloud.configuration(bundle, site=site)))
            (bundle / 'release-data.json').write_bytes(cloud.json_bytes(data))
            (runtime.state / 'site.json').write_text(json.dumps(site.as_dict()))
            self.assertEqual(release.checked_bundle(runtime, bundle)[1], data)
            changed = site.as_dict(); changed['cloudflare']['media_bucket'] = 'another-bucket'
            (runtime.state / 'site.json').write_text(json.dumps(changed))
            self.assertEqual(cloud.audit(bundle), data, 'Archives must keep their original destination')
            with self.assertRaises(RuntimeError): release.checked_bundle(runtime, bundle)

    def test_r2_upload_and_inventory_use_second_site_bucket_and_account(self):
        with tempfile.TemporaryDirectory() as temp:
            bundle = Path(temp); site = second_site(); content = b'public image'; sha = cloud.digest(content)
            path = '/media/' + sha + '.png'; target = bundle / path.lstrip('/'); target.parent.mkdir(); target.write_bytes(content)
            data = {'release_id': 'test', 'site_config': site.as_dict(), 'public_origin': site.public_origin, 'files': {},
                    'media': {path: {'key': 'starter' + path, 'type': 'image/png', 'size': len(content), 'sha256': sha}}}
            entry = r2_sync.entries(data, bundle)[0]
            row = {'key': entry['key'], 'size': len(content), 'etag': entry['md5'], 'http_metadata': {'contentType': 'image/png'}}
            with patch.object(r2_sync, 'Inventory') as inventory, patch.object(r2_sync, 'wrangler') as upload:
                inventory.return_value.objects.side_effect = [{}, {row['key']: row}]
                r2_sync.sync(data, bundle)
                inventory.assert_called_once_with(site)
                self.assertEqual(upload.call_args.args[3], site.media_bucket)
                self.assertEqual(upload.call_args.kwargs['account'], site.account_id)
                self.assertNotIn(sites.DEFAULT.media_bucket, map(str, upload.call_args.args))


if __name__ == '__main__': unittest.main()
