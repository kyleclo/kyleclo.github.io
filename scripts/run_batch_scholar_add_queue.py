# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "playwright",
# ]
# ///
"""Dry-run or execute approved Google Scholar Add Articles queue items serially."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.run_next_scholar_add_queue_item import run_queue_item
from scripts.scholar_add_queue import (
    default_add_queue_path,
    format_add_queue_triage,
    load_add_queue,
    select_approved_items,
)

LIVE_BATCH_CONFIRMATION = "ADD APPROVED"


async def run_batch(
    *,
    cdp_url: str,
    queue_file: Path,
    execute: bool,
    confirm: str | None,
    artifact_dir: Path | None,
    wait_seconds: int,
    limit: int | None,
) -> list[dict]:
    if execute and confirm != LIVE_BATCH_CONFIRMATION:
        raise RuntimeError(f'Live add batch execution requires --confirm "{LIVE_BATCH_CONFIRMATION}".')

    approved_items = select_approved_items(load_add_queue(queue_file), limit=limit)
    if not approved_items:
        raise RuntimeError("No approved add queue items found.")

    print(format_add_queue_triage(approved_items, limit=len(approved_items)))
    print("")

    results = []
    for index, item in enumerate(approved_items, start=1):
        print(f"[{index}/{len(approved_items)}] {item.get('title', '')}")
        result = await run_queue_item(
            cdp_url=cdp_url,
            queue_file=queue_file,
            item_id=item["id"],
            execute=execute,
            artifact_dir=artifact_dir,
            wait_seconds=wait_seconds,
        )
        results.append(result)
        print("")
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cdp-url", required=True, help="Chrome DevTools URL for an already-open logged-in browser.")
    parser.add_argument(
        "--queue-file",
        type=Path,
        default=default_add_queue_path(),
        help="Path to the add queue JSON artifact.",
    )
    parser.add_argument("--execute", action="store_true", help="Actually add approved items. Otherwise dry-run only.")
    parser.add_argument(
        "--confirm",
        help=f'Explicit live batch confirmation. Must exactly match "{LIVE_BATCH_CONFIRMATION}" with --execute.',
    )
    parser.add_argument("--artifact-dir", type=Path, help="Optional artifact directory override for pre/post evidence.")
    parser.add_argument(
        "--wait-seconds",
        type=int,
        default=20,
        help="How long to wait for the modal and post-click queue change.",
    )
    parser.add_argument("--limit", type=int, help="Optional maximum number of approved items to process this run.")
    args = parser.parse_args()
    asyncio.run(
        run_batch(
            cdp_url=args.cdp_url,
            queue_file=args.queue_file,
            execute=args.execute,
            confirm=args.confirm,
            artifact_dir=args.artifact_dir,
            wait_seconds=args.wait_seconds,
            limit=args.limit,
        )
    )


if __name__ == "__main__":
    main()
