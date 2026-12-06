import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.scholar_operation import guarded_operation, identity, fingerprint
from scripts.scholar_browser import verify_delta, require_profile
from scripts.scholar_merge_queue import merge_discovered_items, select_approved_items


class SafetyTests(unittest.TestCase):
    def test_new_target_revokes_approval(self):
        old = {
            "id": "x",
            "family_label": "Paper",
            "status": "approved",
            "approved_by_operator": True,
            "canonical_row_id": "a",
            "targets": [
                {"row_id": "a", "title": "Paper"},
                {"row_id": "b", "title": "Paper"},
            ],
        }
        old["approval_fingerprint"] = fingerprint(identity(old))
        new = copy.deepcopy(old)
        new.update(discovered_at="now", discovery_source={})
        new["targets"].append({"row_id": "c", "title": "Paper"})
        updated = merge_discovered_items({"items": [old]}, [new])
        self.assertEqual(select_approved_items(updated), [])
        self.assertEqual(old["status"], "approved")

    def test_legacy_approval_cannot_execute(self):
        self.assertEqual(
            select_approved_items(
                {"items": [{"status": "approved", "approved_by_operator": True}]}
            ),
            [],
        )

    def test_verification_rejects_partial_and_unrelated_changes(self):
        before = {
            "profile_id": "x",
            "complete": True,
            "rows": [
                {"row_id": "a", "title": "A"},
                {"row_id": "b", "title": "A"},
                {"row_id": "c", "title": "C"},
            ],
        }
        after = copy.deepcopy(before)
        after["rows"].pop(1)
        self.assertTrue(verify_delta(before, after, removed={"b"}))
        after["rows"][1]["title"] = "Wrong"
        self.assertFalse(verify_delta(before, after, removed={"b"}))
        after["complete"] = False
        self.assertFalse(verify_delta(before, after, removed={"b"}))

    def test_wrong_profile_refused(self):
        with self.assertRaises(RuntimeError):
            require_profile("https://scholar.google.com/citations?user=someone_else")


class JournalTests(unittest.IsolatedAsyncioTestCase):
    async def assert_changed_specification_cannot_repeat(self, kind, original, changed):
        calls = []

        @guarded_operation(kind)
        async def action(**kwargs):
            calls.append(kwargs)
            return {"summary": {}}

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("scripts.scholar_operation.LOCAL_SCHOLAR_UI_ARTIFACT_DIR", Path(directory)),
        ):
            await action(execute=False, cdp_url="fake", **original)
            path = next((Path(directory) / "operations").glob("*.json"))
            record = json.loads(path.read_text())
            for state in ("needs_verification", "executing", "verified"):
                record["state"] = state
                path.write_text(json.dumps(record))
                before = path.read_bytes()
                with self.assertRaisesRegex(RuntimeError, "refusing to repeat"):
                    await action(execute=False, cdp_url="fake", **changed)
                self.assertEqual(path.read_bytes(), before)
            self.assertEqual(len(calls), 1)
            self.assertEqual(len(list(path.parent.glob("*.json"))), 1)

    async def test_changed_add_title_cannot_bypass_prior_journal(self):
        await self.assert_changed_specification_cannot_repeat(
            "add", {"doc_id": "a", "title": "Paper"},
            {"doc_id": "a", "title": " paper "},
        )

    async def test_reordered_merge_targets_cannot_bypass_prior_journal(self):
        await self.assert_changed_specification_cannot_repeat(
            "merge", {"targets": ["a::Paper", "b::Paper"], "canonical_row_id": "a"},
            {"targets": ["b::paper", "a::paper"], "canonical_row_id": "b"},
        )

    async def test_completed_or_inflight_journal_blocks_even_a_new_preview(self):
        calls = []

        @guarded_operation("add")
        async def action(**kwargs):
            calls.append(kwargs)
            return {"summary": {}}

        with (
            tempfile.TemporaryDirectory() as directory,
            patch("scripts.scholar_operation.LOCAL_SCHOLAR_UI_ARTIFACT_DIR", Path(directory)),
        ):
            args = {"execute": False, "doc_id": "a", "title": "Paper", "cdp_url": "fake"}
            await action(**args)
            path = next((Path(directory) / "operations").glob("*.json"))
            record = json.loads(path.read_text())
            for state in ("verified", "executing", "needs_verification"):
                with self.subTest(state=state):
                    record["state"] = state
                    path.write_text(json.dumps(record))
                    before = path.read_bytes()
                    with self.assertRaisesRegex(RuntimeError, "refusing to repeat"):
                        await action(**args)
                    self.assertEqual(path.read_bytes(), before)
            self.assertEqual(len(calls), 1)

    async def test_uncertain_attempt_blocks_retry_and_preserves_history(self):
        calls = []

        @guarded_operation("add")
        async def action(**kwargs):
            calls.append(kwargs["execute"])
            return {"summary": {"doc_id": "a"}, "outcome": {}}

        with (
            tempfile.TemporaryDirectory() as d,
            patch("scripts.scholar_operation.LOCAL_SCHOLAR_UI_ARTIFACT_DIR", Path(d)),
        ):
            args = {"execute": True, "doc_id": "a", "title": "A", "cdp_url": "fake"}
            with self.assertRaisesRegex(RuntimeError, "preview"):
                await action(**args)
            await action(**{**args, "execute": False})
            await action(**args)
            with self.assertRaisesRegex(RuntimeError, "reconciliation"):
                await action(**args)
            record = json.loads(
                next((Path(d) / "operations").glob("*.json")).read_text()
            )
            self.assertEqual(record["state"], "needs_verification")
            self.assertEqual(len(record["attempts"]), 2)
            self.assertEqual(calls, [False, False, True])

    async def test_exception_after_execution_requires_reconciliation(self):
        @guarded_operation("add")
        async def action(**kwargs):
            if kwargs["execute"]:
                record = json.loads(
                    next((Path(d) / "operations").glob("*.json")).read_text()
                )
                self.assertEqual(record["state"], "executing")
                self.assertTrue(record["attempts"][-1]["execute"])
                self.assertIn("at", record["attempts"][-1])
                self.assertNotIn("completed_at", record["attempts"][-1])
                raise RuntimeError("connection lost")
            return {"summary": {}}

        with (
            tempfile.TemporaryDirectory() as d,
            patch("scripts.scholar_operation.LOCAL_SCHOLAR_UI_ARTIFACT_DIR", Path(d)),
        ):
            await action(execute=False, doc_id="a", title="A", cdp_url="fake")
            with self.assertRaisesRegex(RuntimeError, "connection lost"):
                await action(execute=True, doc_id="a", title="A", cdp_url="fake")
            record = json.loads(
                next((Path(d) / "operations").glob("*.json")).read_text()
            )
            self.assertEqual(record["state"], "needs_verification")


