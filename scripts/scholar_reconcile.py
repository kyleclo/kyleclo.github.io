"""Reconcile an operation from fresh read-only captures, without repeating its action."""

from __future__ import annotations
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.scholar_browser import verify_delta, require_profile
from scripts.scholar_operation import atomic_json


def evidence_time(value):
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if timestamp.tzinfo is None:
        raise ValueError("Evidence timestamps must include a timezone")
    return timestamp


def reconcile(record, before, after, add_evidence=None):
    spec = record["specification"]
    if (
        before["profile_id"] != spec["profile_id"]
        or after["profile_id"] != spec["profile_id"]
    ):
        raise ValueError("Evidence profile mismatch")
    attempts = [a for a in record.get("attempts", []) if a.get("execute")]
    if not attempts:
        raise ValueError("No execution attempt to reconcile")
    if record.get("state") not in {"executing", "needs_verification"}:
        raise ValueError("Only interrupted or uncertain executions can be reconciled")
    if evidence_time(before["captured_at"]) >= evidence_time(after["captured_at"]):
        raise ValueError("Baseline must predate post-action evidence")
    if evidence_time(after["captured_at"]) <= evidence_time(attempts[-1]["at"]):
        raise ValueError("Fresh evidence after the attempt is required")
    if spec["kind"] == "merge":
        targets = dict(t.split("::", 1) for t in spec["targets"])
        ids = set(targets)
        baseline = {r["row_id"]: r for r in before["rows"]}
        if len(ids) < 2 or spec["canonical_row_id"] not in ids:
            raise ValueError("Invalid reviewed merge family")
        if not ids.issubset(baseline) or any(
            baseline[key]["title"] != title for key, title in targets.items()
        ):
            raise ValueError("Baseline lacks exact reviewed merge targets")
        verified = verify_delta(before, after, removed=ids - {spec["canonical_row_id"]})
    else:
        verified = False
        if add_evidence:
            require_profile(add_evidence["captured_url"])
            if evidence_time(add_evidence.get("captured_at", "")) <= evidence_time(
                attempts[-1]["at"]
            ):
                raise ValueError("Fresh Add Articles evidence required")
            matches = [
                r for r in add_evidence["rows"] if r.get("doc_id") == spec["doc_id"]
            ]
            verified = (
                len(matches) == 1
                and matches[0].get("in_profile")
                and matches[0].get("title") == spec["title"]
                and verify_delta(before, after, added_limit=1)
            )
    record["state"] = "verified" if verified else "needs_verification"
    record.setdefault("reconciliations", []).append(
        {
            "at": datetime.now(timezone.utc).isoformat(),
            "state": record["state"],
            "after_captured_at": after["captured_at"],
        }
    )
    return record


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ("operation", "before", "after"):
        p.add_argument("--" + flag, type=Path, required=True)
    p.add_argument("--add-evidence", type=Path)
    a = p.parse_args()
    read = lambda path: json.loads(path.read_text())
    record = reconcile(
        read(a.operation),
        read(a.before),
        read(a.after),
        read(a.add_evidence) if a.add_evidence else None,
    )
    atomic_json(a.operation, record)
    print(record["state"])


if __name__ == "__main__":
    main()
