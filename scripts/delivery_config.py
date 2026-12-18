"""Portable signed client-site description. No credentials or deployment target."""
import json
import re
from urllib.parse import urlsplit
import uuid
from static_build import require

PATH = 'config/delivery.json'
SERVICE = 'studio-private-api'


def parse(value, project_id=None):
    require(isinstance(value, dict) and set(value) == {'delivery_format', 'agency_id', 'service_id', 'project_id', 'site', 'runtime_format', 'access_policy'}, 'Description de livraison invalide.')
    require(type(value['delivery_format']) is int and value['delivery_format'] == 1
            and type(value['runtime_format']) is int and value['runtime_format'] == 1
            and value['access_policy'] == 'membership-required-v1' and value['service_id'] == SERVICE, 'Politique ou service de livraison non pris en charge.')
    require(isinstance(value['agency_id'], str) and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}', value['agency_id']), 'Agence de livraison invalide.')
    identifier = value['project_id']
    require(isinstance(identifier, str) and str(uuid.UUID(identifier)) == identifier, 'Projet de livraison invalide.')
    require(project_id is None or identifier == project_id, 'Livraison rattachée à un autre projet.')
    site = value['site']
    require(isinstance(site, dict) and set(site) - {'environment', 'environments'} == {'id', 'name', 'subtitle', 'public_origin'}
            and all(isinstance(site.get(key), str) for key in ('id', 'name', 'subtitle', 'public_origin')), 'Identité du site livré invalide.')
    require(re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}', site['id']) and all(
        0 < len(site[key]) <= 100 and not any(ord(c) < 32 for c in site[key]) for key in ('name', 'subtitle')), 'Nom du site livré invalide.')
    url = urlsplit(site['public_origin'])
    require(url.scheme == 'https' and url.hostname and len(url.hostname) <= 253 and '.' in url.hostname
            and re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?', url.hostname)
            and site['public_origin'] == 'https://' + url.hostname
            and url.netloc == url.hostname and not url.username and not url.password and not url.port
            and not url.path and not url.query and not url.fragment, 'Origine du site livré invalide.')
    from site_config import environment_config
    environment_config(site, site['id'])
    return json.loads(json.dumps(value))


def from_site(site, project_id, agency_id='agency-main'):
    if site.managed:
        return parse(site.delivery, project_id)
    identity = {key: getattr(site, key) for key in ('id', 'name', 'subtitle', 'public_origin')}
    if site.environment is not None: identity['environment'] = site.environment
    if site.environments is not None: identity['environments'] = dict(site.environments)
    return parse({'delivery_format': 1, 'agency_id': agency_id, 'service_id': SERVICE, 'project_id': project_id,
        'site': identity, 'runtime_format': 1, 'access_policy': 'membership-required-v1'}, project_id)


def local_configuration(delivery, instance):
    return {'version': 2, 'mode': 'managed', 'instance': instance, 'delivery': parse(delivery)}


def default_instance(delivery):
    return 'starter-' + uuid.UUID(parse(delivery)['project_id']).hex[:16]
