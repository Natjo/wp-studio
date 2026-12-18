"""Incremental staging of audited public objects in the private R2 bucket."""
import hashlib
import json
from pathlib import Path
import re
import ssl
from urllib.parse import urlencode
import urllib.error
import urllib.request

import asset_version
import site_config
from cloudflare import wrangler
from static_build import digest, json_bytes, require


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl): return None


class Inventory:
    def __init__(self, site=None):
        self.site = site or site_config.DEFAULT
        require(not self.site.managed, 'R2 géré par le service agence, aucun accès direct autorisé.')
        from cloud_settings import credentials
        self.token = credentials()

    def page(self, prefix, cursor):
        query = {'prefix': prefix, 'per_page': 1000}
        if cursor: query['cursor'] = cursor
        request = urllib.request.Request(
            f'https://api.cloudflare.com/client/v4/accounts/{self.site.account_id}/r2/buckets/{self.site.media_bucket}/objects?' + urlencode(query),
            headers={'Authorization': 'Bearer ' + self.token, 'User-Agent': 'WP-Static-Studio/0.1'})
        context = ssl.create_default_context(cafile='/etc/ssl/cert.pem') if Path('/etc/ssl/cert.pem').is_file() else ssl.create_default_context()
        try:
            with urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=context)).open(request, timeout=30) as response:
                value = json.loads(response.read(16 * 1024 * 1024))
        except (OSError, ValueError):
            raise RuntimeError('Inventaire R2 indisponible : publication interrompue avant le déploiement.') from None
        require(isinstance(value, dict) and value.get('success') is True, 'Inventaire R2 non confirmé.')
        return value

    def objects(self, prefix):
        result = {}; cursor = None; seen = set()
        for _ in range(10000):
            page = self.page(prefix, cursor)
            rows = page.get('result'); info = page.get('result_info') or {}
            require(isinstance(rows, list) and isinstance(info, dict), 'Inventaire R2 invalide.')
            for row in rows:
                require(isinstance(row, dict) and isinstance(row.get('key'), str)
                        and row['key'].startswith(prefix) and row['key'] not in result, 'Objet R2 inattendu ou dupliqué.')
                result[row['key']] = row
            following = info.get('cursor')
            if not following:
                require(not info.get('is_truncated') and len(rows) < 1000, 'Pagination R2 incomplète.')
                return result
            require(isinstance(following, str) and following not in seen, 'Pagination R2 incohérente.')
            seen.add(following); cursor = following
        raise RuntimeError('Inventaire R2 trop volumineux.')


def entries(data, bundle, include_media=True):
    bundle = Path(bundle).resolve(); result = []
    def append(key, file, expected, content_type, size=None):
        require(file.is_file() and not file.is_symlink() and file.resolve().is_relative_to(bundle), 'Fichier R2 hors export.')
        content = file.read_bytes()
        require(len(content) <= asset_version.MAX_SIZE and digest(content) == expected
                and (size is None or size == len(content)), 'Fichier R2 différent de l’export audité.')
        result.append({'key': key, 'file': str(file), 'size': len(content), 'type': content_type,
                       'md5': hashlib.md5(content, usedforsecurity=False).hexdigest()})
    descriptor = data.get('asset_version')
    if descriptor:
        prefix = descriptor['prefix']
        require(re.fullmatch(r'/_studio/assets/[0-9a-f]{64}/', prefix), 'Namespace R2 invalide.')
        for path, sha in sorted(data['files'].items()):
            if path.startswith(prefix):
                require(asset_version.safe_relative(path[len(prefix):]), 'Asset R2 interdit.')
                append('starter' + path, bundle / 'public' / path.lstrip('/'), sha, 'application/octet-stream')
    if include_media:
        for path, item in sorted(data['media'].items()):
            require(re.fullmatch(r'/media/[0-9a-f]{64}\.(?:jpg|jpeg|png|gif|webp|avif)', path)
                    and item['key'] == 'starter' + path, 'Média R2 interdit.')
            append(item['key'], bundle / path.lstrip('/'), item['sha256'], item['type'], item['size'])
    return result


def matches(entry, remote):
    if not remote: return False
    metadata = remote.get('http_metadata') or {}
    etag = remote.get('etag', '')
    return (isinstance(etag, str) and etag.strip('"') == entry['md5']
            and remote.get('size') == entry['size'] and isinstance(metadata, dict)
            and metadata.get('contentType') == entry['type'] and not metadata.get('contentEncoding'))


def sync(data, bundle, include_media=True):
    site = site_config.for_release(data)
    require(not site.managed, 'R2 géré par le service agence, aucun envoi direct autorisé.')
    from starter_release import write_state
    bundle = Path(bundle)
    wanted = entries(data, bundle, include_media)
    inventory = Inventory(site) if wanted else None
    prefixes = sorted({'starter/media/' if entry['key'].startswith('starter/media/') else
                       'starter' + data['asset_version']['prefix'] for entry in wanted})
    def snapshot():
        result = {}
        for prefix in prefixes: result.update(inventory.objects(prefix))
        return result
    remote = snapshot()
    pending = [entry for entry in wanted if not matches(entry, remote.get(entry['key']))]
    reused = [entry for entry in wanted if matches(entry, remote.get(entry['key']))]
    report = {'release_id': data['release_id'], 'status': 'staging', 'uploaded': 0,
              'reused': len(reused), 'bytes_reused': sum(entry['size'] for entry in reused),
              'bytes_uploaded': 0, 'missing': sum(entry['key'] not in remote for entry in pending),
              'repaired': sum(entry['key'] in remote for entry in pending)}
    write_state(bundle / 'r2-sync-report.json', report)
    for index, content_type in enumerate(sorted({entry['type'] for entry in pending})):
        group = [entry for entry in pending if entry['type'] == content_type]
        manifest = bundle / f'r2-upload-{index}.json'
        manifest.write_bytes(json_bytes([{'key': entry['key'], 'file': entry['file']} for entry in group]))
        wrangler('r2', 'bulk', 'put', site.media_bucket, '--filename', manifest, '--content-type', content_type,
                 '--concurrency', '12', '--config', bundle / 'wrangler.json', '--force', '--remote', account=site.account_id, capture=True)
        report['uploaded'] += len(group); report['bytes_uploaded'] += sum(entry['size'] for entry in group)
        write_state(bundle / 'r2-sync-report.json', report)
    if pending:
        confirmed = snapshot()
        require(all(matches(entry, confirmed.get(entry['key'])) for entry in wanted), 'Envoi R2 non confirmé : déploiement interrompu.')
    report['status'] = 'verified'
    write_state(bundle / 'r2-sync-report.json', report)
    print(f"R2 : {report['reused']} fichiers réutilisés, {report['uploaded']} envoyés ({report['bytes_uploaded']} octets).", flush=True)
    return report
