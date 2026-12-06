"""Local candidate dispositions; execution approvals remain in queues and journals."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .config import CANDIDATE_DECISIONS_FILE, get_scholar_user_id
from scripts.scholar_operation import atomic_json

PERMANENT_DISPOSITIONS = {"added", "already_in_profile", "rejected"}
VALID_DISPOSITIONS = PERMANENT_DISPOSITIONS | {"defer"}


def empty_decisions() -> dict:
    return {"version": 1, "profile_id": get_scholar_user_id(), "candidate_decisions": {}}


def load_candidate_decisions(path: Path | None = None) -> dict:
    path = path or CANDIDATE_DECISIONS_FILE
    if not path.exists():
        return empty_decisions()
    payload = json.loads(path.read_text())
    if (
        not isinstance(payload, dict)
        or payload.get("version") != 1
        or payload.get("profile_id") != get_scholar_user_id()
        or not isinstance(payload.get("candidate_decisions"), dict)
    ):
        raise ValueError("Invalid candidate decisions or profile mismatch; inspect local state.")
    for doc_id, decision in payload["candidate_decisions"].items():
        if (
            not isinstance(decision, dict)
            or decision.get("doc_id") != doc_id
            or decision.get("disposition") not in VALID_DISPOSITIONS
        ):
            raise ValueError("Invalid candidate decision; inspect local state.")
    return payload


def save_candidate_decisions(decisions: dict, path: Path | None = None) -> None:
    atomic_json(path or CANDIDATE_DECISIONS_FILE, decisions)


def require_candidate_undecided(decisions: dict, doc_id: str) -> None:
    decision = decisions["candidate_decisions"].get(doc_id, {})
    if decision.get("disposition") in PERMANENT_DISPOSITIONS:
        raise RuntimeError(
            f"Candidate {doc_id} has a recorded {decision['disposition']} decision; "
            "reconcile its evidence before another correction."
        )


def filter_candidates_by_decisions(
    candidates: Iterable[dict], decisions: dict, *, include_decided: bool = False
) -> list[dict]:
    rows = []
    for candidate in candidates:
        decision = decisions["candidate_decisions"].get(candidate.get("doc_id"), {})
        if not include_decided and decision.get("disposition") in PERMANENT_DISPOSITIONS:
            continue
        row = dict(candidate)
        if decision:
            row["decision_disposition"] = decision["disposition"]
            row["decision_reason"] = decision.get("reason", "")
        rows.append(row)
    return rows


def record_candidate_decision(
    decisions: dict,
    *,
    doc_id: str,
    title: str,
    authors_venue: str = "",
    disposition: str,
    reason: str,
    source_query: str = "",
) -> dict:
    if not doc_id or disposition not in VALID_DISPOSITIONS:
        raise ValueError("A candidate id and supported disposition are required.")
    decision = {
        "doc_id": doc_id,
        "title": title,
        "authors_venue": authors_venue,
        "disposition": disposition,
        "reason": reason,
        "source_query": source_query,
        "decided_at": datetime.now(timezone.utc).isoformat(),
    }
    decisions["candidate_decisions"][doc_id] = decision
    return decision
