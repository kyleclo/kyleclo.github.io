# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "playwright",
# ]
# ///
"""Dry-run or execute one approved Google Scholar Add Articles queue item."""

from __future__ import annotations

import argparse
import asyncio
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.scholar_hygiene.config import LOCAL_SCHOLAR_UI_ARTIFACT_DIR, CANDIDATE_DECISIONS_FILE
from scripts.mutate_scholar_add_articles import build_confirmation_phrase, run as run_add_candidate
from scripts.scholar_add_queue import (
    default_add_queue_path,
    format_add_queue_item,
    get_queue_item,
    load_add_queue,
    save_add_queue,
    select_approved_items,
    update_queue_item_result,
)


def select_approved_item(payload: dict, item_id: str | None) -> dict:
    approved_items = select_approved_items(payload)
    if item_id:
        item = next((candidate for candidate in approved_items if candidate.get("id") == item_id), None)
        if item is None:
            raise RuntimeError(f"Approved add queue item not found: {item_id}")
        return item
    if not approved_items:
        raise RuntimeError("No approved add queue items found.")
    return approved_items[0]


async def run_queue_item(
    *,
    cdp_url: str,
    queue_file: Path,
    item_id: str | None,
    execute: bool,
    artifact_dir: Path | None,
    wait_seconds: int,
) -> dict:
    payload = load_add_queue(queue_file)
    item = select_approved_item(payload, item_id)
    print(format_add_queue_item(item))
    print("")

    if execute:
        pending = update_queue_item_result(payload, item_id=item["id"], result={"reason":"execution started"}, status="executing", increment_execution_attempts=False)
        save_add_queue(queue_file, pending)
        payload = pending
    try:
        result = await run_add_candidate(
            cdp_url=cdp_url,
            doc_id=item["doc_id"],
            title=item.get("title", ""),
            expected_authors_venue=item.get("authors_venue") or "",
            query=item.get("search_query", ""),
            target_start=item.get("target_start", ""),
            find_doc_id_pages=20,
            update_candidate_decisions=True,
            decisions_path=CANDIDATE_DECISIONS_FILE,
            confirm=build_confirmation_phrase(item["doc_id"]) if execute else None,
            execute=execute,
            artifact_dir=artifact_dir or LOCAL_SCHOLAR_UI_ARTIFACT_DIR,
            wait_seconds=wait_seconds,
        )
        updated = update_queue_item_result(
            payload,
            item_id=item["id"],
            result=result or {},
            status=("added" if result.get("outcome", {}).get("verification", {}).get("status") == "verified" else "needs_verification") if execute else "approved",
            increment_execution_attempts=execute,
        )
    except Exception as exc:
        updated = update_queue_item_result(
            payload,
            item_id=item["id"],
            result={
                "error": str(exc),
                "traceback": traceback.format_exc(),
            },
            status="needs_verification" if execute else "failed",
            increment_execution_attempts=execute,
        )
        save_add_queue(queue_file, updated)
        raise

    save_add_queue(queue_file, updated)
    if execute and next(i["status"] for i in updated["items"] if i["id"] == item["id"]) == "needs_verification":
        raise RuntimeError("Operation outcome is uncertain; verify before proceeding.")
    return {
        "item_id": item["id"],
        "doc_id": item.get("doc_id", ""),
        "title": item.get("title", ""),
        "execute": execute,
        "status": next(i["status"] for i in updated["items"] if i["id"] == item["id"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cdp-url", required=True, help="Chrome DevTools URL for an already-open logged-in browser.")
    parser.add_argument(
        "--queue-file",
        type=Path,
        default=default_add_queue_path(),
        help="Path to the add queue JSON artifact.",
    )
    parser.add_argument("--id", help="Optional approved queue item id to run. Defaults to the next approved item.")
    parser.add_argument("--execute", action="store_true", help="Actually add the approved item. Otherwise dry-run only.")
    parser.add_argument("--artifact-dir", type=Path, help="Optional artifact directory override for pre/post evidence.")
    parser.add_argument(
        "--wait-seconds",
        type=int,
        default=20,
        help="How long to wait for the modal and post-click queue change.",
    )
    args = parser.parse_args()
    asyncio.run(
        run_queue_item(
            cdp_url=args.cdp_url,
            queue_file=args.queue_file,
            item_id=args.id,
            execute=args.execute,
            artifact_dir=args.artifact_dir,
            wait_seconds=args.wait_seconds,
        )
    )


if __name__ == "__main__":
    main()