class BatchSafetyTests(unittest.IsolatedAsyncioTestCase):
    async def test_batch_stops_before_second_item_on_uncertain_first(self):
        from unittest.mock import AsyncMock
        from scripts.run_batch_scholar_add_queue import run_batch
        from scripts.scholar_operation import atomic_json

        items = []
        for key in ["a", "b"]:
            item = {
                "id": key,
                "doc_id": key,
                "title": key,
                "status": "approved",
                "approved_by_operator": True,
            }
            item["approval_fingerprint"] = fingerprint(identity(item))
            items.append(item)
        with tempfile.TemporaryDirectory() as d:
            queue = Path(d) / "queue.json"
            atomic_json(queue, {"items": items})
            manifest = {
                "cdp_url": "fake",
                "items": [
                    {"id": i["id"], "fingerprint": fingerprint(identity(i))}
                    for i in items
                ],
            }
            atomic_json(queue.with_suffix(".batch.json"), manifest)
            mock = AsyncMock(return_value={"status": "needs_verification"})
            with patch("scripts.run_batch_scholar_add_queue.run_queue_item", mock):
                with self.assertRaises(RuntimeError):
                    await run_batch(
                        cdp_url="fake",
                        queue_file=queue,
                        execute=True,
                        confirm="ADD BATCH " + fingerprint(manifest),
                        artifact_dir=None,
                        wait_seconds=1,
                        limit=2,
                    )
            self.assertEqual(mock.await_count, 1)


class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.record = {
            "state": "executing",
            "specification": {
                "kind": "merge",
                "profile_id": "x",
                "targets": ["a::Paper", "b::Paper"],
                "canonical_row_id": "a",
            },
            "attempts": [{"execute": True, "at": "2026-11-06T10:00:00+00:00"}],
        }
        self.before = {
            "profile_id": "x",
            "complete": True,
            "captured_at": "2026-11-06T09:59:00+00:00",
            "rows": [
                {"row_id": "a", "title": "Paper"},
                {"row_id": "b", "title": "Paper"},
            ],
        }
        self.after = {
            **self.before,
            "captured_at": "2026-11-06T10:01:00+00:00",
            "rows": [self.before["rows"][0].copy()],
        }

    def test_interrupted_attempt_reconciles_without_reexecution(self):
        from scripts.scholar_reconcile import reconcile

        result = reconcile(self.record, self.before, self.after)
        self.assertEqual(result["state"], "verified")
        self.assertEqual(len(result["attempts"]), 1)
        self.assertEqual(len(result["reconciliations"]), 1)

    def test_timezone_offsets_are_compared_as_instants(self):
        from scripts.scholar_reconcile import reconcile

        self.after["captured_at"] = "2026-11-06T11:00:00+02:00"
        with self.assertRaisesRegex(ValueError, "predate|Fresh"):
            reconcile(self.record, self.before, self.after)
        self.after["captured_at"] = "2026-11-06T03:01:00-07:00"
        self.assertEqual(
            reconcile(self.record, self.before, self.after)["state"], "verified"
        )

    def test_rejects_different_reviewed_title(self):
        from scripts.scholar_reconcile import reconcile

        self.before["rows"][1]["title"] = "Different paper"
        with self.assertRaisesRegex(ValueError, "exact reviewed"):
            reconcile(self.record, self.before, self.after)

    def test_duplicate_ids_cannot_verify(self):
        from scripts.scholar_reconcile import reconcile

        self.after["rows"].append(self.after["rows"][0].copy())
        self.assertEqual(
            reconcile(self.record, self.before, self.after)["state"],
            "needs_verification",
        )

    def test_requires_uncertain_execution_and_aware_times(self):
        from scripts.scholar_reconcile import reconcile

        self.record["state"] = "previewed"
        with self.assertRaisesRegex(ValueError, "interrupted or uncertain"):
            reconcile(self.record, self.before, self.after)
        self.record["state"] = "executing"
        self.after["captured_at"] = "2026-11-06T10:01:00"
        with self.assertRaisesRegex(ValueError, "timezone"):
            reconcile(self.record, self.before, self.after)
