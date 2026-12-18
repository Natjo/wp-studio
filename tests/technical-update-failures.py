#!/usr/bin/env python3
"""Destructive integration scenarios restricted to a dedicated starter-updates-* test copy."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import technical_update as update
from starter import StarterRuntime, THEME
from starter_release import write_state
from static_build import require, fetch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--instance', required=True)
    parser.add_argument('--base-package', required=True, type=Path)
    parser.add_argument('--valid-update', required=True, type=Path)
    args = parser.parse_args()
    require(args.instance.startswith('starter-updates-'), 'Copie réservée aux tests requise.')
    runtime = StarterRuntime(args.instance)
    before = runtime.report(); accounts = update.account_fingerprint(runtime)
    code = update.revision(update.code_index(runtime.content))

    def unchanged():
        require(runtime.report()['content_revision'] == before['content_revision'], 'Contenus modifiés.')
        require(update.account_fingerprint(runtime) == accounts, 'Comptes modifiés.')
        require(update.revision(update.code_index(runtime.content)) == code, 'Code non restauré.')
        require(not update.status(runtime)['recovery_required'], 'Récupération non terminée.')
        fetch(runtime.url + '/')

    progress = lambda phase, percent, message: print(str(percent) + '% — ' + message, flush=True)
    with tempfile.TemporaryDirectory(dir=runtime.state) as temp:
        candidate = Path(temp) / 'wp-content'
        update.copy_code(runtime.content, candidate)
        with (candidate / 'themes' / THEME / 'functions.php').open('a') as stream:
            stream.write('\nfunction studio_deliberate_syntax_error( {\n')
        broken = update.export_update(args.base_package, candidate, 'broken-test')
        try:
            update.apply_update(runtime, broken, progress=progress)
        except (RuntimeError, OSError): pass
        else: raise RuntimeError('Le candidat PHP défectueux a été accepté.')
        unchanged()
        print('Paquet PHP défectueux refusé avant installation ; copie intacte.', flush=True)

    original_swap = update.swap_code
    def fail_after_swap(source, target, scratch):
        original_swap(source, target, scratch)
        raise RuntimeError('Injected test interruption after the code swap')

    with patch.object(update, 'swap_code', side_effect=fail_after_swap):
        try:
            update.apply_update(runtime, args.valid_update, progress=progress)
        except RuntimeError as error:
            require('Injected test interruption' in str(error), 'Échec inattendu pendant le scénario de compensation.')
        else: raise RuntimeError('L’interruption simulée a été ignorée.')
    unchanged()
    proof = {'passed': True, 'invalid_php_rejected': True, 'post_swap_failure_restored': True,
             'content_preserved': True, 'accounts_preserved': True, 'media_preserved': True,
             'code_restored': True, 'local_http_verified': True}
    write_state(runtime.state / 'technical-updates/failure-verification.json', proof)
    print(json.dumps(proof), flush=True)


if __name__ == '__main__': main()
