"""Project-scoped Cloudflare zone settings. Credentials stay in the local backend."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
from urllib.parse import urlencode
import urllib.error
import urllib.request

from cloudflare import WRANGLER
from prototype import ROOT
import site_config
ACCOUNT = site_config.DEFAULT.account_id
from starter_release import write_state

ZONE_ID = re.compile(r'[0-9a-f]{32}')


class SettingsError(RuntimeError): pass


def load(path, default=None):
    try: return json.loads(path.read_text())
    except FileNotFoundError: return default


def folder(runtime):
    base = runtime.state / 'cloudflare-settings'
    site = site_config.load(runtime)
    if site.managed: raise SettingsError('Ces réglages sont gérés par votre agence.')
    account = site.account_id
    return base if account == ACCOUNT else base / account


def cached(runtime):
    if site_config.load(runtime).managed: return {'connection': 'managed', 'zones': [], 'selected_zone': None, 'early_hints': None, 'checked_at': None}
    return load(folder(runtime) / 'snapshot.json', {'connection': 'not_checked', 'zones': [],
        'selected_zone': load(folder(runtime) / 'zone.json'), 'early_hints': None, 'checked_at': None})


def dashboard(runtime):
    if site_config.load(runtime).managed: return None
    selected = load(folder(runtime) / 'zone.json')
    return 'https://dash.cloudflare.com/' + site_config.load(runtime).account_id + ('/' + selected['name'] if selected else '')


def credentials():
    # Capture only: never print or persist the token, including on subprocess failure.
    result = subprocess.run([str(WRANGLER), 'auth', 'token', '--json'], cwd=ROOT, text=True, capture_output=True,
        timeout=45, env={**os.environ, 'WRANGLER_SEND_METRICS': 'false'})
    try: value = json.loads(result.stdout)
    except ValueError: raise SettingsError('Connexion Cloudflare indisponible. Reconnectez Wrangler sur ce poste.') from None
    if result.returncode or not isinstance(value, dict) or value.get('type') not in {'oauth', 'api_token'} or not isinstance(value.get('token'), str):
        raise SettingsError('Connexion Cloudflare indisponible. Reconnectez Wrangler sur ce poste.')
    return value['token']


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl): return None


def api(path, token, method='GET', value=None):
    body = json.dumps(value).encode() if value is not None else None
    request = urllib.request.Request('https://api.cloudflare.com/client/v4' + path, data=body, method=method,
        headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json', 'User-Agent': 'WP-Static-Studio/0.1'})
    context = ssl.create_default_context(cafile='/etc/ssl/cert.pem') if Path('/etc/ssl/cert.pem').is_file() else ssl.create_default_context()
    try:
        with urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=context)).open(request, timeout=25) as response:
            data = json.loads(response.read(2 * 1024 * 1024))
    except urllib.error.HTTPError as error:
        if error.code in {401, 403}:
            raise SettingsError('Autorisations Cloudflare insuffisantes : accès à la zone et Zone Settings Read/Write requis.') from None
        raise SettingsError('Cloudflare n’a pas confirmé le réglage. Actualisez son état avant de réessayer.') from None
    except (OSError, ValueError): raise SettingsError('Cloudflare est injoignable. Réessayez l’actualisation.') from None
    if not isinstance(data, dict) or not data.get('success') or 'result' not in data: raise SettingsError('Réponse Cloudflare non confirmée.')
    return data['result'], data.get('result_info', {})


def valid_zone(zone, account=ACCOUNT):
    name = zone.get('name', '')
    if not ZONE_ID.fullmatch(zone.get('id', '')) or not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?', name):
        raise SettingsError('Zone Cloudflare invalide.')
    if zone.get('account', {}).get('id') != account: raise SettingsError('Cette zone appartient à un autre compte Cloudflare.')
    return {'id': zone['id'], 'name': name, 'status': zone.get('status')}


def zones(token, account=ACCOUNT):
    result = []
    for page in range(1, 21):
        rows, info = api('/zones?' + urlencode({'account.id': account, 'per_page': 50, 'page': page}), token)
        result.extend(valid_zone(row, account) for row in rows)
        if page >= info.get('total_pages', 1): return result
    raise SettingsError('Trop de zones à afficher pour ce compte.')


def setting(zone, token):
    item, _ = api('/zones/' + zone['id'] + '/settings/early_hints', token)
    if item.get('id') != 'early_hints' or item.get('value') not in {'on', 'off'}:
        raise SettingsError('État Early Hints non reconnu.')
    return {'value': item['value'], 'editable': item.get('editable') is True}


def refresh(runtime):
    snapshot = {'connection': 'unavailable', 'zones': [], 'selected_zone': load(folder(runtime) / 'zone.json'),
                'early_hints': None, 'checked_at': datetime.now(timezone.utc).isoformat()}
    try:
        token = credentials(); snapshot['zones'] = zones(token, site_config.load(runtime).account_id); snapshot['connection'] = 'connected'
        selected = snapshot['selected_zone']
        if selected:
            selected = next((zone for zone in snapshot['zones'] if zone['id'] == selected['id']), None)
            if not selected: raise SettingsError('La zone sélectionnée n’est plus accessible dans ce compte.')
            snapshot['selected_zone'] = selected
            snapshot['early_hints'] = setting(selected, token)
        return snapshot
    except SettingsError as error:
        snapshot['message'] = str(error)
        raise
    finally: write_state(folder(runtime) / 'snapshot.json', snapshot)


def select_zone(runtime, identifier):
    if site_config.load(runtime).managed: raise SettingsError('Ces réglages sont gérés par votre agence.')
    token = credentials()
    selected = next((zone for zone in zones(token, site_config.load(runtime).account_id) if zone['id'] == identifier), None)
    if not selected: raise SettingsError('Cette zone n’est pas accessible dans le compte du projet.')
    # Association only: no DNS change or Worker route is created.
    write_state(folder(runtime) / 'zone.json', selected)
    return refresh(runtime)


def early_hints(runtime, identifier, enabled, expected):
    selected = load(folder(runtime) / 'zone.json')
    if not selected or selected['id'] != identifier: raise SettingsError('Le domaine sélectionné a changé. Actualisez la page.')
    token = credentials(); remote, _ = api('/zones/' + identifier, token); zone = valid_zone(remote, site_config.load(runtime).account_id)
    if zone['id'] != identifier: raise SettingsError('Cloudflare a renvoyé une autre zone. Aucun réglage modifié.')
    if zone['status'] != 'active': raise SettingsError('La zone Cloudflare doit être active.')
    before = setting(zone, token)
    if not before['editable']: raise SettingsError('Ce réglage n’est pas modifiable avec l’accès Cloudflare actuel.')
    if before['value'] != expected: raise SettingsError('Le réglage a changé dans Cloudflare. Actualisez avant de réessayer.')
    value = 'on' if enabled else 'off'
    try:
        api('/zones/' + identifier + '/settings/early_hints', token, 'PATCH', {'value': value})
        after = setting(zone, token)
        if after['value'] != value: raise SettingsError('La nouvelle valeur n’est pas confirmée. Actualisez le réglage.')
    except SettingsError:
        snapshot = cached(runtime); snapshot['early_hints'] = None
        snapshot['message'] = 'Le réglage doit être actualisé avant toute nouvelle modification.'
        write_state(folder(runtime) / 'snapshot.json', snapshot)
        raise
    snapshot = cached(runtime); snapshot.update(early_hints=after, selected_zone=zone,
        checked_at=datetime.now(timezone.utc).isoformat(), connection='connected')
    snapshot.pop('message', None); write_state(folder(runtime) / 'snapshot.json', snapshot)
    return snapshot
