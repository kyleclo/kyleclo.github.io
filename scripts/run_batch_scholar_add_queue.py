# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "playwright",
# ]
# ///
"""Dry-run or execute approved Google Scholar Add Articles queue items serially."""

from __future__ import annotations

import json
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.scholar_operation import atomic_json, identity, fingerprint
from scripts.run_next_scholar_add_queue_item import run_queue_item
from scripts.scholar_add_queue import (
    default_add_queue_path,
    format_add_queue_triage,
    load_add_queue,
    select_approved_items,
)

LIVE_BATCH_CONFIRMATION = "ADD BATCH <manifest fingerprint>"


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
    limit = 5 if limit is None else limit
    if not 1 <= limit <= 5:
        raise ValueError("Add batches must contain between one and five items.")
    manifest_path = queue_file.with_suffix('.batch.json')
    if execute:
        if not manifest_path.exists():
            raise RuntimeError('Live add batch execution requires a successful frozen batch preview.')
        manifest = json.loads(manifest_path.read_text())
        if confirm != 'ADD BATCH ' + fingerprint(manifest):
            raise RuntimeError('Live add batch execution requires the exact manifest confirmation.')
        current = {i['id']:i for i in select_approved_items(load_add_queue(queue_file))}
        approved_items = []
        for entry in manifest['items']:
            item = current.get(entry['id'])
            if item is None or fingerprint(identity(item)) != entry['fingerprint']:
                raise RuntimeError('Frozen batch changed; preview and review again.')
            approved_items.append(item)
        if len(approved_items) > limit or manifest['cdp_url'] != cdp_url:
            raise RuntimeError('Batch limit or browser does not match preview.')
    else:
        approved_items = select_approved_items(load_add_queue(queue_file), limit=limit)
        manifest = {'cdp_url':cdp_url,'items':[{'id':i['id'],'fingerprint':fingerprint(identity(i))} for i in approved_items]}
    if not approved_items:
        raise RuntimeError("No approved add queue items found.")

    print(format_add_queue_triage(approved_items, limit=len(approved_items)))
    print("")

    results = []
    for index, item in enumerate(approved_items, start=1):
        print(f"[{index}/{len(approved_items)}] {item.get('title', '')}")
        if execute:
            current = {i["id"]:i for i in select_approved_items(load_add_queue(queue_file))}
            if item["id"] not in current or fingerprint(identity(current[item["id"]])) != fingerprint(identity(item)):
                raise RuntimeError("Batch candidate changed after preview; stopping.")
        result = await run_queue_item(
            cdp_url=cdp_url,
            queue_file=queue_file,
            item_id=item["id"],
            execute=execute,
            artifact_dir=artifact_dir,
            wait_seconds=wait_seconds,
        )
        if execute and result.get("status") != "added":
            raise RuntimeError("Batch stopped: add did not independently verify.")
        results.append(result)
        print("")
    if not execute:
        atomic_json(manifest_path, manifest)
        print("Review these exact candidates before executing with: --confirm \"ADD BATCH " + fingerprint(manifest) + "\"")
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
