"""Isolated fixture pages via an existing CDP browser; no Scholar requests or account actions."""

import unittest
from unittest.mock import patch
from playwright.async_api import async_playwright
from scripts.scholar_browser import snapshot, wait_search_results
from scripts.scholar_hygiene.config import get_scholar_user_id


class BrowserContractTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.p = await async_playwright().start()
        self.browser = await self.p.chromium.connect_over_cdp("http://127.0.0.1:9223")
        self.context = await self.browser.new_context(service_workers="block")
        self.page = await self.context.new_page()
        await self.context.route(
            "**/*",
            lambda route: route.fulfill(
                status=200, content_type="text/html", body="<html><body></body></html>"
            ),
        )
        await self.context.set_offline(True)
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

    async def test_wrong_profile_or_login_redirect_cannot_verify(self):
        for url in (
            "https://scholar.google.com/citations?user=someone_else",
            "https://accounts.google.com/login",
        ):
            with self.subTest(url=url):
                await self.page.goto(url)
                with self.assertRaisesRegex(RuntimeError, "configured Scholar profile"):
                    await snapshot(self.page)

    async def test_refresh_redirect_is_rechecked_before_reading_rows(self):
        navigate = self.page.goto

        async def redirected_navigation(*args, **kwargs):
            # Simulate the completed redirect with a separately intercepted navigation.
            return await navigate("https://accounts.google.com/login")

        with patch.object(self.page, "goto", side_effect=redirected_navigation):
            with self.assertRaisesRegex(RuntimeError, "configured Scholar profile"):
                await snapshot(self.page, refresh=True)

    async def test_captcha_over_stale_results_stops_collection(self):
        await self.page.set_content(
            '<div class="g-recaptcha">Verify you are human</div>'
            '<div id="gsc_iads_res"><div class="gsc_iadb_art">Stale result</div></div>'
        )
        with self.assertRaisesRegex(RuntimeError, "CAPTCHA"):
            await wait_search_results(self.page, 0.1)

    async def test_search_results_on_another_profile_are_rejected(self):
        await self.page.goto("https://scholar.google.com/citations?user=someone_else")
        await self.page.set_content('<div id="gsc_iads_res"><div class="gsc_iadb_art">Result</div></div>')
        with self.assertRaisesRegex(RuntimeError, "configured Scholar profile"):
            await wait_search_results(self.page, 0.1)
