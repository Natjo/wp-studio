"""Validated per-site identity and Cloudflare destination; never contains credentials."""
from dataclasses import dataclass
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from static_build import require


@dataclass(frozen=True)
class Site:
    id: str
    name: str
    subtitle: str
    instance: str
    account_id: str | None
    worker_name: str | None
    media_bucket: str | None
    public_origin: str
    managed: bool = False
    delivery: dict | None = None
    environment: str | None = None
    environments: dict | None = None

    def as_dict(self):
        if self.managed:
            from delivery_config import local_configuration
            return local_configuration(self.delivery, self.instance)
        return {'version': 1, 'id': self.id, 'name': self.name, 'subtitle': self.subtitle, 'instance': self.instance,
                'cloudflare': {key: getattr(self, key) for key in ('account_id', 'worker_name', 'media_bucket', 'public_origin')},
                **({'environment': self.environment} if self.environment is not None else {}),
                **({'environments': dict(self.environments)} if self.environments is not None else {})}

    def destination(self):
        return self.account_id, self.worker_name, self.media_bucket, self.public_origin


DEFAULT = Site('lonsdale-starter-2027', 'Lonsdale', 'Starter 2027', 'starter-validated',
               '11d475abe52fc8fef72ce22d84c2dfee', 'wpstudio-starter-4c8ef29e',
               'wpstudio-demo-4c8ef29e-media', 'https://wpstudio-starter-4c8ef29e.natjo.workers.dev')


ENVIRONMENTS = {'local', 'preprod', 'recette', 'prod'}


def environment_config(value, identifier):
    environment = value.get('environment')
    links = value.get('environments')
    require('environment' not in value or isinstance(environment, str) and environment in ENVIRONMENTS, 'Environnement du site invalide.')
    if 'environments' in value:
        require(isinstance(links, dict) and 0 < len(links) <= 4 and set(links) <= ENVIRONMENTS
                and all(isinstance(item, str) and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}', item) for item in links.values())
                and len(set(links.values())) == len(links) and environment in links and links[environment] == identifier,
                'Destinations des environnements invalides.')
    return environment, dict(links) if links is not None else None


def parse(value):
    if isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 2:
        from delivery_config import parse as parse_delivery
        require(set(value) == {'version', 'mode', 'instance', 'delivery'} and value['mode'] == 'managed'
                and isinstance(value['instance'], str) and re.fullmatch(r'starter-[a-z0-9-]{1,24}', value['instance']), 'Configuration de livraison locale invalide.')
        delivery = parse_delivery(value['delivery']); site = delivery['site']
        environment, links = environment_config(site, site['id'])
        return Site(site['id'], site['name'], site['subtitle'], value['instance'], None, None, None, site['public_origin'], True, delivery, environment, links)
    require(isinstance(value, dict) and set(value) - {'environment', 'environments'} == {'version', 'id', 'name', 'subtitle', 'instance', 'cloudflare'}
            and type(value['version']) is int and value['version'] == 1, 'Configuration du site invalide.')
    cloud = value['cloudflare']
    require(isinstance(cloud, dict) and set(cloud) == {'account_id', 'worker_name', 'media_bucket', 'public_origin'}
            and all(isinstance(item, str) for item in [*cloud.values(), value['id'], value['name'], value['subtitle'], value['instance']]),
            'Champs de configuration du site invalides.')
    require(re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}', value['id']) and re.fullmatch(r'starter-[a-z0-9-]{1,24}', value['instance']), 'Identité locale du site invalide.')
    require(all(0 < len(value[key]) <= 100 and not any(ord(c) < 32 for c in value[key]) for key in ('name', 'subtitle')), 'Nom du site invalide.')
    require(re.fullmatch(r'[0-9a-f]{32}', cloud['account_id'])
            and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}', cloud['worker_name'])
            and re.fullmatch(r'[a-z0-9][a-z0-9-]{1,61}[a-z0-9]', cloud['media_bucket']), 'Destination Cloudflare invalide.')
    url = urlsplit(cloud['public_origin'])
    require(url.scheme == 'https' and url.hostname and re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?', url.hostname)
            and '.' in url.hostname and not url.username and not url.password and not url.port
            and not url.path and not url.query and not url.fragment and url.netloc == url.hostname, 'Origine publique du site invalide.')
    if url.hostname.endswith('.workers.dev'):
        require(url.hostname.split('.')[0] == cloud['worker_name'], 'URL workers.dev différente du Worker configuré.')
    environment, links = environment_config(value, value['id'])
    return Site(value['id'], value['name'], value['subtitle'], value['instance'], **cloud, environment=environment, environments=links)


def load(runtime=None):
    if runtime is None: return DEFAULT
    path = runtime.state / 'site.json'
    require(not path.is_symlink(), 'Configuration du site liée interdite.')
    if not path.exists(): return DEFAULT  # Legacy projects and local fixtures.
    require(path.is_file() and not path.is_symlink(), 'Configuration du site liée ou absente.')
    site = parse(json.loads(path.read_text()))
    require(site.instance == runtime.state.name, 'Configuration rattachée à une autre copie locale.')
    return site


def for_release(data):
    site = parse(data['site_config']) if 'site_config' in data else DEFAULT
    require(data.get('public_origin', site.public_origin) == site.public_origin, 'Release rattachée à une autre origine publique.')
    return site


def initialize(runtime):
    """Materialize the existing demo's config once; never rewrite a destination."""
    path = runtime.state / 'site.json'
    require(not path.is_symlink(), 'Configuration du site liée interdite.')
    if path.exists(): return load(runtime)
    require(runtime.state.name == DEFAULT.instance, 'Ce site doit disposer de sa configuration explicite avant ouverture.')
    receipt_path = runtime.state / 'starter-cloud/deployment.json'
    if receipt_path.is_file():
        receipt = json.loads(receipt_path.read_text())
        release = receipt.get('release_id', '')
        require(isinstance(release, str) and re.fullmatch(r'starter-[0-9a-f]{20}', release), 'Reçu du site invalide.')
        data = json.loads((runtime.state / 'starter-cloud/releases' / release / 'release-data.json').read_text())
        require(for_release(data).destination() == DEFAULT.destination()
                and for_release(data).id == DEFAULT.id and for_release(data).instance == DEFAULT.instance, 'Destination existante différente : migration automatique refusée.')
    from starter_release import write_state
    write_state(path, DEFAULT.as_dict())
    return load(runtime)
