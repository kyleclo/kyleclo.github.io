import subprocess
import sys
import unittest
from pathlib import Path


class ScholarCliSmokeTests(unittest.TestCase):
    def test_queue_entry_points_work_as_scripts(self):
        root = Path(__file__).resolve().parents[1]
        for name in (
            'run_next_scholar_add_queue_item.py',
            'run_next_scholar_merge_queue_item.py',
            'run_batch_scholar_add_queue.py',
            'mutate_scholar_add_articles.py',
            'investigate_scholar_ui.py',
            'run_scholar_add_articles_scan.py',
            'scholar_hygiene.py',
        ):
            with self.subTest(script=name):
                result = subprocess.run(
                    [sys.executable, str(root / 'scripts' / name), '--help'],
                    cwd=root, capture_output=True, text=True, timeout=20,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('usage:', result.stdout)
