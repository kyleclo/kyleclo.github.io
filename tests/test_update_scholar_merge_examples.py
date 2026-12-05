from __future__ import annotations

import unittest

from scripts.update_scholar_merge_examples import format_examples_note


class TestUpdateScholarMergeExamples(unittest.TestCase):
    def test_format_examples_note_records_approved_and_merged_items(self) -> None:
        note = format_examples_note(
            {
                "generated_at": "2026-07-09T00:00:00Z",
                "items": [
                    {
                        "id": "merge:bloom:123",
                        "status": "approved",
                        "family_label": "BLOOM",
                        "approved_at": "2026-07-09T00:00:01Z",
                        "canonical_row_id": "canonical",
                        "review_notes": "Reviewed by operator",
                        "targets": [
                            {
                                "row_id": "variant",
                                "title": "BLOOM variant",
                                "citations": "0",
                                "year": "2022",
                            },
                            {
                                "row_id": "canonical",
                                "title": "BLOOM",
                                "citations": "2509",
                                "year": "2022",
                            },
                        ],
                    },
                    {
                        "id": "merge:old:123",
                        "status": "merged",
                        "family_label": "Old merge",
                        "approved_at": "2026-07-09T00:00:00Z",
                        "canonical_row_id": "old",
                        "result": {"verification": {"status": "verified_visible_rows"}},
                        "targets": [{"row_id": "old", "title": "Old merge", "citations": "4"}],
                    },
                    {
                        "id": "merge:skip:123",
                        "status": "skipped",
                        "family_label": "Skipped",
                        "canonical_row_id": "skip",
                        "targets": [{"row_id": "skip", "title": "Skipped", "citations": "1"}],
                    },
                ],
            }
        )
        self.assertIn("Recorded examples: `2`", note)
        self.assertIn("## 1. Old merge", note)
        self.assertIn("## 2. BLOOM", note)
        self.assertIn("- * `canonical` BLOOM (citations: 2509, year: 2022)", note)
        self.assertIn("-   `variant` BLOOM variant (citations: 0, year: 2022)", note)
        self.assertIn("Verification: `verified_visible_rows`", note)
        self.assertNotIn("Skipped", note)


if __name__ == "__main__":
    unittest.main()
