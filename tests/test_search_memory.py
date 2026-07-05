from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from scripts.scholar_hygiene.search_memory import (
    candidate_decision,
    empty_memory,
    filter_candidates_by_memory,
    load_search_memory,
    record_candidate_decision,
    record_query_stop,
    record_scan_page,
    resume_start_for_query,
    save_search_memory,
    title_fingerprint,
)


class TestSearchMemory(unittest.TestCase):
    def test_load_missing_memory_uses_empty_schema(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            memory = load_search_memory(Path(tmpdir) / "missing.json")
        self.assertEqual(memory["version"], 1)
        self.assertEqual(memory["query_history"], {})
        self.assertEqual(memory["candidate_decisions"], {})

    def test_candidate_decision_matches_doc_id_and_title_fingerprint(self) -> None:
        memory = empty_memory()
        record_candidate_decision(
            memory,
            doc_id="doc-1",
            title="  OLMo 2 Furious! ",
            disposition="rejected",
            reason="wrong variant",
        )

        self.assertEqual(
            candidate_decision(memory, {"doc_id": "doc-1", "title": "Other"})["disposition"],
            "rejected",
        )
        self.assertEqual(
            candidate_decision(memory, {"doc_id": "doc-2", "title": "OLMo 2 Furious"})["doc_id"],
            "doc-1",
        )
        self.assertEqual(title_fingerprint("OLMo: 2 Furious"), "olmo 2 furious")

    def test_filter_candidates_suppresses_permanent_decisions(self) -> None:
        memory = empty_memory()
        record_candidate_decision(
            memory,
            doc_id="doc-1",
            title="Rejected Paper",
            disposition="rejected",
            reason="not mine",
        )
        candidates = [
            {"doc_id": "doc-1", "title": "Rejected Paper"},
            {"doc_id": "doc-2", "title": "Undecided Paper"},
        ]

        visible = filter_candidates_by_memory(candidates, memory)
        self.assertEqual([row["doc_id"] for row in visible], ["doc-2"])
        with_decided = filter_candidates_by_memory(candidates, memory, include_decided=True)
        self.assertEqual([row["doc_id"] for row in with_decided], ["doc-1", "doc-2"])
        self.assertEqual(with_decided[0]["memory_disposition"], "rejected")

    def test_record_scan_page_tracks_query_yield_and_decisions(self) -> None:
        memory = empty_memory()
        record_candidate_decision(
            memory,
            doc_id="doc-1",
            title="Already Added",
            disposition="added",
            reason="previously added",
        )
        payload = {
            "search_query": "Kyle Lo",
            "result_stats": {"start": "21", "end": "30", "has_next": "true"},
            "rows": [
                {"doc_id": "doc-1", "title": "Already Added", "in_profile": False},
                {"doc_id": "doc-2", "title": "New Candidate", "in_profile": False},
                {"doc_id": "doc-3", "title": "Profile Row", "in_profile": True},
            ],
        }

        page_yield = record_scan_page(memory, query=" Kyle   Lo ", payload=payload)
        entry = memory["query_history"]["kyle lo"]
        self.assertEqual(page_yield["rows_seen"], 3)
        self.assertEqual(page_yield["new_doc_ids"], 3)
        self.assertEqual(page_yield["new_undecided_doc_ids"], 1)
        self.assertEqual(page_yield["decided_doc_ids"], 1)
        self.assertEqual(page_yield["in_profile_rows"], 1)
        self.assertEqual(entry["pages_reviewed"], 1)
        self.assertEqual(entry["max_start"], 21)

        second_yield = record_scan_page(memory, query="Kyle Lo", payload=payload)
        self.assertEqual(second_yield["new_doc_ids"], 0)
        self.assertEqual(second_yield["new_undecided_doc_ids"], 0)
        self.assertEqual(entry["pages_reviewed"], 1)

    def test_resume_start_uses_overlap(self) -> None:
        memory = empty_memory()
        record_scan_page(
            memory,
            query="Kyle Lo",
            payload={
                "result_stats": {"start": "151", "end": "160", "has_next": "true"},
                "rows": [],
            },
        )

        self.assertEqual(resume_start_for_query(memory, "Kyle Lo", overlap_pages=2), "141")
        self.assertEqual(resume_start_for_query(memory, "Kyle Lo", overlap_pages=0), "161")
        self.assertEqual(resume_start_for_query(memory, "Unknown"), "1")

    def test_save_and_record_query_stop_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "memory.json"
            memory = empty_memory()
            record_query_stop(memory, query="S2ORC", status="exhausted", reason="no_next_page")
            save_search_memory(memory, path)
            loaded = load_search_memory(path)

        self.assertEqual(loaded["query_history"]["s2orc"]["status"], "exhausted")
        self.assertEqual(loaded["query_history"]["s2orc"]["stop_reason"], "no_next_page")


if __name__ == "__main__":
    unittest.main()
