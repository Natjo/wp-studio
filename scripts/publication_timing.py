"""Local stage durations; no content or credentials in the report."""
from contextlib import contextmanager
import time


@contextmanager
def stage(bundle, name):
    from starter_release import write_state
    import json
    path = bundle / 'publication-timings.json'
    started = time.monotonic(); status = 'failed'
    try:
        yield
        status = 'succeeded'
    finally:
        try: report = json.loads(path.read_text())
        except FileNotFoundError: report = {'stages': {}}
        duration = round(time.monotonic() - started, 3)
        report['stages'][name] = {'seconds': duration, 'status': status}
        write_state(path, report)
        print(f'Publication — {name} : {duration:.3f} s ({status})', flush=True)
