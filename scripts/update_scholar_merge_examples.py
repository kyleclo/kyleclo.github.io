from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.scholar_merge_queue import default_merge_queue_path, load_merge_queue, parse_citations


DEFAULT_EXAMPLES_PATH = Path("plans/artifacts/scholar_ui/successful_merge_examples.md")
RECORDED_STATUSES = {"approved", "merged", "needs_verification", "executing"}


def citation_sort_key(target: dict) -> tuple[int, str]:
    return (-parse_citations(target.get("citations", "")), target.get("title", "").casefold())


def item_sort_key(item: dict) -> tuple[str, str]:
    return (
        item.get("approved_at", "") or item.get("discovered_at", ""),
        item.get("family_label", "").casefold(),
    )


def format_target(target: dict, *, canonical_row_id: str) -> str:
    marker = "*" if target.get("row_id") == canonical_row_id else " "
    citations = target.get("citations", "") or "0"
    year = target.get("year", "") or "unknown year"
    return (
        f"- {marker} `{target.get('row_id', '')}` "
        f"{target.get('title', '')} "
        f"(citations: {citations}, year: {year})"
    )


def format_examples_note(payload: dict) -> str:
    items = [
        item
        for item in payload.get("items", [])
        if item.get("status") in RECORDED_STATUSES and item.get("canonical_row_id")
    ]
    items.sort(key=item_sort_key)

    lines = [
        "# Reviewed Google Scholar Merge Operations",
        "",
        "This file is generated from `plans/artifacts/scholar_ui/merge_queue.json`.",
        "It records merge families that were reviewed and approved, including completed live merges.",
        "",
        f"Queue generated at: `{payload.get('generated_at') or 'unknown'}`",
        f"Recorded examples: `{len(items)}`",
        "",
        "`*` marks the reviewed canonical row.",
        "",
    ]
    if not items:
        lines.append("No reviewed merge examples have been recorded yet.")
        lines.append("")
        return "\n".join(lines)

    for index, item in enumerate(items, start=1):
        lines.extend(
            [
                f"## {index}. {item.get('family_label', '')}",
                "",
                f"- Status: `{item.get('status', '')}`",
                f"- Queue id: `{item.get('id', '')}`",
                f"- Approved at: `{item.get('approved_at', 'unknown')}`",
                f"- Canonical row: `{item.get('canonical_row_id', '')}`",
            ]
        )
        if item.get("review_notes"):
            lines.append(f"- Review note: {item.get('review_notes', '')}")
        verification = ((item.get("result") or {}).get("verification") or {}).get("status")
        if verification:
            lines.append(f"- Verification: `{verification}`")
        lines.append("")
        for target in sorted(item.get("targets", []), key=citation_sort_key):
            lines.append(format_target(target, canonical_row_id=item.get("canonical_row_id", "")))
        lines.append("")

    return "\n".join(lines)


def write_examples_note(*, queue_file: Path, output_file: Path) -> Path:
    payload = load_merge_queue(queue_file)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    output_file.write_text(format_examples_note(payload))
    return output_file


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--queue-file",
        type=Path,
        default=default_merge_queue_path(),
        help="Path to the merge queue JSON artifact.",
    )
    parser.add_argument(
        "--output-file",
        type=Path,
        default=DEFAULT_EXAMPLES_PATH,
        help="Path to write the generated examples note.",
    )
    args = parser.parse_args()
    path = write_examples_note(queue_file=args.queue_file, output_file=args.output_file)
    print(path)


if __name__ == "__main__":
    main()
