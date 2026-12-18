import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import cloud_settings as cloud
import studio_bridge as bridge


class CloudSettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.runtime = SimpleNamespace(state=Path(self.temp.name))
        self.zone = {'id': 'a' * 32, 'name': 'example.com', 'status': 'active', 'account': {'id': cloud.ACCOUNT}}
        self.selected = cloud.valid_zone(self.zone)

    def select(self):
        cloud.write_state(cloud.folder(self.runtime) / 'zone.json', self.selected)

    def test_credentials_failures_do_not_expose_tokens(self):
        secret = 'private-credential-never-displayed'
        result = SimpleNamespace(returncode=1, stdout=secret, stderr=secret)
        with patch.object(cloud.subprocess, 'run', return_value=result):
            with self.assertRaises(cloud.SettingsError) as error: cloud.credentials()
        self.assertNotIn(secret, str(error.exception))

    def test_zones_are_filtered_by_project_account_and_paginated(self):
        with patch.object(cloud, 'api', side_effect=[([self.zone], {'total_pages': 2}), ([], {'total_pages': 2})]) as api:
            self.assertEqual(cloud.zones('private-token'), [self.selected])
        self.assertIn('account.id=' + cloud.ACCOUNT, api.call_args_list[0].args[0])
        self.assertIn('page=2', api.call_args_list[1].args[0])
        foreign = dict(self.zone, account={'id': 'other-account'})
        with self.assertRaises(cloud.SettingsError): cloud.valid_zone(foreign)

    def test_selecting_zone_changes_only_local_association(self):
        with patch.object(cloud, 'credentials', return_value='private-token'), \
             patch.object(cloud, 'zones', return_value=[self.selected]), patch.object(cloud, 'refresh'), patch.object(cloud, 'api') as api:
            cloud.select_zone(self.runtime, self.selected['id'])
        api.assert_not_called()
        self.assertEqual(cloud.load(cloud.folder(self.runtime) / 'zone.json'), self.selected)

    def test_refresh_reads_state_without_writing_remote_settings_or_tokens(self):
        self.select()
        def provider(path, token, *args):
            if path.startswith('/zones?'): return [self.zone], {}
            self.assertTrue(path.endswith('/settings/early_hints'))
            return {'id': 'early_hints', 'value': 'off', 'editable': True}, {}
        with patch.object(cloud, 'credentials', return_value='private-token'), patch.object(cloud, 'api', side_effect=provider):
            snapshot = cloud.refresh(self.runtime)
        self.assertEqual(snapshot['early_hints'], {'value': 'off', 'editable': True})
        self.assertNotIn('private-token', json.dumps(cloud.cached(self.runtime)))

    def test_activation_is_read_back_before_reporting_success(self):
        self.select()
        rows = [(self.zone, {}), ({'id': 'early_hints', 'value': 'off', 'editable': True}, {}),
                ({}, {}), ({'id': 'early_hints', 'value': 'on', 'editable': True}, {})]
        with patch.object(cloud, 'credentials', return_value='private-token'), patch.object(cloud, 'api', side_effect=rows) as api:
            result = cloud.early_hints(self.runtime, self.selected['id'], True, 'off')
        self.assertEqual(result['early_hints']['value'], 'on')
        self.assertEqual(api.call_args_list[2].args, ('/zones/' + self.selected['id'] + '/settings/early_hints', 'private-token', 'PATCH', {'value': 'on'}))
        self.assertEqual(api.call_args_list[-1].args[0], '/zones/' + self.selected['id'] + '/settings/early_hints')

    def test_stale_readonly_foreign_or_inactive_zone_never_gets_a_patch(self):
        self.select()
        for zone, setting in [
            (self.zone, {'id': 'early_hints', 'value': 'on', 'editable': True}),
            (self.zone, {'id': 'early_hints', 'value': 'off', 'editable': False}),
            (dict(self.zone, account={'id': 'foreign'}), None),
            (dict(self.zone, status='pending'), None),
            (dict(self.zone, id='b' * 32), None),
        ]:
            with self.subTest(zone=zone, setting=setting), patch.object(cloud, 'credentials', return_value='private-token'), \
                 patch.object(cloud, 'api', side_effect=[(zone, {}), (setting, {})]) as api:
                with self.assertRaises(cloud.SettingsError): cloud.early_hints(self.runtime, self.selected['id'], True, 'off')
                self.assertTrue(all(len(call.args) < 3 for call in api.call_args_list))

    def test_unconfirmed_write_clears_cached_toggle(self):
        self.select()
        cloud.write_state(cloud.folder(self.runtime) / 'snapshot.json', {'early_hints': {'value': 'off', 'editable': True}})
        rows = [(self.zone, {}), ({'id': 'early_hints', 'value': 'off', 'editable': True}, {}),
                ({}, {}), ({'id': 'early_hints', 'value': 'off', 'editable': True}, {})]
        with patch.object(cloud, 'credentials', return_value='private-token'), patch.object(cloud, 'api', side_effect=rows):
            with self.assertRaises(cloud.SettingsError): cloud.early_hints(self.runtime, self.selected['id'], True, 'off')
        self.assertIsNone(cloud.cached(self.runtime)['early_hints'])

    def test_refresh_error_never_leaves_old_setting_editable(self):
        cloud.write_state(cloud.folder(self.runtime) / 'snapshot.json', {'early_hints': {'value': 'on', 'editable': True}})
        with patch.object(cloud, 'credentials', side_effect=cloud.SettingsError('Accès indisponible.')):
            with self.assertRaises(cloud.SettingsError): cloud.refresh(self.runtime)
        self.assertIsNone(cloud.cached(self.runtime)['early_hints'])
        self.assertEqual(cloud.cached(self.runtime)['connection'], 'unavailable')

    def test_frontend_cannot_set_arbitrary_settings_paths_or_tokens(self):
        with patch.object(bridge, 'runtime', return_value=self.runtime), patch.object(bridge.subprocess, 'Popen') as spawn:
            for payload in [{'zone_id': '../other'}, {'zone_id': 'a' * 32, 'enabled': 1, 'expected': 'off'},
                            {'zone_id': 'a' * 32, 'enabled': True, 'expected': 'off', 'setting': 'ssl'},
                            {'zone_id': 'a' * 32, 'enabled': True, 'expected': 'off', 'token': 'private'}]:
                with self.assertRaises(ValueError): bridge.launch('cloud_early_hints', payload)
            spawn.assert_not_called()


if __name__ == '__main__': unittest.main()
