# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "playwright",
# ]
# ///
"""
Read-only Google Scholar UI investigation helper.

This script exists to test whether a browser automation layer can reliably
assist with Google Scholar profile hygiene work without yet mutating anything.

Typical use:
    uv run playwright install chromium
    uv run scripts/investigate_scholar_ui.py --query "\"paper title\""
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, quote, quote_plus, unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.parse_scholar_add_articles_snapshot import parse_snapshot
from scripts.scholar_hygiene.config import (
    ADD_ARTICLES_MEMORY_FILE,
    LOCAL_SCHOLAR_UI_ARTIFACT_DIR,
    SCHOLAR_UI_ARTIFACT_DIR,
    get_scholar_user_id,
)
from scripts.scholar_hygiene.search_memory import (
    load_search_memory,
    record_query_stop,
    record_scan_page,
    resume_start_for_query,
    save_search_memory,
)


def default_artifact_dir() -> Path:
    return LOCAL_SCHOLAR_UI_ARTIFACT_DIR


def normalize_query_text(text: str) -> str:
    return " ".join((text or "").split())


def extract_query_from_relative_url(url: str) -> str:
    if not url:
        return ""
    parsed = urlsplit(url)
    params = parse_qs(parsed.query)
    return normalize_query_text(unquote(params.get("imq", [""])[0]))


def should_reuse_existing_query_state(
    *,
    requested_query: str,
    current_query: str,
    current_start: str,
    current_doc_ids: tuple[str, ...],
) -> bool:
    return (
        normalize_query_text(current_query) == normalize_query_text(requested_query)
        and bool(current_doc_ids)
        and current_start in {"", "1"}
    )


async def run(
    query: str | None,
    add_articles_queries: list[str],
    capture_profile: bool,
    detail_url: str | None,
    capture_detail: bool,
    capture_current_page: bool,
    wait_for_add_articles: bool,
    trace_navigation: bool,
    wait_for_enter: bool,
    wait_seconds: int,
    artifact_dir: Path,
    cdp_url: str | None,
    use_existing_page: bool,
    parse_add_articles: bool,
    capture_add_articles_pages: int,
    between_pages_seconds: int,
    between_queries_seconds: int,
    update_search_memory: bool = False,
    search_memory_path: Path = ADD_ARTICLES_MEMORY_FILE,
    resume_search_memory: bool = False,
    overlap_pages: int = 2,
    low_yield_stop_pages: int = 0,
) -> None:
    from playwright.async_api import async_playwright

    search_memory = load_search_memory(search_memory_path) if update_search_memory else None

    def page_marker_summary(markers: dict[str, bool]) -> str:
        return ",".join(key for key, value in markers.items() if value)

    scholar_id = get_scholar_user_id()
    profile_url = (
        "https://scholar.google.com/citations"
        f"?view_op=list_works&hl=en&user={scholar_id}"
    )
    search_url = (
        "https://scholar.google.com/scholar?q=" + quote_plus(query)
        if query
        else None
    )
    target_url = detail_url or search_url or profile_url

    async def trace_page_state(page) -> dict[str, object]:
        visible_markers = []
        for selector in [
            "#gsc_prf_in",
            "#gsc_md_iad",
            "#gsc_ia_ac",
            "#gsc_ia_res",
            "#gsc_a_t",
            "#gsc_oci_title",
            ".gs_r.gs_or.gs_scl",
        ]:
            if await page.locator(f"{selector}:visible").count() > 0:
                visible_markers.append(selector)
        return {
            "url": page.url,
            "title": await page.title(),
            "visible_markers": visible_markers,
        }

    async def wait_for_add_articles_ui(page, timeout_seconds: int) -> None:
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        add_articles_ready = False
        last_trace: tuple[str, str] | None = None
        while asyncio.get_running_loop().time() < deadline:
            has_input = await page.locator("#gsc_ia_ac:visible").count() > 0
            has_results = await page.locator("#gsc_ia_res:visible").count() > 0
            has_dialog = await page.locator("#gsc_md_iad:visible").count() > 0
            if trace_navigation:
                trace = await trace_page_state(page)
                trace_key = (trace["url"], "|".join(trace["visible_markers"]))
                if trace_key != last_trace:
                    print("Trace:", trace)
                    last_trace = trace_key
            if has_input or has_results or has_dialog:
                add_articles_ready = True
                break
            await page.wait_for_timeout(1000)
        if not add_articles_ready:
            raise RuntimeError(
                "Timed out waiting for visible add-articles UI "
                "(#gsc_ia_ac, #gsc_ia_res, or #gsc_md_iad)."
            )

    async def wait_for_profile_page(page, timeout_seconds: int) -> None:
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        while asyncio.get_running_loop().time() < deadline:
            has_profile_table = await page.locator(".gsc_a_tr").count() > 0
            has_add_button = await page.locator("#gsc_dd_add-b").count() > 0
            if has_profile_table and has_add_button:
                return
            await page.wait_for_timeout(500)
        raise RuntimeError("Timed out waiting for the Scholar profile page action bar.")

    async def page_markers(page) -> dict[str, bool]:
        return {
            "has_profile_table": await page.locator(".gsc_a_tr").count() > 0,
            "has_profile_name": await page.locator("#gsc_prf_in").count() > 0,
            "has_detail_title": await page.locator("#gsc_oci_title").count() > 0,
            "has_versions_results": await page.locator(".gs_r.gs_or.gs_scl").count() > 0,
            "has_add_articles_input": await page.locator("#gsc_ia_ac:visible").count() > 0,
            "has_add_articles_results": await page.locator("#gsc_ia_res:visible").count() > 0,
            "has_add_articles_dialog": await page.locator("#gsc_md_iad:visible").count() > 0,
        }

    async def add_articles_dom_query(page) -> str:
        data = page.locator("#gsc_iadb_data")
        if await data.count() > 0:
            for attr in ("data-next", "data-prev"):
                value = await data.first.get_attribute(attr)
                query_text = extract_query_from_relative_url(value or "")
                if query_text:
                    return query_text
        if "#d=gsc_md_iad" in page.url and "&u=" in page.url:
            fragment = page.url.split("#", 1)[1]
            params = parse_qs(fragment)
            nested = unquote(params.get("u", [""])[0])
            return extract_query_from_relative_url(nested)
        return ""

    async def add_articles_doc_ids(page) -> tuple[str, ...]:
        inputs = page.locator(".gsc_iadb_art input[name='d']")
        count = await inputs.count()
        values = []
        for index in range(min(count, 10)):
            value = await inputs.nth(index).get_attribute("value")
            if value:
                values.append(value)
        return tuple(values)

    async def set_add_articles_query(page, query_text: str) -> None:
        input_locator = page.locator("#gsc_iads_tsi")
        if await input_locator.count() == 0:
            raise RuntimeError("Could not find Add Articles query input #gsc_iads_tsi.")
        await input_locator.first.evaluate(
            """(el, value) => {
                el.value = value;
                el.dispatchEvent(new Event("input", { bubbles: true }));
                el.dispatchEvent(new Event("change", { bubbles: true }));
            }""",
            query_text,
        )

    async def open_add_articles_modal_from_profile(page, query_text: str) -> None:
        await wait_for_profile_page(page, wait_seconds)
        close_button = page.locator("#gsc_md_iad-x")
        if await close_button.count() > 0:
            modal_root = page.locator("#gsc_md_iad")
            modal_classes = await modal_root.first.get_attribute("class") if await modal_root.count() > 0 else ""
            if modal_classes and "gs_vis" in modal_classes.split():
                await close_button.first.evaluate("(button) => button.click()")
                deadline = asyncio.get_running_loop().time() + wait_seconds
                while asyncio.get_running_loop().time() < deadline:
                    modal_classes = await modal_root.first.get_attribute("class") if await modal_root.count() > 0 else ""
                    if not modal_classes or "gs_vis" not in modal_classes.split():
                        break
                    await page.wait_for_timeout(250)
        add_dropdown = page.locator("#gsc_dd_add-b")
        if await add_dropdown.count() == 0:
            raise RuntimeError("Could not find the profile-page Add control #gsc_dd_add-b.")
        await add_dropdown.first.evaluate("(button) => button.click()")
        menu_item = page.locator("#gsc_dd_add-d a.gs_md_li").filter(has_text="Add articles")
        if await menu_item.count() == 0:
            raise RuntimeError("Could not find the Add articles menu item in the profile menu.")
        await menu_item.first.evaluate("(item) => item.click()")
        await wait_for_add_articles_ui(page, wait_seconds)
        await submit_add_articles_query(page, query_text, wait_seconds)

    async def submit_add_articles_query(page, query_text: str, timeout_seconds: int) -> None:
        form_locator = page.locator("#gsc_iads_frm")
        if await form_locator.count() == 0:
            raise RuntimeError("Could not find Add Articles search form #gsc_iads_frm.")

        normalized_query = normalize_query_text(query_text)
        current_dom_query = await add_articles_dom_query(page)
        current_start = await add_articles_start(page)
        current_doc_ids = await add_articles_doc_ids(page)
        if should_reuse_existing_query_state(
            requested_query=normalized_query,
            current_query=current_dom_query,
            current_start=current_start,
            current_doc_ids=current_doc_ids,
        ):
            await set_add_articles_query(page, query_text)
            return

        previous_url = page.url
        previous_start = await add_articles_start(page)
        previous_dom_query = await add_articles_dom_query(page)
        previous_doc_ids = await add_articles_doc_ids(page)
        await set_add_articles_query(page, query_text)
        await form_locator.first.evaluate("(form) => form.requestSubmit()")

        deadline = asyncio.get_running_loop().time() + timeout_seconds
        while asyncio.get_running_loop().time() < deadline:
            await wait_for_add_articles_ui(page, 2)
            current_start = await add_articles_start(page)
            current_dom_query = await add_articles_dom_query(page)
            current_doc_ids = await add_articles_doc_ids(page)
            url_changed = page.url != previous_url
            start_changed = current_start != previous_start
            query_matches = current_dom_query == normalized_query
            doc_ids_changed = current_doc_ids != previous_doc_ids
            query_changed = current_dom_query != previous_dom_query
            if query_matches and (query_changed or doc_ids_changed or url_changed or start_changed):
                return
            await page.wait_for_timeout(500)
        raise RuntimeError(f"Timed out waiting for Add Articles results for query: {query_text}")

    async def rewind_add_articles_to_first_page(page, timeout_seconds: int, max_steps: int = 5) -> None:
        prev_button = page.locator("#gsc_iads_pp .gsc_pgn_ppr")
        if await prev_button.count() == 0:
            return

        steps = 0
        while steps < max_steps:
            current_start = await add_articles_start(page)
            if current_start in {"", "1"}:
                return
            if await prev_button.first.is_disabled():
                return
            await prev_button.first.click()
            deadline = asyncio.get_running_loop().time() + timeout_seconds
            while asyncio.get_running_loop().time() < deadline:
                await wait_for_add_articles_ui(page, 2)
                new_start = await add_articles_start(page)
                if new_start and new_start != current_start:
                    break
                await page.wait_for_timeout(500)
            steps += 1

        current_start = await add_articles_start(page)
        if current_start not in {"", "1"}:
            raise RuntimeError(
                "Could not rewind Add Articles results to page 1 within the bounded step limit."
            )

    async def page_to_add_articles_start(page, desired_start: str, timeout_seconds: int) -> None:
        if desired_start in {"", "1"}:
            await rewind_add_articles_to_first_page(page, timeout_seconds)
            return
        await rewind_add_articles_to_first_page(page, timeout_seconds)
        try:
            desired = int(desired_start)
        except ValueError as exc:
            raise RuntimeError(
                f"Invalid Add Articles start value for resume: {desired_start!r}"
            ) from exc
        max_steps = 100
        for _ in range(max_steps):
            current_start = await add_articles_start(page)
            if current_start == desired_start:
                return
            if current_start:
                try:
                    current = int(current_start)
                except ValueError:
                    current = 1
                if current > desired:
                    break
            advanced = await advance_add_articles_page(page, timeout_seconds)
            if not advanced:
                break
        raise RuntimeError(
            f"Could not reach Add Articles start={desired_start} within the bounded page limit."
        )

    def page_index_from_start(start: str) -> int:
        try:
            start_number = int(start or "1")
        except ValueError:
            start_number = 1
        return max(1, ((start_number - 1) // 10) + 1)

    async def capture_add_articles_sequence(
        page,
        *,
        query_label: str | None,
    ) -> None:
        if capture_add_articles_pages > 1 and not wait_for_add_articles:
            raise RuntimeError(
                "--capture-add-articles-pages requires --wait-for-add-articles "
                "so the script can verify the modal is present."
            )
        if capture_add_articles_pages > 1 and not (cdp_url and use_existing_page):
            raise RuntimeError(
                "--capture-add-articles-pages requires --cdp-url and "
                "--use-existing-page to preserve the existing logged-in modal state."
            )

        consecutive_low_yield_pages = 0
        pages_captured = 0
        while pages_captured < capture_add_articles_pages:
            current_start = await add_articles_start(page)
            page_index = page_index_from_start(current_start)
            capture_kind = "current page"
            if query_label:
                capture_kind = (
                    f'current page (add articles query "{query_label}" page {page_index})'
                )
            artifacts = await capture_page_artifacts(
                page,
                stem="current_page",
                capture_kind=capture_kind,
            )
            pages_captured += 1

            parsed_payload = artifacts.get("parsed_payload")
            if search_memory is not None and parsed_payload:
                effective_query = query_label or parsed_payload.get("search_query", "")
                page_yield = record_scan_page(
                    search_memory,
                    query=effective_query,
                    payload=parsed_payload,
                )
                save_search_memory(search_memory, search_memory_path)
                print(
                    "Search memory page yield:",
                    json.dumps(page_yield, sort_keys=True),
                )
                if page_yield["new_undecided_doc_ids"] == 0:
                    consecutive_low_yield_pages += 1
                else:
                    consecutive_low_yield_pages = 0
                if (
                    low_yield_stop_pages > 0
                    and consecutive_low_yield_pages >= low_yield_stop_pages
                ):
                    record_query_stop(
                        search_memory,
                        query=effective_query,
                        status="paused",
                        reason=f"low_yield_{low_yield_stop_pages}_pages",
                    )
                    save_search_memory(search_memory, search_memory_path)
                    print(
                        "Stopping query after "
                        f"{consecutive_low_yield_pages} consecutive low-yield page(s)."
                    )
                    return

            next_url = await next_add_articles_url(page)
            if not next_url:
                if search_memory is not None and query_label:
                    record_query_stop(
                        search_memory,
                        query=query_label,
                        status="exhausted",
                        reason="no_next_page",
                    )
                    save_search_memory(search_memory, search_memory_path)
                print(
                    "No further Add Articles page is available; "
                    f"stopping after {pages_captured} page(s)."
                )
                break
            if pages_captured >= capture_add_articles_pages:
                if search_memory is not None and query_label:
                    record_query_stop(search_memory, query=query_label, status="paused", reason="page_cap")
                    save_search_memory(search_memory, search_memory_path)
                return
            print(
                f"Waiting {between_pages_seconds} seconds before advancing "
                "to the next Add Articles page."
            )
            await page.wait_for_timeout(between_pages_seconds * 1000)
            advanced = await advance_add_articles_page(page, wait_seconds)
            if not advanced:
                raise RuntimeError("Modal pagination did not advance; stop for UI review.")
            print("Detected next Add Articles page; capturing.")

    async def capture_page_artifacts(page, *, stem: str, capture_kind: str) -> dict[str, object]:
        if await page.locator("#gsc_md_iad:visible").count():
            from scripts.scholar_browser import wait_search_results
            await wait_search_results(page, wait_seconds)
        artifact_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        screenshot_path = artifact_dir / f"{stem}_{stamp}.png"
        html_path = artifact_dir / f"{stem}_{stamp}.html"
        metadata_path = artifact_dir / f"{stem}_{stamp}_capture.json"
        await page.screenshot(path=str(screenshot_path), full_page=True)
        html = await page.content()
        html_path.write_text(html)
        markers = await page_markers(page)
        metadata_path.write_text(
            json.dumps(
                {
                    "captured_url": page.url,
                    "page_title": await page.title(),
                    "capture_kind": capture_kind,
                    "markers": markers,
                },
                indent=2,
                sort_keys=True,
            )
        )
        print(f"Captured URL: {page.url}")
        print(f"Page title: {await page.title()}")
        print(f"Saved screenshot: {screenshot_path}")
        print(f"Saved HTML: {html_path}")
        print(f"Saved capture metadata: {metadata_path}")

        parsed_path = None
        parsed_payload = None
        if parse_add_articles and (
            markers["has_add_articles_input"]
            or markers["has_add_articles_results"]
            or markers["has_add_articles_dialog"]
        ):
            parsed_path = html_path.with_name(f"{html_path.stem}_add_articles.json")
            parsed_payload = parse_snapshot(html_path)
            parsed_payload["captured_at"] = datetime.now().astimezone().isoformat()
            parsed_payload["captured_url"] = page.url
            parsed_path.write_text(json.dumps(parsed_payload, indent=2, sort_keys=True))
            print(f"Saved parsed Add Articles JSON: {parsed_path}")
            print(f"Candidate rows parsed: {parsed_payload['row_count']}")

        return {
            "screenshot_path": screenshot_path,
            "html_path": html_path,
            "metadata_path": metadata_path,
            "parsed_path": parsed_path,
            "parsed_payload": parsed_payload,
            "markers": markers,
        }

    async def next_add_articles_url(page) -> str:
        data = page.locator("#gsc_iadb_data")
        if await data.count() == 0:
            return ""
        next_url = await data.first.get_attribute("data-next")
        if not next_url:
            return ""
        if "#d=gsc_md_iad" in page.url:
            base_url = page.url.split("#", 1)[0]
            return f"{base_url}#d=gsc_md_iad&u={quote(next_url, safe='')}"
        if next_url.startswith("http://") or next_url.startswith("https://"):
            return next_url
        return "https://scholar.google.com" + next_url

    async def add_articles_start(page) -> str:
        data = page.locator("#gsc_iadb_data")
        if await data.count() == 0:
            return ""
        return await data.first.get_attribute("data-start") or ""

    async def advance_add_articles_page(page, timeout_seconds: int) -> bool:
        next_button = page.locator("#gsc_iads_pp .gsc_pgn_pnx")
        if await next_button.count() == 0:
            return False
        disabled = await next_button.first.is_disabled()
        if disabled:
            return False

        previous_start = await add_articles_start(page)
        await next_button.first.evaluate("(button) => button.click()")
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        while asyncio.get_running_loop().time() < deadline:
            await wait_for_add_articles_ui(page, 2)
            current_start = await add_articles_start(page)
            if current_start and current_start != previous_start:
                return True
            await page.wait_for_timeout(500)
        return False

    async def select_existing_page(context):
        if not use_existing_page or not context.pages:
            return None

        if wait_for_add_articles:
            for candidate in reversed(context.pages):
                markers = await page_markers(candidate)
                if (
                    markers["has_add_articles_input"]
                    or markers["has_add_articles_results"]
                    or markers["has_add_articles_dialog"]
                ):
                    print(
                        "Using an existing page with Add Articles markers:",
                        {
                            "url": candidate.url,
                            "title": await candidate.title(),
                            "markers": page_marker_summary(markers),
                        },
                    )
                    return candidate

        page = context.pages[-1]
        print("Using the most recently open page in the existing browser context.")
        return page

    async with async_playwright() as playwright:
        browser = None
        context = None
        if cdp_url:
            browser = await playwright.chromium.connect_over_cdp(cdp_url)
            if browser.contexts:
                context = browser.contexts[0]
            else:
                context = await browser.new_context()
            existing_page = await select_existing_page(context)
            if existing_page is not None:
                page = existing_page
            else:
                page = await context.new_page()
            print(f"Connected to existing browser over CDP: {cdp_url}")
        else:
            browser = await playwright.chromium.launch(headless=False)
            context = await browser.new_context()
            page = await context.new_page()
        if not (cdp_url and use_existing_page):
            await page.goto(target_url)
            if detail_url:
                print("Opened the requested Scholar detail page.")
            else:
                print("Opened your Scholar profile page.")
        else:
            print("Attached to the existing page without navigation.")
        if add_articles_queries or wait_for_add_articles:
            from scripts.scholar_browser import require_profile
            require_profile(page.url)
        print("Log in manually if Scholar prompts for authentication.")
        if search_url and not detail_url:
            await page.goto(search_url)
            print(f"Opened search results for query: {query}")
        if capture_profile or capture_detail or capture_current_page:
            if capture_detail:
                capture_kind = "detail page"
                stem = "detail_page"
            elif capture_profile:
                capture_kind = "profile page"
                stem = "profile_page"
            else:
                capture_kind = "current page"
                stem = "current_page"
            if wait_for_enter:
                print(
                    "Waiting for manual navigation. Press Enter in the controlling "
                    "terminal when the target Scholar page is visible."
                )
                enter_task = asyncio.create_task(asyncio.to_thread(sys.stdin.readline))
                last_trace: tuple[str, str] | None = None
                while not enter_task.done():
                    if trace_navigation:
                        trace = await trace_page_state(page)
                        trace_key = (trace["url"], "|".join(trace["visible_markers"]))
                        if trace_key != last_trace:
                            print("Trace:", trace)
                            last_trace = trace_key
                    await page.wait_for_timeout(1000)
                print("Received Enter; capturing current page.")
            else:
                if add_articles_queries:
                    print(
                        "Using the current profile page as the starting point for "
                        "curated Add Articles queries."
                    )
                else:
                    print(
                        f"Waiting {wait_seconds} seconds for manual login / page settling "
                        f"before capturing a {capture_kind} screenshot and HTML snapshot."
                    )
                if wait_for_add_articles and not add_articles_queries:
                    await wait_for_add_articles_ui(page, wait_seconds)
                    print("Detected visible add-articles UI; capturing immediately.")
                elif not add_articles_queries:
                    await page.wait_for_timeout(wait_seconds * 1000)
            if add_articles_queries:
                if not wait_for_add_articles:
                    raise RuntimeError(
                        "--add-articles-query requires --wait-for-add-articles."
                    )
                if not (cdp_url and use_existing_page):
                    raise RuntimeError(
                        "--add-articles-query requires --cdp-url and --use-existing-page."
                    )
                for query_index, add_articles_query in enumerate(add_articles_queries, start=1):
                    if query_index > 1:
                        print(
                            f"Waiting {between_queries_seconds} seconds before starting "
                            f'query {query_index}: "{add_articles_query}"'
                        )
                        await page.wait_for_timeout(between_queries_seconds * 1000)
                    else:
                        print(f'Starting Add Articles query 1: "{add_articles_query}"')
                    await open_add_articles_modal_from_profile(page, add_articles_query)
                    await rewind_add_articles_to_first_page(page, wait_seconds)
                    if resume_search_memory and search_memory is not None:
                        desired_start = resume_start_for_query(
                            search_memory,
                            add_articles_query,
                            overlap_pages=overlap_pages,
                        )
                        if desired_start not in {"", "1"}:
                            print(
                                f'Resuming query "{add_articles_query}" '
                                f"from Add Articles start={desired_start}."
                            )
                            await page_to_add_articles_start(
                                page,
                                desired_start,
                                wait_seconds,
                            )
                    print(f'Add Articles results loaded for query: "{add_articles_query}"')
                    await capture_add_articles_sequence(page, query_label=add_articles_query)
            else:
                await capture_add_articles_sequence(
                    page,
                    query_label=query if wait_for_add_articles else None,
                )
            await page.wait_for_timeout(5000)
        else:
            print("This script is read-only. Close the browser window when done.")
            await page.wait_for_timeout(30000)
        await browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", help="Optional Scholar search query to inspect")
    parser.add_argument(
        "--add-articles-query",
        action="append",
        dest="add_articles_queries",
        default=[],
        help=(
            "Curated Add Articles query to run in the already-open modal. "
            "Repeat this flag for multiple queries."
        ),
    )
    parser.add_argument(
        "--max-add-articles-queries",
        type=int,
        default=3,
        help="Safety cap for repeated --add-articles-query. Raise explicitly for broader read-only scans.",
    )
    parser.add_argument(
        "--capture-profile",
        action="store_true",
        help="After a manual-login wait, save a profile screenshot and HTML snapshot.",
    )
    parser.add_argument(
        "--detail-url",
        help="Optional Scholar detail page URL to open instead of the profile page.",
    )
    parser.add_argument(
        "--capture-detail",
        action="store_true",
        help="After a manual-login wait, save a detail-page screenshot and HTML snapshot.",
    )
    parser.add_argument(
        "--capture-current-page",
        action="store_true",
        help="After a manual-login wait, capture whatever Scholar page is currently open.",
    )
    parser.add_argument(
        "--wait-for-add-articles",
        action="store_true",
        help=(
            "Require a visible add-articles UI before capturing; fails if "
            "Scholar never shows #gsc_ia_ac or #gsc_ia_res within the wait window."
        ),
    )
    parser.add_argument(
        "--trace-navigation",
        action="store_true",
        help="While waiting, print URL/title/visible Scholar containers when they change.",
    )
    parser.add_argument(
        "--wait-for-enter",
        action="store_true",
        help="Keep the browser open until Enter is sent on stdin, then capture the current page.",
    )
    parser.add_argument(
        "--wait-seconds",
        type=int,
        default=45,
        help="How long to wait for manual login / page settling before capture.",
    )
    parser.add_argument(
        "--artifact-dir",
        type=Path,
        default=default_artifact_dir(),
        help=(
            "Directory where screenshots and HTML snapshots should be written. "
            f"Defaults to the ignored local path {LOCAL_SCHOLAR_UI_ARTIFACT_DIR}. "
            f"Use {SCHOLAR_UI_ARTIFACT_DIR} only for commit-safe curated notes or evidence."
        ),
    )
    parser.add_argument(
        "--cdp-url",
        help=(
            "Optional Chrome DevTools URL, for example http://127.0.0.1:9222. "
            "Use this to attach to a browser you launched yourself."
        ),
    )
    parser.add_argument(
        "--use-existing-page",
        action="store_true",
        help="When attaching over CDP, use the most recently open existing page instead of opening a new tab.",
    )
    parser.add_argument(
        "--parse-add-articles",
        action="store_true",
        help="When the captured page is an Add Articles modal, also write parsed *_add_articles.json output.",
    )
    parser.add_argument(
        "--capture-add-articles-pages",
        type=int,
        default=1,
        help=(
            "Capture the current Add Articles page plus up to N-1 additional pages via "
            "the modal's data-next URL. Requires --cdp-url, --use-existing-page, and "
            "--wait-for-add-articles."
        ),
    )
    parser.add_argument(
        "--max-add-articles-pages",
        type=int,
        default=3,
        help="Safety cap for --capture-add-articles-pages. Raise explicitly for broader read-only scans.",
    )
    parser.add_argument(
        "--between-pages-seconds",
        type=int,
        default=8,
        help="Delay between bounded Add Articles page loads.",
    )
    parser.add_argument(
        "--between-queries-seconds",
        type=int,
        default=12,
        help="Delay between curated Add Articles queries.",
    )
    parser.add_argument(
        "--update-search-memory",
        action="store_true",
        help="Update the committed Add Articles query/candidate memory from parsed captures.",
    )
    parser.add_argument(
        "--search-memory-path",
        type=Path,
        default=ADD_ARTICLES_MEMORY_FILE,
        help="Path to the Add Articles search memory JSON.",
    )
    parser.add_argument(
        "--resume-search-memory",
        action="store_true",
        help="Resume each query from its prior deepest page with overlap.",
    )
    parser.add_argument(
        "--overlap-pages",
        type=int,
        default=2,
        help="When resuming, repeat this many prior pages before deeper pages.",
    )
    parser.add_argument(
        "--low-yield-stop-pages",
        type=int,
        default=0,
        help="Stop a query after this many consecutive pages with no new undecided doc_ids.",
    )
    args = parser.parse_args()
    if args.capture_add_articles_pages < 1:
        parser.error("--capture-add-articles-pages must be at least 1")
    if args.max_add_articles_pages < 1:
        parser.error("--max-add-articles-pages must be at least 1")
    if args.capture_add_articles_pages > args.max_add_articles_pages:
        parser.error(
            "--capture-add-articles-pages exceeds "
            f"--max-add-articles-pages {args.max_add_articles_pages}"
        )
    if args.max_add_articles_queries < 1:
        parser.error("--max-add-articles-queries must be at least 1")
    if len(args.add_articles_queries) > args.max_add_articles_queries:
        parser.error(
            "--add-articles-query was provided "
            f"{len(args.add_articles_queries)} times, exceeding --max-add-articles-queries "
            f"{args.max_add_articles_queries}"
        )
    if args.overlap_pages < 0:
        parser.error("--overlap-pages must be non-negative")
    if args.low_yield_stop_pages < 0:
        parser.error("--low-yield-stop-pages must be non-negative")
    asyncio.run(
        run(
            args.query,
            args.add_articles_queries,
            capture_profile=args.capture_profile,
            detail_url=args.detail_url,
            capture_detail=args.capture_detail,
            capture_current_page=args.capture_current_page,
            wait_for_add_articles=args.wait_for_add_articles,
            trace_navigation=args.trace_navigation,
            wait_for_enter=args.wait_for_enter,
            wait_seconds=args.wait_seconds,
            artifact_dir=args.artifact_dir,
            cdp_url=args.cdp_url,
            use_existing_page=args.use_existing_page,
            parse_add_articles=args.parse_add_articles,
            capture_add_articles_pages=args.capture_add_articles_pages,
            between_pages_seconds=args.between_pages_seconds,
            between_queries_seconds=args.between_queries_seconds,
            update_search_memory=args.update_search_memory,
            search_memory_path=args.search_memory_path,
            resume_search_memory=args.resume_search_memory,
            overlap_pages=args.overlap_pages,
            low_yield_stop_pages=args.low_yield_stop_pages,
        )
    )


if __name__ == "__main__":
    main()
