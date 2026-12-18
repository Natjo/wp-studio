"""Local export preferences; no Cloudflare zone or network access required."""
import json

DEFAULTS = {'minify_html': False}


def read(runtime):
    try: value = json.loads((runtime.state / 'export-options.json').read_text())
    except FileNotFoundError: return dict(DEFAULTS)
    if not isinstance(value, dict) or set(value) != set(DEFAULTS) or type(value['minify_html']) is not bool:
        raise ValueError('Options d’export invalides.')
    return value


def save(runtime, enabled):
    if type(enabled) is not bool: raise ValueError('Option de minification invalide.')
    # Deferred import keeps the exporter independent of the release module at import time.
    from starter_release import write_state
    value = {'minify_html': enabled}
    write_state(runtime.state / 'export-options.json', value)
    return value
