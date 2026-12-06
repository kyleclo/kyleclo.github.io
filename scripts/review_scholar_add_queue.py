# /// script
# requires-python = ">=3.11"
# ///
"""Review and update a Google Scholar Add Articles queue."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.scholar_add_queue import (
    ADD_QUEUE_STATUSES,
    default_add_queue_path,
    format_add_queue,
    format_add_queue_item,
    format_add_queue_triage,
    get_queue_item,
    load_add_queue,
    save_add_queue,
    select_queue_items,
    update_queue_item_status,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--queue-file",
        type=Path,
        default=default_add_queue_path(),
        help="Path to the add queue JSON artifact.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser("list", help="List add queue items.")
    list_parser.add_argument("--status", choices=sorted(ADD_QUEUE_STATUSES))
    list_parser.add_argument("--limit", type=int, default=20)
    list_parser.add_argument("--contains", help="Case-insensitive substring filter.")
    list_parser.add_argument("--exclude-contains", help="Case-insensitive substring exclusion.")
    list_parser.add_argument(
        "--triage",
        action="store_true",
        help="Compact triage view with one candidate summary per item.",
    )

    show_parser = subparsers.add_parser("show", help="Show one add queue item.")
    show_parser.add_argument("--id", required=True, help="Queue item id to inspect.")

    update_parser = subparsers.add_parser("update", help="Update one add queue item status.")
    update_parser.add_argument("--id", required=True, help="Queue item id to update.")
    update_parser.add_argument("--status", required=True, choices=sorted(ADD_QUEUE_STATUSES))
    update_parser.add_argument("--note", help="Optional review note to write into the queue item.")

    bulk_parser = subparsers.add_parser("bulk-update", help="Update many add queue items by filter.")
    bulk_parser.add_argument("--status", required=True, choices=sorted(ADD_QUEUE_STATUSES))
    bulk_parser.add_argument("--match-status", choices=sorted(ADD_QUEUE_STATUSES))
    bulk_parser.add_argument("--contains", help="Case-insensitive substring filter.")
    bulk_parser.add_argument("--exclude-contains", help="Case-insensitive substring exclusion.")
    bulk_parser.add_argument("--note", help="Optional review note to write into matching items.")
    bulk_parser.add_argument("--dry-run", action="store_true", help="Print matching items without writing changes.")
    bulk_parser.add_argument("--limit", type=int, help="Optional maximum number of matching items to update.")

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    payload = load_add_queue(args.queue_file)

    if args.command == "list":
        items = select_queue_items(
            payload,
            status=args.status,
            contains=args.contains,
            exclude_contains=args.exclude_contains,
            limit=args.limit,
        )
        formatter = format_add_queue_triage if args.triage else format_add_queue
        print(formatter(items, limit=args.limit))
        return

    if args.command == "show":
        print(format_add_queue_item(get_queue_item(payload, args.id)))
        return

    if args.command == "update":
        updated_payload = update_queue_item_status(
            payload,
            item_id=args.id,
            status=args.status,
            note=args.note,
        )
        save_add_queue(args.queue_file, updated_payload)
        print(format_add_queue_item(get_queue_item(updated_payload, args.id)))
        return

    if args.command == "bulk-update":
        matches = select_queue_items(
            payload,
            status=args.match_status,
            contains=args.contains,
            exclude_contains=args.exclude_contains,
            limit=args.limit,
        )
        if not matches:
            print("No add queue items matched the requested filters.")
            return
        if args.dry_run:
            print(format_add_queue_triage(matches, limit=len(matches)))
            return
        updated_payload = payload
        for item in matches:
            updated_payload = update_queue_item_status(
                updated_payload,
                item_id=item["id"],
                status=args.status,
                note=args.note,
            )
        save_add_queue(args.queue_file, updated_payload)
        updated_matches = [get_queue_item(updated_payload, item["id"]) for item in matches]
        print(format_add_queue_triage(updated_matches, limit=len(updated_matches)))
        return


if __name__ == "__main__":
    main()
