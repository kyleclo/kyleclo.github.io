"""Read-only identity and complete profile snapshots used for verification."""

from __future__ import annotations
import asyncio
from datetime import datetime, timezone
from urllib.parse import urlparse, parse_qs
from scripts.scholar_hygiene.config import get_scholar_user_id


def require_profile(url):
    parsed = urlparse(url)
    if parsed.hostname != "scholar.google.com" or parse_qs(parsed.query).get(
        "user"
    ) != [get_scholar_user_id()]:
        raise RuntimeError("Browser is not on the configured Scholar profile.")


async def snapshot(page, *, refresh=False):
    require_profile(page.url)
    if refresh:
        await page.goto(
            "https://scholar.google.com/citations?user="
            + get_scholar_user_id()
            + "&hl=en"
        )
        require_profile(page.url)
    await page.locator("#gsc_prf_in").wait_for(timeout=20000)
    close = page.locator("#gsc_md_iad-x:visible")
    if await close.count():
        await close.click()
        await page.locator("#gsc_md_iad").wait_for(state="hidden", timeout=20000)
    for step in range(51):
        more = page.locator("#gsc_bpf_more")
        if not await more.count() or await more.is_disabled():
            break
        if step == 50:
            raise RuntimeError("Profile expansion cap reached; snapshot incomplete.")
        count = await page.locator(".gsc_a_tr").count()
        await more.click()
        for _ in range(40):
            if await page.locator(".gsc_a_tr").count() > count:
                break
            await page.wait_for_timeout(250)
        else:
            raise RuntimeError("Profile expansion did not advance.")
    rows = await page.locator(".gsc_a_tr").evaluate_all("""rows => rows.map(r => {
      const link=r.querySelector('.gsc_a_at'); const c=r.querySelector('input[type=checkbox]');
      const meta=r.querySelectorAll('.gs_gray');
      return {row_id:c ? c.value : new URL(link.href).searchParams.get('citation_for_view'),
        title:link.textContent.trim(), num_citations:parseInt((r.querySelector('.gsc_a_c')?.textContent || '0').replace(/[^0-9]/g,'')) || 0, authors:meta[0]?.textContent.trim() || '',
        venue:meta[1]?.textContent.trim() || '', year:r.querySelector('.gsc_a_y')?.textContent.trim() || '',
        detail_url:link.href};})""")
    require_profile(page.url)
    if (
        not rows
        or any(not r["row_id"] for r in rows)
        or len({r["row_id"] for r in rows}) != len(rows)
    ):
        raise RuntimeError("Incomplete or duplicate profile row identities.")
    return {
        "profile_id": get_scholar_user_id(),
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "complete": True,
        "rows": rows,
    }


def verify_delta(before, after, *, removed=(), added_limit=0):
    if (
        not before.get("complete")
        or not after.get("complete")
        or before["profile_id"] != after["profile_id"]
    ):
        return False
    for capture in (before, after):
        ids = [r.get("row_id") for r in capture.get("rows", [])]
        if not ids or any(not key for key in ids) or len(ids) != len(set(ids)):
            return False
    old = {r["row_id"]: r for r in before["rows"]}
    new = {r["row_id"]: r for r in after["rows"]}
    if set(old) - set(new) != set(removed) or len(set(new) - set(old)) > added_limit:
        return False
    for key in set(old) & set(new):
        if any(
            old[key].get(f) != new[key].get(f)
            for f in ("title", "authors", "venue", "year")
        ):
            return False
    return True


async def wait_search_results(page, timeout_seconds=20):
    deadline = asyncio.get_running_loop().time() + timeout_seconds
    while asyncio.get_running_loop().time() < deadline:
        require_profile(page.url)
        if await page.locator(
            '#gs_captcha_ccl:visible, .g-recaptcha:visible, form[action*="Captcha"]:visible'
        ).count():
            raise RuntimeError("CAPTCHA encountered; stop and resolve it manually before collecting evidence.")
        result = page.locator("#gsc_iads_res")
        if await result.count() and await result.is_visible():
            text = (await result.inner_text()).strip().lower()
            if text and "loading..." not in text and "loading…" not in text:
                if await result.locator(".gsc_iadb_art").count() or any(
                    s in text for s in ("no articles", "no results", "did not match")
                ):
                    return
        await page.wait_for_timeout(250)
    raise RuntimeError(
        "Add Articles results did not settle; refusing empty/loading evidence."
    )


async def capture_survivor_detail(page, row, output_path):
    """Capture the surviving paper independently of the profile list."""
    from scripts.parse_scholar_detail_snapshot import parse_snapshot

    await page.goto(row["detail_url"])
    await page.locator("#gsc_oci_title").wait_for(timeout=20000)
    output_path.write_text(await page.content())
    detail = parse_snapshot(output_path)
    actual = (await page.locator("#gsc_oci_title").inner_text()).strip()
    if " ".join(actual.split()).casefold() != " ".join(row["title"].split()).casefold():
        raise RuntimeError(
            "Survivor detail title disagrees with the reviewed profile entry."
        )
    return detail
