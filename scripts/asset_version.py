"""Version a frontend dependency graph without modifying the WordPress theme."""
from pathlib import Path
import re

from static_build import digest, json_bytes, require, safe_path

ROOT = '/_studio/assets/'
TEXT = {'.css', '.js', '.mjs', '.svg', '.json', '.webmanifest'}
EXTENSIONS = {'.css', '.js', '.mjs', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.avif', '.svg', '.ico', '.woff', '.woff2', '.json', '.webmanifest'}
MAX_SIZE = 25 * 1024 * 1024
POLICY = 'graph-sha256-r2-v1'


def reference(text, original, versioned):
    return text.replace(original, versioned).replace(original.replace('/', r'\/'), versioned.replace('/', r'\/'))


def safe_relative(name):
    return bool(name and safe_path('/' + name) == '/' + name and len(name) <= 1024
        and not any(part.startswith('.') for part in name.split('/'))
        and not re.search(r'(?:^|/)admin(?:[.-]|/)', name) and Path(name).suffix in EXTENSIONS)


def version(files, source_prefix):
    source = {path[len(source_prefix):]: content for path, content in files.items() if path.startswith(source_prefix)}
    require(source, 'Aucun asset du thème à versionner.')
    for name, content in source.items():
        require(safe_relative(name) and len(content) <= MAX_SIZE, 'Asset hors contrat : ' + name)
    revision = digest(json_bytes({name: digest(content) for name, content in sorted(source.items())}))
    prefix = ROOT + revision + '/'
    result = dict(files)  # Keep revalidated aliases for pages from before the migration.
    for name, content in source.items():
        if Path(name).suffix in TEXT: content = reference(content.decode(), source_prefix, prefix).encode()
        result[prefix + name] = content
    return result, {'policy': POLICY, 'revision': revision, 'prefix': prefix}


def audit(data, bundle, source_prefix):
    descriptor = data.get('asset_version')
    if descriptor is None: return
    require(set(descriptor) == {'policy', 'revision', 'prefix'} and descriptor['policy'] == POLICY
        and re.fullmatch(r'[0-9a-f]{64}', descriptor['revision'])
        and descriptor['prefix'] == ROOT + descriptor['revision'] + '/', 'Version d’assets non approuvée.')
    prefix = descriptor['prefix']; original = {}; namespaced = set()
    for path in data['files']:
        if path.startswith(source_prefix):
            name = path[len(source_prefix):]
            require(safe_relative(name), 'Alias d’asset invalide.')
            content = (bundle / 'public' / path.lstrip('/')).read_bytes()
            require(len(content) <= MAX_SIZE, 'Asset trop volumineux.')
            original[name] = digest(content)
            wanted = reference(content.decode(), source_prefix, prefix).encode() if Path(name).suffix in TEXT else content
            target = prefix + name
            require(target in data['files'] and (bundle / 'public' / target.lstrip('/')).read_bytes() == wanted,
                    'Asset versionné différent de son graphe source : ' + name)
        if path.startswith(ROOT): namespaced.add(path)
    require(original and digest(json_bytes(dict(sorted(original.items())))) == descriptor['revision'], 'Empreinte du graphe d’assets différente.')
    require(namespaced == {prefix + name for name in original}, 'Namespace d’assets étranger ou incomplet.')
    for page in data['pages'].values():
        document = (bundle / 'public' / page['file']).read_text()
        require(source_prefix not in document and source_prefix.replace('/', r'\/') not in document,
                'Référence non versionnée dans le HTML public.')


def archive(data, bundle, remote, persist_to=None):
    """The bucket stays private; archive only audited, public frontend files."""
    if not data.get('asset_version'): return
    if remote:
        from r2_sync import sync
        return sync(data, bundle, include_media=False)
    from cloudflare import wrangler
    from site_config import for_release
    site = for_release(data)
    prefix = data['asset_version']['prefix']
    entries = [{'key': 'starter' + path, 'file': str(bundle / 'public' / path.lstrip('/'))}
               for path in sorted(data['files']) if path.startswith(prefix)]
    require(entries, 'Archive d’assets vide.')
    manifest = bundle / 'asset-archive-upload.json'
    manifest.write_bytes(json_bytes(entries))
    args = ['r2', 'bulk', 'put', site.media_bucket, '--filename', manifest, '--content-type', 'application/octet-stream',
            '--concurrency', '12', '--config', bundle / 'wrangler.json', '--force']
    args += ['--remote'] if remote else ['--local', '--persist-to', persist_to or bundle / 'state']
    wrangler(*args, account=site.account_id, capture=True)
