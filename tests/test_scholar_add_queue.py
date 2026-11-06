from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.scholar_add_queue import (
    build_discovered_queue_items,
    format_add_queue_item,
    get_queue_item,
    load_add_queue,
    merge_discovered_items,
    queue_item_id,
    save_add_queue,
    select_approved_items,
    update_queue_item_result,
    update_queue_item_status,
)


class TestScholarAddQueue(unittest.TestCase):
    def test_queue_item_id_uses_doc_id(self) -> None:
        self.assertEqual(queue_item_id({"doc_id": "abc123", "title": "Title"}), "add:abc123")

    def test_build_discovered_queue_items_filters_in_profile_by_default(self) -> None:
        items = build_discovered_queue_items(
            [
                {
                    "doc_id": "already",
                    "title": "Already There",
                    "in_profile": True,
                    "disabled": True,
                },
                {
                    "doc_id": "candidate",
                    "title": "Candidate",
                    "authors_venue": "A Author - Venue, 2026",
                    "search_query": "Candidate",
                    "result_rank": 4,
                    "result_stats": {"start": "11"},
                    "artifact_file": "capture.json",
                },
            ]
        )
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], "add:candidate")
        self.assertEqual(items[0]["target_start"], "11")
        self.assertEqual(items[0]["discovery_source"]["result_rank"], 4)

    def test_build_discovered_queue_items_can_include_guardrail_rows(self) -> None:
        items = build_discovered_queue_items(
            [
                {
                    "doc_id": "already",
                    "title": "Already There",
                    "in_profile": True,
                    "disabled": True,
                }
            ],
            include_in_profile=True,
            include_disabled=True,
        )
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0]["in_profile"])
        self.assertTrue(items[0]["disabled"])

    def test_merge_discovered_items_preserves_review_state(self) -> None:
        existing = {
            "generated_at": "2026-07-04T00:00:00Z",
            "items": [
                {
                    "id": "add:abc",
                    "status": "approved",
                    "doc_id": "abc",
                    "title": "Old",
                    "review_notes": "keep note",
                    "approved_by_operator": True,
                }
            ],
        }
        discovered = build_discovered_queue_items(
            [
                {
                    "doc_id": "abc",
                    "title": "New",
                    "search_query": "New",
                    "authors_venue": "Meta",
                }
            ]
        )
        payload = merge_discovered_items(existing, discovered)
        item = get_queue_item(payload, "add:abc")
        self.assertEqual(item["status"], "approved")
        self.assertEqual(item["review_notes"], "keep note")
        self.assertEqual(item["title"], "New")

    def test_update_status_and_select_approved_items(self) -> None:
        payload = {"generated_at": None, "items": build_discovered_queue_items([{"doc_id": "abc", "title": "A"}])}
        updated = update_queue_item_status(payload, item_id="add:abc", status="approved", note="ok")
        item = get_queue_item(updated, "add:abc")
        self.assertTrue(item["approved_by_operator"])
        self.assertEqual(item["review_notes"], "ok")
        self.assertEqual([item["id"] for item in select_approved_items(updated)], ["add:abc"])

    def test_update_result_and_format_item(self) -> None:
        payload = {"generated_at": None, "items": build_discovered_queue_items([{"doc_id": "abc", "title": "A"}])}
        updated = update_queue_item_result(
            payload,
            item_id="add:abc",
            result={"mode": "dry_run"},
            status="approved",
            increment_execution_attempts=False,
        )
        text = format_add_queue_item(get_queue_item(updated, "add:abc"))
        self.assertIn("Result:", text)
        self.assertIn("Doc ID: abc", text)

    def test_load_and_save_add_queue(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "add_queue.json"
            save_add_queue(path, {"generated_at": None, "items": [{"id": "add:x"}]})
            payload = load_add_queue(path)
        self.assertEqual(payload["items"][0]["id"], "add:x")


if __name__ == "__main__":
    unittest.main()
