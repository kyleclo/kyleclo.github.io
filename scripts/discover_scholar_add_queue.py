# /// script
# requires-python = ">=3.11"
# ///
"""Build or refresh a review queue from parsed Google Scholar Add Articles artifacts."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.investigate_scholar_ui import default_artifact_dir
from scripts.scholar_add_queue import (
    build_discovered_queue_items_from_artifacts,
    default_add_queue_path,
    format_add_queue,
    load_add_queue,
    merge_discovered_items,
    save_add_queue,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--artifact-dir",
        type=Path,
        default=default_artifact_dir(),
        help="Directory containing parsed *_add_articles.json artifacts.",
    )
    parser.add_argument(
        "--queue-file",
        type=Path,
        default=default_add_queue_path(),
        help="Where the add queue JSON artifact should be written.",
    )
    parser.add_argument(
        "--include-in-profile",
        action="store_true",
        help="Also queue candidates currently marked in profile. Useful only for guardrail testing.",
    )
    parser.add_argument(
        "--include-disabled",
        action="store_true",
        help="Also queue disabled candidates. Useful only for guardrail testing.",
    )
    parser.add_argument("--limit", type=int, default=50, help="Maximum items to print after discovery.")
    args = parser.parse_args()

    discovered = build_discovered_queue_items_from_artifacts(
        args.artifact_dir,
        include_in_profile=args.include_in_profile,
        include_disabled=args.include_disabled,
    )
    payload = merge_discovered_items(load_add_queue(args.queue_file), discovered)
    save_add_queue(args.queue_file, payload)
    print(
        json.dumps(
            {
                "artifact_dir": str(args.artifact_dir),
                "queue_file": str(args.queue_file),
                "discovered_item_count": len(discovered),
                "queue_item_count": len(payload.get("items", [])),
            },
            indent=2,
            sort_keys=True,
        )
    )
    print("")
    print(format_add_queue(discovered, limit=args.limit))


if __name__ == "__main__":
    main()
