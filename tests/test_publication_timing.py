import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from publication_timing import stage


class PublicationTimingTests(unittest.TestCase):
    def test_records_success_and_failure_without_hiding_error(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            with patch('publication_timing.time.monotonic', side_effect=[10, 12, 20, 23]):
                with stage(folder, 'build'): pass
                with self.assertRaisesRegex(RuntimeError, 'original failure'):
                    with stage(folder, 'test'): raise RuntimeError('original failure')
            stages = json.loads((folder / 'publication-timings.json').read_text())['stages']
            self.assertEqual(stages, {'build': {'seconds': 2, 'status': 'succeeded'},
                                      'test': {'seconds': 3, 'status': 'failed'}})


if __name__ == '__main__': unittest.main()
