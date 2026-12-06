import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.scholar_hygiene.candidate_decisions import (
    empty_decisions,
    filter_candidates_by_decisions,
    load_candidate_decisions,
    record_candidate_decision,
    save_candidate_decisions,
)


class CandidateDecisionTests(unittest.TestCase):
    def test_missing_file_starts_without_approvals_or_query_history(self):
        with tempfile.TemporaryDirectory() as directory:
            decisions = load_candidate_decisions(Path(directory) / "decisions.json")
        self.assertEqual(decisions["candidate_decisions"], {})
        self.assertNotIn("query_history", decisions)
        self.assertNotIn("approved", decisions)

    def test_round_trip_preserves_historical_dispositions_without_approving(self):
        decisions = empty_decisions()
        decisions["candidate_decisions"]["old"] = {
            "doc_id": "old", "title": "Historical paper", "disposition": "added",
            "decided_at": "2026-07-05T06:00:00Z", "note": "Historical record",
        }
        record_candidate_decision(
            decisions, doc_id="new", title="New paper", disposition="added",
            reason="confirmed_add_articles_mutation",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "decisions.json"
            save_candidate_decisions(decisions, path)
            self.assertEqual(load_candidate_decisions(path), decisions)
        self.assertNotIn("approved_by_operator", decisions["candidate_decisions"]["old"])

    def test_wrong_profile_and_malformed_state_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "decisions.json"
            for payload in (
                {**empty_decisions(), "profile_id": "another-profile"},
                {**empty_decisions(), "candidate_decisions": []},
                {**empty_decisions(), "candidate_decisions": {"a": {"doc_id": "b", "disposition": "added"}}},
                {**empty_decisions(), "candidate_decisions": {"a": {"doc_id": "a", "disposition": "approved"}}},
            ):
                with self.subTest(payload=payload):
                    path.write_text(json.dumps(payload))
                    with self.assertRaises(ValueError):
                        load_candidate_decisions(path)

    def test_completed_candidate_stays_hidden_despite_changed_display_title(self):
        decisions = empty_decisions()
        record_candidate_decision(decisions, doc_id="done", title="Old title", disposition="added", reason="verified")
        rows = [{"doc_id": "done", "title": "Changed title"}, {"doc_id": "new", "title": "New"}]
        self.assertEqual(filter_candidates_by_decisions(rows, decisions), [rows[1]])
        visible = filter_candidates_by_decisions(rows, decisions, include_decided=True)
        self.assertEqual(visible[0]["decision_disposition"], "added")
        self.assertNotIn("decision_disposition", rows[0])


class CompletedCandidateGateTests(unittest.IsolatedAsyncioTestCase):
    async def test_recorded_add_blocks_direct_helper_before_browser_import(self):
        from scripts.mutate_scholar_add_articles import run

        decisions = empty_decisions()
        record_candidate_decision(decisions, doc_id="done", title="Paper", disposition="added", reason="historical")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "decisions.json"
            save_candidate_decisions(decisions, path)
            with (
                patch("scripts.scholar_operation.LOCAL_SCHOLAR_UI_ARTIFACT_DIR", root),
                patch.dict("sys.modules", {"playwright.async_api": None}),
            ):
                with self.assertRaisesRegex(RuntimeError, "recorded added"):
                    await run(
                        cdp_url="unused", doc_id="done", title="Changed title", query=None,
                        target_start=None, find_doc_id_pages=1, confirm=None, execute=False,
                        artifact_dir=root, wait_seconds=1, update_candidate_decisions=True,
                        decisions_path=path,
                    )
            self.assertEqual(load_candidate_decisions(path), decisions)
