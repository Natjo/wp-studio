"""Derive public release files without modifying WordPress or its static snapshot."""
import copy
import mimetypes
from pathlib import Path
import struct
import zlib

from static_build import audit, digest, json_bytes, require


def solid_png(width, height, color):
    def chunk(kind, data):
        return struct.pack('!I', len(data)) + kind + data + struct.pack('!I', zlib.crc32(kind + data))
    pixels = (b'\0' + bytes(color) * width) * height
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!IIBBBBB', width, height, 8, 2, 0, 0, 0)) \
        + chunk(b'IDAT', zlib.compress(pixels)) + chunk(b'IEND', b'')


def derive_public(static_release, source_manifest, projection, storage='assets', variant='base'):
    require(storage in {'assets', 'r2'} and variant in {'base', 'second'}, 'Mode de média ou variante inconnu.')
    audit(static_release / 'public', source_manifest)
    projection = copy.deepcopy(projection)
    files = {name: (static_release / 'public' / name).read_bytes() for name in source_manifest['files']}
    manifest = copy.deepcopy(source_manifest)
    manifest.pop('release_id', None)
    manifest['source_static_release_id'] = source_manifest['release_id']
    external = {}
    media = {}
    change = None
    if variant == 'second':
        # A controlled public candidate; no writes to the editorial MariaDB.
        post = max(projection['posts'], key=lambda item: (item['date_gmt'], item['id']))
        change = {'post_id': post['id'], 'before': post['title']['rendered'],
                  'after': post['title']['rendered'] + ' — Version de test 2'}
        post['title']['rendered'] = change['after']
        replaced = 0
        for name, body in files.items():
            if name.endswith('.html'):
                replaced += body.count(change['before'].encode())
                files[name] = body.replace(change['before'].encode(), change['after'].encode())
        require(replaced > 0, 'Le titre de la variante ne se trouve pas dans le HTML de la fixture.')
    urls = {}
    for path in source_manifest['assets']:
        if not path.startswith('/wp-content/uploads/'):
            continue
        require(path.endswith('.png'), 'Le média de cette fixture doit être un PNG.')
        data = files[path.lstrip('/')]
        require(data.startswith(b'\x89PNG\r\n\x1a\n'), 'Signature PNG invalide.')
        if variant == 'second':
            width, height = struct.unpack('!II', data[16:24])
            require(0 < width <= 2000 and 0 < height <= 2000, 'Dimensions PNG hors fixture.')
            data = solid_png(width, height, (44, 125, 114))
        if storage == 'r2':
            url = '/media/' + digest(data) + '.png'
            urls[path] = url
            external[url] = {'sha256': digest(data), 'size': len(data), 'content_type': mimetypes.guess_type(url)[0]}
            media[Path(url).name] = data
            del files[path.lstrip('/')]
        else:
            files[path.lstrip('/')] = data
    # These are already parsed, root-relative URLs from our audited static build.
    for name in files:
        if Path(name).suffix in {'.html', '.css', '.js'}:
            for old, new in urls.items():
                files[name] = files[name].replace(old.encode(), new.encode())
    manifest['assets'] = sorted(urls.get(path, path) for path in source_manifest['assets'])
    manifest['external_assets'] = external
    manifest['files'] = {name: {'sha256': digest(data), 'size': len(data)} for name, data in sorted(files.items())}
    manifest['release_id'] = 'public-' + digest(json_bytes(manifest))[:20]
    return files, media, manifest, projection, change
