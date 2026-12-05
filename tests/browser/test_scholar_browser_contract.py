"""Isolated fixture pages via an existing CDP browser; no Scholar requests or account actions."""

import unittest
from playwright.async_api import async_playwright
from scripts.scholar_browser import snapshot, wait_search_results
from scripts.scholar_hygiene.config import get_scholar_user_id


class BrowserContractTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.p = await async_playwright().start()
        self.browser = await self.p.chromium.connect_over_cdp("http://127.0.0.1:9223")
        self.context = await self.browser.new_context()
        self.page = await self.context.new_page()
        await self.context.route(
            "**/*",
            lambda route: route.fulfill(
                status=200, content_type="text/html", body="<html><body></body></html>"
            ),
        )
        await self.page.goto(
            "https://scholar.google.com/citations?user=" + get_scholar_user_id()
        )

    async def asyncTearDown(self):
        await self.context.close()
        await self.browser.close()
        await self.p.stop()

    async def test_loading_is_not_empty_evidence(self):
        await self.page.set_content('<div id="gsc_iads_res">Loading...</div>')
        with self.assertRaisesRegex(RuntimeError, "did not settle"):
            await wait_search_results(self.page, 0.1)
        await self.page.set_content(
            '<div id="gsc_iads_res"><div class="gsc_iadb_art">Actual result</div></div>'
        )
        await wait_search_results(self.page, 0.1)

    async def test_complete_snapshot_and_duplicate_identity_refusal(self):
        row = '<tr class="gsc_a_tr"><td><input type="checkbox" value="a"><a class="gsc_a_at" href="/citations?citation_for_view=a">Paper</a><div class="gs_gray">Author</div><div class="gs_gray">Venue</div></td><td class="gsc_a_y">2026</td></tr>'
        await self.page.set_content(
            '<div id="gsc_prf_in">Profile</div><button id="gsc_bpf_more" disabled>More</button><table>'
            + row
            + "</table>"
        )
        result = await snapshot(self.page)
        self.assertTrue(result["complete"])
        self.assertEqual(result["rows"][0]["row_id"], "a")
        await self.page.locator("table").evaluate(
            '(e, row) => e.insertAdjacentHTML("beforeend",row)', row
        )
        with self.assertRaisesRegex(RuntimeError, "duplicate"):
            await snapshot(self.page)

    async def test_empty_profile_cannot_verify(self):
        await self.page.set_content('<div id="gsc_prf_in">Profile</div>')
        with self.assertRaisesRegex(RuntimeError, "Incomplete"):
            await snapshot(self.page)
