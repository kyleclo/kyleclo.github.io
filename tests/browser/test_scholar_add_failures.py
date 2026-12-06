"""Exercise the add helper on intercepted pages in an isolated browser context."""

import json
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from playwright.async_api import async_playwright

from scripts.mutate_scholar_add_articles import run
from scripts.run_next_scholar_add_queue_item import run_queue_item
from scripts.scholar_hygiene.config import get_scholar_user_id
from scripts.scholar_operation import atomic_json, fingerprint, identity


class AddFailureTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addAsyncCleanup(self.cleanup)
        self.root = Path(self.temporary.name)
        self.p = await async_playwright().start()
        self.browser = await self.p.chromium.connect_over_cdp("http://127.0.0.1:9223")
        self.context = await self.browser.new_context(service_workers="block")
        self.clicks = 0
        await self.context.expose_binding("recordAdd", self.record_add)
        await self.context.route("**/*", lambda route: route.fulfill(
            status=200, content_type="text/html", body=self.html
        ))
        await self.context.set_offline(True)
        self.page = await self.context.new_page()
        self.url = "https://scholar.google.com/citations?user=" + get_scholar_user_id()
        await self.set_fixture(self.row())
        # The real helper only sees this new context, never the logged-in context.
        connection = SimpleNamespace(contexts=[self.context], close=AsyncMock())
        self.connect = AsyncMock(return_value=connection)

        @asynccontextmanager
        async def fixture_connection():
            yield SimpleNamespace(chromium=SimpleNamespace(connect_over_cdp=self.connect))

        self.connection_patch = patch("playwright.async_api.async_playwright", fixture_connection)
        self.connection_patch.start()
        self.journal_patch = patch("scripts.scholar_operation.LOCAL_SCHOLAR_UI_ARTIFACT_DIR", self.root)
        self.journal_patch.start()

    async def cleanup(self):
        for name in ("connection_patch", "journal_patch"):
            if hasattr(self, name):
                getattr(self, name).stop()
        if hasattr(self, "context"):
            await self.context.close()
        if hasattr(self, "browser"):
            await self.browser.close()
        if hasattr(self, "p"):
            await self.p.stop()
        self.temporary.cleanup()

    def record_add(self, source):
        self.clicks += 1

    def row(self, doc_id="target", title="Reviewed paper", *, disabled=False, in_profile=False):
        return f'''<div class="gsc_iadb_art">
          <input name="d" type="checkbox" id="cb-{doc_id}" value="{doc_id}" {'disabled' if disabled else ''}>
          <a href="/scholar?oi=bibs&amp;cluster=1">{title}</a><div class="gs_gray">A Author - Venue, 2026</div>
          <span class="gsc_iadb_art_added">{'in profile' if in_profile else ''}</span></div>'''

    async def set_fixture(self, rows, *, add_disabled=False):
        self.html = f'''<html><body>
          <div id="gsc_prf_in">Fixture profile</div><button id="gsc_bpf_more" disabled>More</button>
          <table><tr class="gsc_a_tr"><td><input type="checkbox" value="existing">
          <a class="gsc_a_at" href="/citations?citation_for_view=existing">Existing paper</a>
          <div class="gs_gray">A Author</div><div class="gs_gray">Venue</div></td>
          <td class="gsc_a_y">2026</td></tr></table>
          <div id="gsc_md_iad"><div id="gsc_iads_res">{rows}</div>
          <button id="gsc_iad_add" {'disabled' if add_disabled else ''} onclick="window.recordAdd()">Add</button>
          </div></body></html>'''
        await self.page.goto(self.url)

    async def invoke(self, *, execute=False):
        return await run(
            cdp_url="fixture-only", doc_id="target", title="Reviewed paper", query=None,
            target_start=None, find_doc_id_pages=1, confirm="ADD target" if execute else None,
            execute=execute, artifact_dir=self.root, wait_seconds=0.3,
            update_candidate_decisions=True, decisions_path=self.root / "decisions.json",
        )

    def journal(self):
        return json.loads(next((self.root / "operations").glob("*.json")).read_text())

    async def test_reordered_results_select_exact_candidate_without_clicking(self):
        await self.set_fixture(self.row("other", "Unrelated paper") + self.row())
        result = await self.invoke()
        self.assertEqual(result["summary"]["doc_id"], "target")
        self.assertEqual(self.journal()["state"], "previewed")
        self.assertEqual(self.clicks, 0)

    async def test_disabled_candidate_refused_without_clicking(self):
        await self.set_fixture(self.row(disabled=True))
        with self.assertRaisesRegex(RuntimeError, "disabled"):
            await self.invoke()
        self.assertEqual(self.clicks, 0)

    async def test_already_in_profile_refused_without_clicking(self):
        await self.set_fixture(self.row(disabled=True, in_profile=True))
        with self.assertRaisesRegex(RuntimeError, "already marked in profile"):
            await self.invoke()
        self.assertEqual(self.clicks, 0)

    async def test_changed_title_refused_without_clicking(self):
        await self.set_fixture(self.row(title="Different paper"))
        with self.assertRaisesRegex(RuntimeError, "expected title"):
            await self.invoke()
        self.assertEqual(self.clicks, 0)

    async def test_duplicate_id_with_different_titles_is_ambiguous(self):
        await self.set_fixture(self.row() + self.row(title="Different paper"))
        with self.assertRaisesRegex(RuntimeError, "exactly one"):
            await self.invoke()
        self.assertEqual(self.clicks, 0)

    async def test_metadata_change_after_preview_invalidates_execution(self):
        await self.invoke()
        await self.page.locator(".gsc_iadb_art .gs_gray").evaluate("el => el.textContent = 'Different authors'")
        with self.assertRaisesRegex(RuntimeError, "Preview evidence changed"):
            await self.invoke(execute=True)
        self.assertEqual(self.clicks, 0)
        self.assertFalse(any(a["execute"] for a in self.journal()["attempts"]))

    async def preview_queue(self, authors_venue):
        item = {
            "id": "add:target", "doc_id": "target", "title": "Reviewed paper",
            "authors_venue": authors_venue,
            "status": "approved", "approved_by_operator": True,
        }
        item["approval_fingerprint"] = fingerprint(identity(item))
        queue = self.root / "queue.json"
        atomic_json(queue, {"items": [item]})
        with patch("scripts.run_next_scholar_add_queue_item.CANDIDATE_DECISIONS_FILE", self.root / "decisions.json"):
            return await run_queue_item(
                cdp_url="fixture-only", queue_file=queue, item_id=item["id"],
                execute=False, artifact_dir=self.root, wait_seconds=0.3,
            )

    async def test_queue_preview_requires_reviewed_authors_and_venue(self):
        with self.assertRaisesRegex(RuntimeError, "reviewed authors and venue"):
            await self.preview_queue("Reviewed authors - Venue, 2026")
        self.assertEqual(self.clicks, 0)
        self.assertEqual(self.journal()["state"], "failed")
        self.assertEqual(json.loads((self.root / "queue.json").read_text())["items"][0]["status"], "failed")

    async def test_queue_preview_accepts_matching_reviewed_metadata(self):
        result = await self.preview_queue(" A Author  - Venue, 2026 ")
        self.assertEqual(result["status"], "approved")
        self.assertEqual(self.journal()["state"], "previewed")
        self.assertEqual(self.clicks, 0)

    async def test_disabled_add_button_stops_before_click(self):
        await self.set_fixture(self.row(), add_disabled=True)
        await self.invoke()
        with self.assertRaisesRegex(RuntimeError, "Add button stayed disabled"):
            await self.invoke(execute=True)
        self.assertEqual(self.clicks, 0)

    async def test_unverified_fixture_add_blocks_repeat_execution(self):
        await self.invoke()
        result = await self.invoke(execute=True)
        self.assertEqual(result["outcome"]["verification"]["status"], "needs_verification")
        self.assertEqual(self.journal()["state"], "needs_verification")
        self.assertEqual(self.clicks, 1)
        connections = self.connect.await_count
        with self.assertRaisesRegex(RuntimeError, "refusing to repeat"):
            await self.invoke(execute=True)
        self.assertEqual(self.connect.await_count, connections)
        self.assertEqual(self.clicks, 1)
        self.assertFalse((self.root / "decisions.json").exists())
