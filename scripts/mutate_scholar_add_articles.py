# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "playwright",
# ]
# ///
"""
Bounded Google Scholar Add Articles mutation helper.

This script is intentionally narrow:
- it attaches to an already-open logged-in Scholar session over CDP
- it only acts on one reviewed Add Articles candidate at a time
- it requires an explicit confirmation phrase before clicking Add
- it captures pre/post evidence so the mutation outcome can be reviewed
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.investigate_scholar_ui import (
    default_artifact_dir,
    extract_query_from_relative_url,
    normalize_query_text,
)
from scripts.parse_scholar_add_articles_snapshot import parse_snapshot
from scripts.parse_scholar_add_articles_snapshot import normalize_space
from scripts.scholar_hygiene.config import (
    CANDIDATE_DECISIONS_FILE,
    LOCAL_SCHOLAR_UI_ARTIFACT_DIR,
    SCHOLAR_UI_ARTIFACT_DIR,
)
from scripts.scholar_hygiene.candidate_decisions import (
    load_candidate_decisions,
    record_candidate_decision,
    require_candidate_undecided,
    save_candidate_decisions,
)


def normalize_title_text(text: str) -> str:
    return normalize_space(text).casefold()


def build_confirmation_phrase(doc_id: str) -> str:
    return f"ADD {doc_id}"


def row_matches_expected_title(row_title: str, expected_title: str | None) -> bool:
    if not expected_title:
        return True
    return normalize_title_text(row_title) == normalize_title_text(expected_title)


def choose_target_row(rows: list[dict], doc_id: str, expected_title: str | None) -> dict:
    matches = [row for row in rows if row.get("doc_id") == doc_id]
    if not matches:
        raise RuntimeError(f"Could not find a visible Add Articles row with doc_id={doc_id}.")
    if len(matches) != 1:
        raise RuntimeError(
            f"Expected exactly one visible Add Articles row for doc_id={doc_id}; found {len(matches)}."
        )
    if expected_title and not row_matches_expected_title(matches[0].get("title", ""), expected_title):
        raise RuntimeError(
            "The visible Add Articles row matched the requested doc_id but not the expected title."
        )
    return matches[0]


from scripts.scholar_operation import guarded_operation, atomic_json
from scripts.scholar_browser import snapshot, require_profile, verify_delta


@guarded_operation("add")
async def run(
    *,
    cdp_url: str,
    doc_id: str,
    title: str | None,
    query: str | None,
    target_start: str | None,
    find_doc_id_pages: int,
    confirm: str | None,
    execute: bool,
    artifact_dir: Path,
    wait_seconds: int,
    update_candidate_decisions: bool,
    decisions_path: Path,
    expected_authors_venue: str | None = None,
) -> None:
    require_candidate_undecided(load_candidate_decisions(decisions_path), doc_id)
    from playwright.async_api import async_playwright

    async def page_markers(page) -> dict[str, bool]:
        return {
            "has_add_articles_input": await page.locator("#gsc_ia_ac:visible").count() > 0,
            "has_add_articles_results": await page.locator("#gsc_ia_res:visible").count() > 0,
            "has_add_articles_dialog": await page.locator("#gsc_md_iad:visible").count() > 0,
        }

    async def wait_for_add_articles_ui(page, timeout_seconds: int) -> None:
        deadline = asyncio.get_running_loop().time() + timeout_seconds
        while asyncio.get_running_loop().time() < deadline:
            markers = await page_markers(page)
            if any(markers.values()):
                return
            await page.wait_for_timeout(500)
        raise RuntimeError(
            "Timed out waiting for visible Add Articles UI (#gsc_ia_ac, #gsc_ia_res, or #gsc_md_iad)."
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

    async def select_existing_page(context):
        for candidate in reversed(context.pages):
            markers = await page_markers(candidate)
            if any(markers.values()):
                return candidate
        return context.pages[-1] if context.pages else await context.new_page()

    async def add_articles_rows(page) -> list[dict]:
        from scripts.scholar_browser import wait_search_results
        await wait_search_results(page, wait_seconds)
        return await page.locator(".gsc_iadb_art").evaluate_all(
            """(rows) => rows.map((row) => {
                const checkbox = row.querySelector("input[name='d']");
                const titleLink = row.querySelector("a[href*='view_op=view_citation'], a[href*='oi=bibs']");
                const meta = row.querySelector(".gs_gray");
                const status = row.querySelector(".gsc_iadb_art_added");
                return {
                    doc_id: checkbox ? checkbox.value || "" : "",
                    checkbox_id: checkbox ? checkbox.id || "" : "",
                    disabled: checkbox ? checkbox.disabled : true,
                    checked: checkbox ? checkbox.checked : false,
                    title: titleLink ? (titleLink.textContent || "").trim() : "",
                    authors_venue: meta ? (meta.textContent || "").trim() : "",
                    status_label: status ? (status.textContent || "").trim() : "",
                    in_profile: status ? ((status.textContent || "").trim().toLowerCase() === "in profile") : false,
                };
            })"""
        )

    async def add_articles_input_query(page) -> str:
        input_locator = page.locator("#gsc_iads_tsi")
        if await input_locator.count() == 0:
            return ""
        value = await input_locator.first.input_value()
        return normalize_space(value)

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
        return tuple(row.get("doc_id", "") for row in await add_articles_rows(page) if row.get("doc_id"))

    async def add_articles_start(page) -> str:
        data = page.locator("#gsc_iadb_data")
        if await data.count() == 0:
            return ""
        return await data.first.get_attribute("data-start") or ""

    async def capture_page_artifacts(page, *, stem: str, capture_kind: str) -> dict[str, Path]:
        if await page.locator("#gsc_md_iad:visible").count():
            from scripts.scholar_browser import wait_search_results
            await wait_search_results(page, wait_seconds)
        artifact_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        screenshot_path = artifact_dir / f"{stem}_{stamp}.png"
        html_path = artifact_dir / f"{stem}_{stamp}.html"
        metadata_path = artifact_dir / f"{stem}_{stamp}_capture.json"
        await page.screenshot(path=str(screenshot_path), full_page=True)
        html_path.write_text(await page.content())
        metadata_path.write_text(
            json.dumps(
                {
                    "captured_url": page.url,
                    "page_title": await page.title(),
                    "capture_kind": capture_kind,
                },
                indent=2,
                sort_keys=True,
            )
        )
        if any((await page_markers(page)).values()):
            parsed_path = html_path.with_name(f"{html_path.stem}_add_articles.json")
            parsed = parse_snapshot(html_path)
            parsed.update(captured_at=datetime.now().astimezone().isoformat(), captured_url=page.url)
            atomic_json(parsed_path, parsed)
        return {
            "screenshot_path": screenshot_path,
            "html_path": html_path,
            "metadata_path": metadata_path,
        }

    async def ensure_candidate_selected(page, checkbox_id: str) -> None:
        checkbox = page.locator(f"#{checkbox_id}")
        if await checkbox.count() == 0:
            raise RuntimeError(f"Could not find checkbox #{checkbox_id} for the reviewed candidate.")
        if await checkbox.first.is_disabled():
            raise RuntimeError(f"Checkbox #{checkbox_id} is disabled; refusing to mutate.")
        if not await checkbox.first.is_checked():
            await checkbox.first.evaluate("(node) => node.click()")

    async def set_add_articles_query(page, query_text: str) -> None:
        input_locator = page.locator("#gsc_iads_tsi")
        if await input_locator.count() == 0:
            raise RuntimeError("Could not find Add Articles query input after opening the modal.")
        await input_locator.first.evaluate(
            """(el, value) => {
                el.value = value;
                el.dispatchEvent(new Event("input", { bubbles: true }));
                el.dispatchEvent(new Event("change", { bubbles: true }));
            }""",
            query_text,
        )

    async def submit_add_articles_query(
        page,
        query_text: str,
        expected_visible_doc_id: str | None,
    ) -> None:
        form_locator = page.locator("#gsc_iads_frm")
        if await form_locator.count() == 0:
            raise RuntimeError("Could not find Add Articles form after opening the modal.")

        normalized_query = normalize_query_text(query_text)
        current_dom_query = await add_articles_dom_query(page)
        current_start = await add_articles_start(page)
        current_doc_ids = await add_articles_doc_ids(page)

        previous_url = page.url
        previous_start = current_start
        previous_dom_query = current_dom_query
        previous_doc_ids = current_doc_ids
        await set_add_articles_query(page, query_text)
        await form_locator.first.evaluate("(form) => form.requestSubmit()")

        deadline = asyncio.get_running_loop().time() + wait_seconds
        while asyncio.get_running_loop().time() < deadline:
            await wait_for_add_articles_ui(page, 2)
            current_start = await add_articles_start(page)
            current_dom_query = await add_articles_dom_query(page)
            current_input_query = normalize_query_text(await add_articles_input_query(page))
            current_doc_ids = await add_articles_doc_ids(page)
            url_changed = page.url != previous_url
            start_changed = current_start != previous_start
            query_matches = current_dom_query == normalized_query
            input_matches = current_input_query == normalized_query
            doc_ids_changed = current_doc_ids != previous_doc_ids
            query_changed = current_dom_query != previous_dom_query

            if (
                expected_visible_doc_id
                and expected_visible_doc_id in current_doc_ids
                and input_matches
                and (query_matches or not current_dom_query)
            ):
                return
            if query_matches and (query_changed or doc_ids_changed or url_changed or start_changed):
                return
            await page.wait_for_timeout(500)
        raise RuntimeError(f'Timed out waiting for Add Articles results for query "{query_text}".')

    async def open_add_articles_modal_from_profile(
        page,
        query_text: str,
        expected_visible_doc_id: str | None,
    ) -> None:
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
        await submit_add_articles_query(page, query_text, expected_visible_doc_id)

    async def click_add_button(page) -> None:
        add_button = page.locator("#gsc_iad_add")
        if await add_button.count() == 0:
            raise RuntimeError("Could not find the Add button #gsc_iad_add.")
        deadline = asyncio.get_running_loop().time() + wait_seconds
        while asyncio.get_running_loop().time() < deadline:
            if not await add_button.first.is_disabled():
                await add_button.first.evaluate("(button) => button.click()")
                return
            await page.wait_for_timeout(250)
        raise RuntimeError("The Add button stayed disabled after selecting the candidate.")

    async def advance_add_articles_page(page) -> bool:
        next_button = page.locator("#gsc_iads_pp .gsc_pgn_pnx")
        if await next_button.count() == 0:
            return False
        if await next_button.first.is_disabled():
            return False
        previous_start = await add_articles_start(page)
        await next_button.first.evaluate("(button) => button.click()")
        deadline = asyncio.get_running_loop().time() + wait_seconds
        while asyncio.get_running_loop().time() < deadline:
            await wait_for_add_articles_ui(page, 2)
            current_start = await add_articles_start(page)
            if current_start and current_start != previous_start:
                return True
            await page.wait_for_timeout(250)
        return False

    async def retreat_add_articles_page(page) -> bool:
        prev_button = page.locator("#gsc_iads_pp .gsc_pgn_ppr")
        if await prev_button.count() == 0:
            return False
        if await prev_button.first.is_disabled():
            return False
        previous_start = await add_articles_start(page)
        await prev_button.first.evaluate("(button) => button.click()")
        deadline = asyncio.get_running_loop().time() + wait_seconds
        while asyncio.get_running_loop().time() < deadline:
            await wait_for_add_articles_ui(page, 2)
            current_start = await add_articles_start(page)
            if current_start != previous_start:
                return True
            await page.wait_for_timeout(250)
        return False

    def add_articles_start_matches(current_start: str, desired_start: str) -> bool:
        if desired_start in {"", "1"}:
            return current_start in {"", "1"}
        return current_start == desired_start

    async def page_to_add_articles_start(page, desired_start: str) -> None:
        current_start = await add_articles_start(page)
        if add_articles_start_matches(current_start, desired_start):
            return
        try:
            current_offset = int(current_start or "1")
            desired_offset = int(desired_start or "1")
        except ValueError:
            current_offset = 1
            desired_offset = 1
        max_steps = 20
        for _ in range(max_steps):
            if current_offset > desired_offset:
                changed_page = await retreat_add_articles_page(page)
            else:
                changed_page = await advance_add_articles_page(page)
            if not changed_page:
                break
            current_start = await add_articles_start(page)
            if add_articles_start_matches(current_start, desired_start):
                return
            try:
                current_offset = int(current_start or "1")
            except ValueError:
                current_offset = 1
        raise RuntimeError(
            f"Could not reach Add Articles start={desired_start} within the bounded page limit."
        )

    async def page_has_doc_id(page, target_doc_id: str) -> bool:
        return any(row.get("doc_id") == target_doc_id for row in await add_articles_rows(page))

    async def find_doc_id_across_pages(page, target_doc_id: str, max_pages: int) -> bool:
        if max_pages < 1:
            return False
        if await page_has_doc_id(page, target_doc_id):
            return True
        for _ in range(max_pages - 1):
            advanced = await advance_add_articles_page(page)
            if not advanced:
                return False
            if await page_has_doc_id(page, target_doc_id):
                return True
        return False

    async def wait_for_post_add_change(page, original_rows: list[dict]) -> tuple[dict | None, list[dict]]:
        original_doc_ids = tuple(row.get("doc_id", "") for row in original_rows)
        deadline = asyncio.get_running_loop().time() + wait_seconds
        while asyncio.get_running_loop().time() < deadline:
            await wait_for_add_articles_ui(page, 2)
            rows = await add_articles_rows(page)
            current_doc_ids = tuple(row.get("doc_id", "") for row in rows)
            target_row = next((row for row in rows if row.get("doc_id") == doc_id), None)
            if current_doc_ids != original_doc_ids:
                return target_row, rows
            if target_row is None:
                return None, rows
            if target_row.get("in_profile"):
                return target_row, rows
            await page.wait_for_timeout(500)
        raise RuntimeError(
            "Timed out waiting for an observable Add Articles queue change after clicking Add."
        )

    expected_confirmation = build_confirmation_phrase(doc_id)
    if execute and confirm != expected_confirmation:
        raise RuntimeError(
            f'Explicit confirmation mismatch. Re-run with --confirm "{expected_confirmation}".'
        )

    async with async_playwright() as playwright:
        browser = await playwright.chromium.connect_over_cdp(cdp_url)
        if browser.contexts:
            context = browser.contexts[0]
        else:
            context = await browser.new_context()
        page = await select_existing_page(context)
        require_profile(page.url)
        before_snapshot = await snapshot(page)
        if query:
            expected_visible_doc_id = doc_id if target_start in {"", "1", None} else None
            await open_add_articles_modal_from_profile(
                page,
                query,
                expected_visible_doc_id=expected_visible_doc_id,
            )
        else:
            await wait_for_add_articles_ui(page, wait_seconds)
        if target_start:
            try:
                await page_to_add_articles_start(page, target_start)
            except RuntimeError:
                if find_doc_id_pages <= 1 or not query:
                    raise
                await open_add_articles_modal_from_profile(page, query, doc_id)
                found = await find_doc_id_across_pages(page, doc_id, find_doc_id_pages)
                if not found:
                    raise RuntimeError(
                        f"Could not find doc_id={doc_id} within {find_doc_id_pages} Add Articles pages."
                    )
        elif find_doc_id_pages > 1:
            found = await find_doc_id_across_pages(page, doc_id, find_doc_id_pages)
            if not found:
                raise RuntimeError(
                    f"Could not find doc_id={doc_id} within {find_doc_id_pages} Add Articles pages."
                )

        if find_doc_id_pages > 1 and not await page_has_doc_id(page, doc_id) and query:
            await open_add_articles_modal_from_profile(page, query, doc_id)
            found = await find_doc_id_across_pages(page, doc_id, find_doc_id_pages)
            if not found:
                raise RuntimeError(
                    f"Could not find doc_id={doc_id} within {find_doc_id_pages} Add Articles pages."
                )

        pre_artifacts = await capture_page_artifacts(
            page,
            stem="mutation_pre",
            capture_kind=f"pre-mutation add articles review for {doc_id}",
        )
        baseline_path = pre_artifacts["metadata_path"].with_suffix(".profile.json")
        atomic_json(baseline_path, before_snapshot)
        pre_artifacts["profile_path"] = baseline_path
        rows = await add_articles_rows(page)
        target_row = choose_target_row(rows, doc_id, title)
        if expected_authors_venue is not None and normalize_space(
            target_row.get("authors_venue", "")
        ) != normalize_space(expected_authors_venue):
            raise RuntimeError("The visible candidate does not match the reviewed authors and venue.")
        summary = {
            "doc_id": target_row.get("doc_id", ""),
            "title": target_row.get("title", ""),
            "authors_venue": target_row.get("authors_venue", ""),
            "status_label": target_row.get("status_label", ""),
            "checkbox_id": target_row.get("checkbox_id", ""),
            "pre_artifacts": {key: str(value) for key, value in pre_artifacts.items()},
        }
        print(json.dumps(summary, indent=2, sort_keys=True))

        if target_row.get("in_profile"):
            raise RuntimeError(f"doc_id={doc_id} is already marked in profile; refusing to mutate.")
        if target_row.get("disabled"):
            raise RuntimeError(f"doc_id={doc_id} is disabled in the current modal; refusing to mutate.")
        if not target_row.get("checkbox_id"):
            raise RuntimeError(f"doc_id={doc_id} does not expose a checkbox id; refusing to mutate.")

        if not execute:
            print("")
            print("Dry run only. No mutation was performed.")
            print(f'If this reviewed row is correct, rerun with: --execute --confirm "{expected_confirmation}"')
            await browser.close()
            return {
                "mode": "dry_run",
                "summary": summary,
                "expected_confirmation": expected_confirmation,
            }

        for other in await add_articles_rows(page):
            if other.get("checked") and other.get("doc_id") != doc_id:
                await page.locator("input[id=" + json.dumps(other["checkbox_id"]) + "]").uncheck()
        await ensure_candidate_selected(page, target_row["checkbox_id"])
        if {r["doc_id"] for r in await add_articles_rows(page) if r.get("checked")} != {doc_id}:
            raise RuntimeError("Selected Add Articles rows do not match reviewed candidate.")
        await click_add_button(page)
        await page.wait_for_timeout(1000)
        post_rows = []
        post_row = None
        post_artifacts = await capture_page_artifacts(
            page,
            stem="mutation_post",
            capture_kind=f"post-mutation add articles review for {doc_id}",
        )
        outcome = {
            "doc_id": doc_id,
            "immediate_target_present": post_row is not None,
            "immediate_target_in_profile": bool(post_row and post_row.get("in_profile")),
            "visible_row_count_after": len(post_rows),
            "post_artifacts": {key: str(value) for key, value in post_artifacts.items()},
        }
        after_snapshot = await snapshot(page, refresh=True)
        verified = False
        if query:
            await open_add_articles_modal_from_profile(page, query, doc_id)
            found = await find_doc_id_across_pages(page, doc_id, max(1, find_doc_id_pages))
            fresh = next((r for r in await add_articles_rows(page) if r["doc_id"] == doc_id), {}) if found else {}
            verified = bool(fresh.get("in_profile")) and normalize_title_text(fresh.get("title", "")) == normalize_title_text(target_row["title"]) and verify_delta(before_snapshot, after_snapshot, added_limit=1)
        atomic_json(post_artifacts["metadata_path"].with_suffix(".verification.json"), {"before":before_snapshot,"after":after_snapshot,"verified":verified})
        outcome["verification"] = {"status": "verified" if verified else "needs_verification"}
        if update_candidate_decisions and outcome["verification"]["status"] == "verified":
            decisions = load_candidate_decisions(decisions_path)
            record_candidate_decision(
                decisions,
                doc_id=doc_id,
                title=target_row.get("title", ""),
                authors_venue=target_row.get("authors_venue", ""),
                disposition="added",
                reason="confirmed_add_articles_mutation",
                source_query=query or await add_articles_input_query(page),
            )
            save_candidate_decisions(decisions, decisions_path)
            outcome["candidate_decisions_updated"] = str(decisions_path)
        print("")
        print(json.dumps(outcome, indent=2, sort_keys=True))
        await browser.close()
        return {
            "mode": "execute",
            "summary": summary,
            "outcome": outcome,
            "expected_confirmation": expected_confirmation,
        }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cdp-url", required=True, help="Chrome DevTools URL for an already-open logged-in browser.")
    parser.add_argument("--doc-id", required=True, help="Reviewed Scholar Add Articles doc_id to act on.")
    parser.add_argument("--title", help="Optional exact title check for the reviewed row.")
    parser.add_argument(
        "--query",
        help="Optional Add Articles query to open from the profile page before verifying or mutating.",
    )
    parser.add_argument(
        "--target-start",
        help="Optional Add Articles result-page start offset to reach via bounded DOM pagination.",
    )
    parser.add_argument(
        "--find-doc-id-pages",
        type=int,
        default=1,
        help=(
            "If the reviewed result page has shifted, scan this many Add Articles pages "
            "for the requested doc_id before giving up."
        ),
    )
    parser.add_argument(
        "--confirm",
        help='Explicit confirmation phrase. Must exactly match "ADD <doc_id>" when --execute is used.',
    )
    parser.add_argument(
        "--execute",
        action="store_true",
        help="Actually click the Add button after candidate verification.",
    )
    parser.add_argument(
        "--artifact-dir",
        type=Path,
        default=default_artifact_dir(),
        help=(
            "Directory where pre/post mutation evidence snapshots should be written. "
            f"Defaults to the ignored local path {LOCAL_SCHOLAR_UI_ARTIFACT_DIR}. "
            f"Use {SCHOLAR_UI_ARTIFACT_DIR} only for commit-safe curated notes or evidence."
        ),
    )
    parser.add_argument(
        "--wait-seconds",
        type=int,
        default=20,
        help="How long to wait for the modal and post-click queue change.",
    )
    parser.add_argument(
        "--decisions-path",
        type=Path,
        default=CANDIDATE_DECISIONS_FILE,
        help="Path to the local candidate decisions JSON to update after successful execution.",
    )
    parser.add_argument(
        "--no-update-decisions",
        action="store_true",
        help="Do not record a successful Add in local candidate decisions.",
    )
    args = parser.parse_args()
    asyncio.run(
        run(
            cdp_url=args.cdp_url,
            doc_id=args.doc_id,
            title=args.title,
            query=args.query,
            target_start=args.target_start,
            find_doc_id_pages=args.find_doc_id_pages,
            confirm=args.confirm,
            execute=args.execute,
            artifact_dir=args.artifact_dir,
            wait_seconds=args.wait_seconds,
            update_candidate_decisions=not args.no_update_decisions,
            decisions_path=args.decisions_path,
        )
    )


if __name__ == "__main__":
    main()
