from __future__ import annotations

import tempfile
import unittest
from scholar_test_helpers import approved
from pathlib import Path
from unittest.mock import AsyncMock, patch

from scripts.scholar_operation import atomic_json, fingerprint, identity
from scripts.scholar_add_queue import load_add_queue, select_approved_items
from scripts.run_batch_scholar_add_queue import LIVE_BATCH_CONFIRMATION, run_batch
from scripts.scholar_add_queue import save_add_queue


class TestRunBatchScholarAddQueue(unittest.IsolatedAsyncioTestCase):
    async def test_run_batch_rejects_live_execute_without_confirmation(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue_file = Path(tmpdir) / "add_queue.json"
            save_add_queue(
                queue_file,
                {
                    "generated_at": None,
                    "items": [
                        approved({
                            "id": "add:a",
                            "status": "approved",
                            "approved_by_operator": True,
                            "approved_at": "2026-07-04T00:00:01Z",
                            "doc_id": "a",
                            "title": "A",
                        })
                    ],
                },
            )
            with self.assertRaisesRegex(RuntimeError, "requires"):
                await run_batch(
                    cdp_url="http://127.0.0.1:9223",
                    queue_file=queue_file,
                    execute=True,
                    confirm=None,
                    artifact_dir=None,
                    wait_seconds=20,
                    limit=None,
                )

    async def test_run_batch_processes_approved_items_in_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue_file = Path(tmpdir) / "add_queue.json"
            save_add_queue(
                queue_file,
                {
                    "generated_at": None,
                    "items": [
                        approved({
                            "id": "add:b",
                            "status": "approved",
                            "approved_by_operator": True,
                            "approved_at": "2026-07-04T00:00:02Z",
                            "doc_id": "b",
                            "title": "B",
                        }),
                        approved({
                            "id": "add:a",
                            "status": "approved",
                            "approved_by_operator": True,
                            "approved_at": "2026-07-04T00:00:01Z",
                            "doc_id": "a",
                            "title": "A",
                        }),
                    ],
                },
            )
            manifest = {'cdp_url':'http://127.0.0.1:9223', 'items':[{'id':i['id'],'fingerprint':fingerprint(identity(i))} for i in select_approved_items(load_add_queue(queue_file))]}
            atomic_json(queue_file.with_suffix('.batch.json'), manifest)
            mock = AsyncMock(side_effect=[{"item_id": "add:a", "status":"added"}, {"item_id": "add:b", "status":"added"}])
            with patch("scripts.run_batch_scholar_add_queue.run_queue_item", mock):
                results = await run_batch(
                    cdp_url="http://127.0.0.1:9223",
                    queue_file=queue_file,
                    execute=True,
                    confirm="ADD BATCH " + fingerprint(manifest),
                    artifact_dir=None,
                    wait_seconds=20,
                    limit=None,
                )
        self.assertEqual([call.kwargs["item_id"] for call in mock.await_args_list], ["add:a", "add:b"])
        self.assertEqual([r["item_id"] for r in results], ["add:a", "add:b"])

    async def test_run_batch_respects_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            queue_file = Path(tmpdir) / "add_queue.json"
            save_add_queue(
                queue_file,
                {
                    "generated_at": None,
                    "items": [
                        approved({
                            "id": "add:a",
                            "status": "approved",
                            "approved_by_operator": True,
                            "approved_at": "2026-07-04T00:00:01Z",
                            "doc_id": "a",
                            "title": "A",
                        }),
                        approved({
                            "id": "add:b",
                            "status": "approved",
                            "approved_by_operator": True,
                            "approved_at": "2026-07-04T00:00:02Z",
                            "doc_id": "b",
                            "title": "B",
                        }),
                    ],
                },
            )
            mock = AsyncMock(return_value={"item_id": "add:a"})
            with patch("scripts.run_batch_scholar_add_queue.run_queue_item", mock):
                await run_batch(
                    cdp_url="http://127.0.0.1:9223",
                    queue_file=queue_file,
                    execute=False,
                    confirm=None,
                    artifact_dir=None,
                    wait_seconds=20,
                    limit=1,
                )
        self.assertEqual([call.kwargs["item_id"] for call in mock.await_args_list], ["add:a"])


if __name__ == "__main__":
    unittest.main()
