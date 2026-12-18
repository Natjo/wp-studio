import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import delivery_config
import site_config
import site_registry
import studio_bridge as bridge
import starter_release as release
import starter_cloud as cloud
import cloud_settings
import r2_sync


def description(identifier='client-site', origin='https://example.com'):
    return {'delivery_format':1,'agency_id':'agency-main','service_id':'studio-private-api',
        'project_id':'23f8f09d-ae39-4212-9a39-730f0fde967b',
        'site':{'id':identifier,'name':'Client site','subtitle':'Livraison','public_origin':origin},
        'runtime_format':1,'access_policy':'membership-required-v1'}


class DeliveryGuardTests(unittest.TestCase):
    def runtime(self, root, instance='starter-client-test'):
        folder=root/instance;folder.mkdir()
        (folder/'site.json').write_text(json.dumps(delivery_config.local_configuration(description(),instance)))
        return SimpleNamespace(state=folder,url='http://127.0.0.1:12345')

    def test_managed_sites_never_access_wrangler_r2_or_zone_credentials(self):
        with tempfile.TemporaryDirectory() as temporary:
            runtime=self.runtime(Path(temporary));site=site_config.load(runtime)
            with patch.object(bridge,'runtime',return_value=runtime),patch.object(bridge.subprocess,'Popen') as spawn:
                for action in ('publish','prepare','rollback','cloud_refresh','cloud_select_zone','cloud_early_hints','set_html_minify'):
                    with self.subTest(action=action),self.assertRaises(ValueError):bridge.launch(action,{})
                spawn.assert_not_called()
            with patch.object(release,'require_technical_ready'),patch.object(release,'wrangler') as wrangler,patch.object(release,'http') as remote:
                with self.assertRaises(RuntimeError):release._publish(runtime,runtime.state)
                wrangler.assert_not_called();remote.assert_not_called()
            with patch.object(cloud_settings,'credentials') as credentials:
                for operation in (lambda:cloud_settings.refresh(runtime),lambda:cloud_settings.select_zone(runtime,'a' * 32),
                                  lambda:cloud_settings.early_hints(runtime,'a' * 32,True,'off')):
                    with self.assertRaises(cloud_settings.SettingsError):operation()
                credentials.assert_not_called()
            with patch.object(r2_sync,'Inventory') as inventory:
                with self.assertRaises(RuntimeError):r2_sync.sync({'site_config':site.as_dict(),'public_origin':site.public_origin},runtime.state)
                inventory.assert_not_called()
            with self.assertRaises(RuntimeError):cloud.configuration(runtime.state,True,site)

    def test_managed_refresh_does_not_contact_declared_origin_or_wrangler(self):
        from unittest.mock import Mock
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);runtime=self.runtime(root)
            runtime.compose=Mock(return_value=SimpleNamespace(stdout=''))
            with patch.object(bridge,'STORE',root/'studio'),patch.object(bridge,'http') as remote:
                state=bridge.refresh(runtime)
            remote.assert_not_called()
            self.assertEqual(state['online']['status'],'managed_pending_connection')

    def test_state_shows_activation_pending_instead_of_a_failed_publication(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary);runtime=self.runtime(root)
            (runtime.state/'import-receipt.json').write_text('{}')
            with patch.object(bridge,'runtime',return_value=runtime),patch.object(bridge,'STORE',root/'studio'):
                state=bridge.state()
            self.assertEqual(state['project']['mode'],'managed')
            self.assertFalse(state['project']['publication_available'])
            self.assertEqual(state['online']['status'],'managed_pending_connection')
            self.assertEqual(state['cloudflare']['connection'],'managed')
            self.assertIsNone(state['cloudflare']['dashboard_url'])

    def test_registry_accepts_separate_managed_sites_without_inventing_cloud_targets(self):
        with tempfile.TemporaryDirectory() as temporary:
            local=Path(temporary)
            for index in (1,2):
                instance='starter-client-'+str(index);folder=local/instance;folder.mkdir()
                delivery=description('client-'+str(index),'https://site'+str(index)+'.example.com')
                import uuid
                delivery['project_id']=str(uuid.UUID(int=index))
                value=delivery_config.local_configuration(delivery,instance)
                (folder/'site.json').write_text(json.dumps(value))
                (folder/'import-receipt.json').write_text(json.dumps({'project_id':delivery['project_id'],'site_id':delivery['site']['id'],
                    'signature_verified':True,'delivery_format':1,'publication_mode':'managed','delivery_sha256':cloud.digest(cloud.json_bytes(delivery))}))
            with patch.object(site_registry,'LOCAL',local):
                site_registry.register(local/'studio','starter-client-1');site_registry.register(local/'studio','starter-client-2')
                sites=site_registry.sites(local/'studio')
            self.assertEqual(len(sites),2)
            self.assertTrue(all(site.managed and site.account_id is None and site.worker_name is None and site.media_bucket is None for site in sites))
            path=local/'starter-client-1/site.json';value=json.loads(path.read_text());value['delivery']['site']['name']='Modified';path.write_text(json.dumps(value))
            with patch.object(site_registry,'LOCAL',local),self.assertRaises(RuntimeError):site_registry.sites(local/'studio')


if __name__=='__main__':unittest.main()
