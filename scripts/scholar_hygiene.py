# /// script
# requires-python = ">=3.11"
# dependencies = [
#     "scholarly",
#     "tqdm",
# ]
# ///
"""CLI entrypoint for the Google Scholar hygiene workflow."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.scholar_hygiene.workflow import collect_issues, review_issues, run_refresh, verify_issues
from scripts.scholar_hygiene.config import ADD_ARTICLES_MEMORY_FILE
from scripts.scholar_hygiene.search_memory import (
    format_memory_summary,
    format_query_history,
    load_search_memory,
    record_candidate_decision,
    save_search_memory,
)
from scripts.scholar_hygiene.ui_artifacts import (
    format_add_articles_candidates,
    load_add_articles_candidates,
)


def resolve_candidate(doc_id: str, candidates: list[dict]) -> dict:
    matches = [candidate for candidate in candidates if candidate.get("doc_id") == doc_id]
    if not matches:
        return {}
    return matches[0]


def add_decision_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--doc-id", required=True, help="Scholar Add Articles doc_id to record.")
    parser.add_argument("--title", help="Candidate title. Defaults to newest local evidence for doc_id.")
    parser.add_argument("--authors-venue", help="Candidate metadata line. Defaults to newest local evidence.")
    parser.add_argument("--query", help="Source query. Defaults to newest local evidence.")
    parser.add_argument("--reason", required=True, help="Short reason for this decision.")
    parser.add_argument("--note", default="", help="Optional longer note.")
    parser.add_argument("--memory-path", type=Path, default=ADD_ARTICLES_MEMORY_FILE)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    refresh = subparsers.add_parser("refresh", help="Refresh Scholar profile and cached evidence")
    refresh.add_argument("--skip-profile", action="store_true", help="Do not refresh your own Scholar profile")
    refresh.add_argument("--coauthors", action="store_true", help="Refresh cached coauthor profiles")

    detect = subparsers.add_parser("detect", help="Detect Scholar hygiene issues and write JSON/CSV artifacts")
    detect.add_argument("--profile-snapshot", type=Path, help="Complete current browser profile JSON; historical metadata remains labeled for review.")

    review = subparsers.add_parser("review", help="Print a ranked review queue")
    review.add_argument("--type", choices=[
        "missing_profile_article",
        "under_clustered_profile_article",
        "metadata_anomaly",
    ])
    review.add_argument("--limit", type=int, default=20)

    evidence = subparsers.add_parser("evidence", help="Inspect structured Scholar UI evidence")
    evidence_subparsers = evidence.add_subparsers(dest="evidence_command", required=True)
    add_articles = evidence_subparsers.add_parser(
        "add-articles",
        help="List newest known Add Articles candidate evidence",
    )
    add_articles.add_argument(
        "--status",
        choices=["all", "in-profile", "not-in-profile"],
        default="all",
    )
    add_articles.add_argument("--limit", type=int, default=20)
    add_articles.add_argument(
        "--include-decided",
        action="store_true",
        help="Include candidates already marked added, rejected, or already in profile.",
    )

    memory = subparsers.add_parser("memory", help="Inspect or update Add Articles search memory")
    memory.add_argument("--memory-path", type=Path, default=ADD_ARTICLES_MEMORY_FILE)
    memory_subparsers = memory.add_subparsers(dest="memory_command", required=True)
    memory_subparsers.add_parser("summary", help="Summarize tracked query and candidate memory")
    queries = memory_subparsers.add_parser("queries", help="List tracked Add Articles queries")
    queries.add_argument("--limit", type=int, default=50)
    candidates = memory_subparsers.add_parser("candidates", help="List Add Articles candidates after memory filtering")
    candidates.add_argument("--limit", type=int, default=20)
    candidates.add_argument("--include-decided", action="store_true")
    candidates.add_argument(
        "--status",
        choices=["all", "in-profile", "not-in-profile"],
        default="not-in-profile",
    )
    for command, help_text in [
        ("reject", "Record a candidate that should not be added"),
        ("defer", "Record a candidate that needs later review"),
        ("mark-added", "Record a candidate that has been added"),
        ("mark-in-profile", "Record a candidate already in profile"),
    ]:
        add_decision_arguments(memory_subparsers.add_parser(command, help=help_text))

    subparsers.add_parser("verify", help="Re-run detection and compare with the previous issue snapshot")
    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.command == "refresh":
        summary = run_refresh(
            refresh_profile_data=not args.skip_profile,
            refresh_coauthors_data=args.coauthors,
        )
        print(json.dumps(summary, indent=2, sort_keys=True))
        return

    if args.command == "detect":
        issues = collect_issues(profile_snapshot=args.profile_snapshot)
        print(json.dumps({"issue_count": len(issues)}, indent=2, sort_keys=True))
        return

    if args.command == "review":
        print(review_issues(issue_type=args.type, limit=args.limit))
        return

    if args.command == "evidence":
        if args.evidence_command == "add-articles":
            status = None
            if args.status == "in-profile":
                status = True
            elif args.status == "not-in-profile":
                status = False
            memory = load_search_memory()
            print(
                format_add_articles_candidates(
                    load_add_articles_candidates(
                        memory=memory,
                        include_decided=args.include_decided,
                    ),
                    in_profile=status,
                    limit=args.limit,
                )
            )
            return

    if args.command == "memory":
        memory = load_search_memory(args.memory_path)
        if args.memory_command == "summary":
            print(format_memory_summary(memory))
            return
        if args.memory_command == "queries":
            print(format_query_history(memory, limit=args.limit))
            return
        if args.memory_command == "candidates":
            status = None
            if args.status == "in-profile":
                status = True
            elif args.status == "not-in-profile":
                status = False
            print(
                format_add_articles_candidates(
                    load_add_articles_candidates(
                        memory=memory,
                        include_decided=args.include_decided,
                    ),
                    in_profile=status,
                    limit=args.limit,
                )
            )
            return

        disposition_by_command = {
            "reject": "rejected",
            "defer": "defer",
            "mark-added": "added",
            "mark-in-profile": "already_in_profile",
        }
        disposition = disposition_by_command.get(args.memory_command)
        if disposition:
            candidate = resolve_candidate(
                args.doc_id,
                load_add_articles_candidates(memory=memory, include_decided=True),
            )
            title = args.title or candidate.get("title", "")
            if not title:
                parser.error("--title is required when no local evidence exists for --doc-id")
            decision = record_candidate_decision(
                memory,
                doc_id=args.doc_id,
                title=title,
                authors_venue=args.authors_venue or candidate.get("authors_venue", ""),
                disposition=disposition,
                reason=args.reason,
                source_query=args.query or candidate.get("search_query", ""),
                note=args.note,
            )
            save_search_memory(memory, args.memory_path)
            print(json.dumps(decision, indent=2, sort_keys=True))
            return

    if args.command == "verify":
        print(json.dumps(verify_issues(), indent=2, sort_keys=True))
        return


if __name__ == "__main__":
    main()
