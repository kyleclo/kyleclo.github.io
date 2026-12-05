from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.review_scholar_merge_queue import main
from scripts.scholar_merge_queue import load_merge_queue, save_merge_queue


def sample_payload() -> dict:
    return {
        "generated_at": None,
        "items": [
            {
                "id": "merge:dolma:123",
                "status": "discovered",
                "family_label": "Dolma",
                "targets": [
                    {"row_id": "canonical", "title": "Dolma", "citations": "377", "year": "2024"},
                    {"row_id": "variant", "title": "Dolma variant", "citations": "12", "year": "2023"},
                ],
                "review_notes": "",
                "approved_by_operator": False,
            }
        ],
    }


class TestReviewScholarMergeQueueCli(unittest.TestCase):
    def test_approve_records_canonical_row(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue_file = Path(tmpdir) / "merge_queue.json"
            save_merge_queue(queue_file, sample_payload())
            argv = [
                "review_scholar_merge_queue.py",
                "--queue-file",
                str(queue_file),
                "approve",
                "--id",
                "merge:dolma:123",
                "--canonical-row-id",
                "canonical",
                "--note",
                "clear duplicate",
            ]
            with patch.object(sys, "argv", argv):
                main()

            item = load_merge_queue(queue_file)["items"][0]
            self.assertEqual(item["status"], "approved")
            self.assertEqual(item["canonical_row_id"], "canonical")

    def test_apply_decisions_imports_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue_file = Path(tmpdir) / "merge_queue.json"
            decisions_file = Path(tmpdir) / "decisions.jsonl"
            save_merge_queue(queue_file, sample_payload())
            decisions_file.write_text(
                json.dumps(
                    {
                        "id": "merge:dolma:123",
                        "action": "approve",
                        "canonical_row_id": "canonical",
                        "note": "reviewed",
                    }
                )
                + "\n"
            )
            argv = [
                "review_scholar_merge_queue.py",
                "--queue-file",
                str(queue_file),
                "apply-decisions",
                "--file",
                str(decisions_file),
            ]
            with patch.object(sys, "argv", argv):
                main()

            item = load_merge_queue(queue_file)["items"][0]
            self.assertEqual(item["status"], "approved")
            self.assertEqual(item["canonical_title"], "Dolma")


if __name__ == "__main__":
    unittest.main()
