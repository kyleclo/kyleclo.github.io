# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "playwright",
# ]
# ///
"""Run a bounded Add Articles scan from a small curated query file."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.scholar_hygiene.config import ADD_ARTICLES_MEMORY_FILE
from scripts.investigate_scholar_ui import default_artifact_dir, run


def load_queries(path: Path) -> list[str]:
    queries = []
    for raw_line in path.read_text().splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        queries.append(line)
    return queries


def resolve_capture_pages(*, max_pages: int | None, capture_add_articles_pages: int) -> int:
    return max_pages if max_pages is not None else capture_add_articles_pages


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query_file", type=Path, help="Text file with one curated Add Articles query per line")
    parser.add_argument("--cdp-url", default="http://127.0.0.1:9222")
    parser.add_argument("--artifact-dir", type=Path, default=default_artifact_dir())
    parser.add_argument("--capture-add-articles-pages", type=int, default=3)
    parser.add_argument(
        "--max-queries",
        type=int,
        default=3,
        help="Safety cap for query-file length. Raise explicitly for broader read-only scans.",
    )
    parser.add_argument(
        "--max-add-articles-pages",
        type=int,
        default=3,
        help="Safety cap for --capture-add-articles-pages. Raise explicitly for broader read-only scans.",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        help="Deep-scan alias for --capture-add-articles-pages; allows larger page budgets.",
    )
    parser.add_argument("--between-pages-seconds", type=int, default=8)
    parser.add_argument("--between-queries-seconds", type=int, default=12)
    parser.add_argument("--wait-seconds", type=int, default=45)
    parser.add_argument("--trace-navigation", action="store_true")
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Resume each query from prior search memory depth with overlap.",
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
        default=8,
        help="Stop a query after this many consecutive pages with no new undecided doc_ids.",
    )
    parser.add_argument(
        "--memory-path",
        type=Path,
        default=ADD_ARTICLES_MEMORY_FILE,
        help="Path to the committed Add Articles search memory JSON.",
    )
    parser.add_argument(
        "--no-update-memory",
        action="store_true",
        help="Do not update Add Articles search memory from captured pages.",
    )
    args = parser.parse_args()

    queries = load_queries(args.query_file)
    if not queries:
        parser.error("query file did not contain any usable queries")
    if args.max_queries < 1:
        parser.error("--max-queries must be at least 1")
    if len(queries) > args.max_queries:
        parser.error(
            f"query file contains {len(queries)} queries, exceeding --max-queries {args.max_queries}"
        )
    if args.capture_add_articles_pages < 1:
        parser.error("--capture-add-articles-pages must be at least 1")
    if args.max_add_articles_pages < 1:
        parser.error("--max-add-articles-pages must be at least 1")
    if args.capture_add_articles_pages > args.max_add_articles_pages:
        parser.error(
            "--capture-add-articles-pages exceeds "
            f"--max-add-articles-pages {args.max_add_articles_pages}"
        )
    capture_pages = resolve_capture_pages(
        max_pages=args.max_pages,
        capture_add_articles_pages=args.capture_add_articles_pages,
    )
    if capture_pages < 1:
        parser.error("--max-pages/--capture-add-articles-pages must be at least 1")
    if args.overlap_pages < 0:
        parser.error("--overlap-pages must be non-negative")
    if args.low_yield_stop_pages < 0:
        parser.error("--low-yield-stop-pages must be non-negative")

    asyncio.run(
        run(
            query=None,
            add_articles_queries=queries,
            capture_profile=False,
            detail_url=None,
            capture_detail=False,
            capture_current_page=True,
            wait_for_add_articles=True,
            trace_navigation=args.trace_navigation,
            wait_for_enter=False,
            wait_seconds=args.wait_seconds,
            artifact_dir=args.artifact_dir,
            cdp_url=args.cdp_url,
            use_existing_page=True,
            parse_add_articles=True,
            capture_add_articles_pages=capture_pages,
            between_pages_seconds=args.between_pages_seconds,
            between_queries_seconds=args.between_queries_seconds,
            update_search_memory=not args.no_update_memory,
            search_memory_path=args.memory_path,
            resume_search_memory=args.resume,
            overlap_pages=args.overlap_pages,
            low_yield_stop_pages=args.low_yield_stop_pages,
        )
    )


if __name__ == "__main__":
    main()
