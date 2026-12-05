"""Prepare a resumable paper-by-paper search ledger; never mutates Scholar."""

from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.scholar_hygiene.expected import load_expected_papers
from scripts.scholar_operation import atomic_json, fingerprint
from scripts.scholar_hygiene.config import get_scholar_user_id


def prepare(snapshot, bibliography):
    if (
        not snapshot.get("complete")
        or snapshot.get("profile_id") != get_scholar_user_id()
    ):
        raise ValueError("A complete snapshot of the configured profile is required.")
    papers = {}
    for row in snapshot["rows"] + bibliography:
        title = " ".join(row.get("title", "").split())
        if not title:
            continue
        key = title.casefold()
        item = papers.setdefault(
            key,
            {
                "title": title,
                "profile_row_ids": [],
                "bibliography_ids": [],
                "queries": ['"' + title.replace('"', "") + '"', title],
                "status": "pending",
            },
        )
        if row.get("row_id"):
            item["profile_row_ids"].append(row["row_id"])
        elif row.get("id"):
            item["bibliography_ids"].append(row["id"])
    return {
        "profile_id": snapshot["profile_id"],
        "baseline_captured_at": snapshot["captured_at"],
        "limits": {
            "pages_per_query": 20,
            "low_yield_pages": 8,
            "between_pages_seconds": 8,
            "between_queries_seconds": 12,
        },
        "papers": [{"id": fingerprint(k), **v} for k, v in sorted(papers.items())],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--profile-snapshot", type=Path, required=True)
    p.add_argument("--output-dir", type=Path, required=True)
    a = p.parse_args()
    ledger = prepare(json.loads(a.profile_snapshot.read_text()), load_expected_papers())
    a.output_dir.mkdir(parents=True, exist_ok=True)
    if (a.output_dir / "coverage.json").exists():
        raise RuntimeError(
            "Use a new campaign directory; existing progress will not be overwritten."
        )
    atomic_json(a.output_dir / "coverage.json", ledger)
    (a.output_dir / "queries.txt").write_text(
        "\n".join(dict.fromkeys(q for i in ledger["papers"] for q in i["queries"]))
        + "\n"
    )
    print(
        json.dumps(
            {
                "papers": len(ledger["papers"]),
                "coverage_file": str(a.output_dir / "coverage.json"),
            }
        )
    )


if __name__ == "__main__":
    main()
