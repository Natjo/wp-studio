"""Local installed-site registry. Selection never imports or provisions a site."""
from contextlib import contextmanager
import fcntl
import json
import os
import re
import uuid
from types import SimpleNamespace

from prototype import ROOT
from static_build import require, digest, json_bytes
import site_config

LOCAL = ROOT / '.local'


def installed(instance):
    require(isinstance(instance, str) and re.fullmatch(r'starter-[a-z0-9-]{1,24}', instance), 'Copie locale invalide.')
    folder = LOCAL / instance
    require(not folder.is_symlink() and folder.is_dir() and (folder / 'import-receipt.json').is_file()
            and not (folder / 'import-receipt.json').is_symlink(), 'Projet non installé dans Studio.')
    require((folder / 'site.json').is_file(), 'Configuration explicite requise pour enregistrer ce site.')
    site = site_config.load(SimpleNamespace(state=folder))
    if site.managed:
        receipt = json.loads((folder / 'import-receipt.json').read_text())
        require(receipt.get('signature_verified') is True and receipt.get('delivery_format') == 1
                and receipt.get('publication_mode') == 'managed' and receipt.get('site_id') == site.id
                and receipt.get('project_id') == site.delivery['project_id']
                and receipt.get('delivery_sha256') == digest(json_bytes(site.delivery)), 'Reçu de livraison différent de la configuration du site.')
    return site


def checked(value):
    require(isinstance(value, dict) and set(value) == {'version', 'active', 'sites'} and type(value['version']) is int
            and value['version'] == 1 and isinstance(value['sites'], list) and 0 < len(value['sites']) <= 100, 'Registre des sites invalide.')
    sites = []; seen = {key: set() for key in ('id', 'instance', 'worker', 'bucket', 'origin', 'project')}
    for row in value['sites']:
        require(isinstance(row, dict) and set(row) == {'id', 'instance'}, 'Entrée du registre invalide.')
        site = installed(row['instance']); require(site.id == row['id'], 'Identité du site modifiée.')
        keys = {'id': site.id, 'instance': site.instance, 'origin': site.public_origin}
        receipt = json.loads((LOCAL / site.instance / 'import-receipt.json').read_text())
        if receipt.get('project_id') is not None:
            project = receipt['project_id']
            require(isinstance(project, str) and str(uuid.UUID(project)) == project, 'Projet du reçu invalide.')
            keys['project'] = project
        if not site.managed: keys.update(worker=(site.account_id, site.worker_name), bucket=(site.account_id, site.media_bucket))
        for name, key in keys.items():
            require(key not in seen[name], 'Deux sites partagent la même identité ou destination : ' + name)
            seen[name].add(key)
        sites.append(site)
    require(value['active'] in seen['id'], 'Site actif absent du registre.')
    return sites


@contextmanager
def lock(store):
    store.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(store / 'registry.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX); yield
    finally: os.close(fd)


def read(store):
    path = store / 'sites.json'
    require(not path.is_symlink(), 'Registre lié interdit.')
    if not path.exists():
        with lock(store):
            if not path.exists():
                require(not (LOCAL / site_config.DEFAULT.instance).is_symlink()
                        and (LOCAL / site_config.DEFAULT.instance / 'import-receipt.json').is_file(), 'Aucun site enregistré. Importez et enregistrez un projet.')
                runtime = SimpleNamespace(state=LOCAL / site_config.DEFAULT.instance)
                site_config.initialize(runtime)
                site = installed(site_config.DEFAULT.instance)
                value = {'version': 1, 'active': site.id, 'sites': [{'id': site.id, 'instance': site.instance}]}
                checked(value)
                from starter_release import write_state
                write_state(path, value)
    value = json.loads(path.read_text()); checked(value)
    return value


def sites(store): return checked(read(store))
def active(store):
    value = read(store)
    return next(site for site in checked(value) if site.id == value['active'])

def get(store, identifier):
    site = next((site for site in sites(store) if site.id == identifier), None)
    require(site is not None, 'Site non enregistré.')
    return site


def register(store, instance):
    with lock(store):
        require(not (store / 'sites.json').is_symlink(), 'Registre lié interdit.')
        if not (store / 'sites.json').exists():
            site = installed(instance)
            value = {'version': 1, 'active': site.id, 'sites': [{'id': site.id, 'instance': site.instance}]}
            checked(value)
            from starter_release import write_state
            write_state(store / 'sites.json', value)
            return site
    read(store)
    with lock(store):
        value = read(store); site = installed(instance)
        if any(row == {'id': site.id, 'instance': site.instance} for row in value['sites']): return site
        value['sites'].append({'id': site.id, 'instance': site.instance}); checked(value)
        from starter_release import write_state
        write_state(store / 'sites.json', value)
        return site


def select(store, identifier):
    # Caller holds the global operation lock, so no publication can start mid-switch.
    with lock(store):
        value = read(store); get(store, identifier); value['active'] = identifier
        from starter_release import write_state
        write_state(store / 'sites.json', value)
        return identifier


def navigation(store, selected):
    registered = sites(store)
    by_id = {site.id: site for site in registered}
    def destinations(site):
        links = site.environments or ({site.environment: site.id} if site.environment else {})
        return [(name, by_id[identifier]) for name, identifier in links.items()
                if identifier in by_id and by_id[identifier].environment == name
                and (identifier == site.id or by_id[identifier].environments == site.environments)]
    grouped = {}; current_group = None
    for site in registered:
        targets = destinations(site)
        key = tuple(sorted(item.id for _, item in targets)) if targets else (site.id,)
        if site.id == selected.id: current_group = key
        grouped.setdefault(key, []).append(site)
    projects = []
    for key, group in grouped.items():
        representative = selected if key == current_group else next((site for site in group if site.environment == 'local'), group[0])
        projects.append({'id': representative.id, 'name': representative.name, 'subtitle': representative.subtitle})
    environments = [{'name': name, 'site_id': site.id} for name, site in destinations(selected)]
    return projects, environments


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['list', 'register'])
    parser.add_argument('--instance')
    args = parser.parse_args(); store = LOCAL / 'studio'
    if args.command == 'register': register(store, args.instance)
    value = read(store)
    print(json.dumps({'active': value['active'], 'sites': [site.as_dict() for site in sites(store)]}, ensure_ascii=False, indent=2))
