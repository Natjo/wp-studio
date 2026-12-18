"""Reuse a verified export only when its local inputs still match."""
from pathlib import Path
import json

from prototype import ROOT
from static_build import digest, json_bytes, require
import export_options
import site_config


def inputs(runtime):
    report = runtime.report()
    hashes = {}
    # Include PHP, plugins and helpers as well as assets: editorial revision alone
    # cannot detect a theme change. Upload hashes are already in the WP report.
    roots = [runtime.content / name for name in ('themes', 'plugins', 'mu-plugins')]
    roots += [ROOT / 'scripts', ROOT / 'prototype/starter', ROOT / 'cloud/starter-worker/src', ROOT / 'tests']
    for root in roots:
        require(not root.is_symlink(), 'Source de publication liée interdite.')
        for path in sorted(root.rglob('*')):
            if '__pycache__' in path.parts: continue
            require(not path.is_symlink(), 'Lien symbolique dans les sources de publication.')
            if path.is_file(): hashes[str(path)] = digest(path.read_bytes())
    for name in ('package.json', 'package-lock.json', 'prototype/starter/source.json'):
        path = ROOT / name
        hashes[str(path)] = digest(path.read_bytes())
    value = {'site': site_config.load(runtime).as_dict(), 'revision': report['content_revision'], 'runtime': report['runtime'],
             'url': runtime.url, 'options': export_options.read(runtime), 'sources': hashes}
    return digest(json_bytes(value))


def reusable(runtime, marker, fingerprint):
    from starter_release import checked_bundle, directory, RELEASE
    if not isinstance(marker, dict) or marker.get('input_fingerprint') != fingerprint: return None
    release = marker.get('release', '')
    if not isinstance(release, str) or not RELEASE.fullmatch(release): return None
    try:
        bundle, data = checked_bundle(runtime, directory(runtime) / 'releases' / release)
        require(marker.get('source_revision') == data['source_revision'], 'Révision de préparation différente.')
        proof = json.loads((bundle / 'local-verification.json').read_text())
        require(proof.get('release_id') == data['release_id'] and proof.get('status') == 'verified'
                and proof.get('browser') == 'passed', 'Préparation sans test complet.')
    except (OSError, ValueError, RuntimeError): return None
    return bundle, data
