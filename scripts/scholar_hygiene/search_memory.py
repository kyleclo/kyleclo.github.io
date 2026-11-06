from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Iterable

from .config import ADD_ARTICLES_MEMORY_FILE

MEMORY_VERSION = 1
PERMANENT_DISPOSITIONS = {"added", "already_in_profile", "rejected"}
VALID_DISPOSITIONS = PERMANENT_DISPOSITIONS | {"defer"}


def utc_now() -> str:
    return datetime.utcnow().replace(microsecond=0).isoformat() + "Z"


def normalize_query(query: str) -> str:
    return " ".join((query or "").split()).casefold()


def title_fingerprint(title: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (title or "").casefold()))


def empty_memory() -> dict:
    return {
        "version": MEMORY_VERSION,
        "query_history": {},
        "candidate_decisions": {},
    }


def load_search_memory(path: Path = ADD_ARTICLES_MEMORY_FILE) -> dict:
    if not path.exists():
        return empty_memory()
    payload = json.loads(path.read_text())
    memory = empty_memory()
    if isinstance(payload, dict):
        memory.update(payload)
    if not isinstance(memory.get("query_history"), dict):
        memory["query_history"] = {}
    if not isinstance(memory.get("candidate_decisions"), dict):
        memory["candidate_decisions"] = {}
    memory["version"] = MEMORY_VERSION
    return memory


def save_search_memory(memory: dict, path: Path = ADD_ARTICLES_MEMORY_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(memory, indent=2, sort_keys=True) + "\n")


def query_entry(memory: dict, query: str, *, query_class: str = "manual") -> dict:
    normalized = normalize_query(query)
    if not normalized:
        raise ValueError("query must not be empty")
    entries = memory.setdefault("query_history", {})
    entry = entries.get(normalized)
    if entry is None:
        entry = {
            "query": " ".join(query.split()),
            "normalized_query": normalized,
            "class": query_class,
            "status": "active",
            "pages_reviewed": 0,
            "scanned_starts": [],
            "max_start": 0,
            "last_scanned_at": "",
            "last_result_stats": {},
            "stop_reason": "",
            "yield": {
                "rows_seen": 0,
                "new_doc_ids": 0,
                "new_undecided_doc_ids": 0,
                "decided_doc_ids": 0,
                "in_profile_rows": 0,
            },
            "seen_doc_ids": [],
        }
        entries[normalized] = entry
    return entry


def safe_int(value: object, default: int = 0) -> int:
    try:
        return int(str(value or "").strip())
    except ValueError:
        return default


def candidate_decision(memory: dict, candidate: dict) -> dict | None:
    doc_id = candidate.get("doc_id", "")
    decisions = memory.get("candidate_decisions", {})
    if doc_id and doc_id in decisions:
        return decisions[doc_id]
    fingerprint = title_fingerprint(candidate.get("title", ""))
    if not fingerprint:
        return None
    for decision in decisions.values():
        if decision.get("title_fingerprint", "") == fingerprint:
            return decision
    return None


def is_permanently_decided(memory: dict, candidate: dict) -> bool:
    decision = candidate_decision(memory, candidate)
    if not decision:
        return False
    return decision.get("disposition", "") in PERMANENT_DISPOSITIONS


def filter_candidates_by_memory(
    candidates: Iterable[dict],
    memory: dict,
    *,
    include_decided: bool = False,
) -> list[dict]:
    rows = []
    for candidate in candidates:
        decision = candidate_decision(memory, candidate)
        enriched = dict(candidate)
        if decision:
            enriched["memory_disposition"] = decision.get("disposition", "")
            enriched["memory_reason"] = decision.get("reason", "")
        if not include_decided and decision and decision.get("disposition", "") in PERMANENT_DISPOSITIONS:
            continue
        rows.append(enriched)
    return rows


def record_candidate_decision(
    memory: dict,
    *,
    doc_id: str,
    title: str,
    authors_venue: str = "",
    disposition: str,
    reason: str,
    source_query: str = "",
    note: str = "",
    decided_at: str | None = None,
) -> dict:
    if disposition not in VALID_DISPOSITIONS:
        raise ValueError(f"Unsupported disposition: {disposition}")
    if not doc_id:
        raise ValueError("doc_id must not be empty")
    decision = {
        "doc_id": doc_id,
        "title": title,
        "title_fingerprint": title_fingerprint(title),
        "authors_venue": authors_venue,
        "disposition": disposition,
        "reason": reason,
        "source_query": source_query,
        "decided_at": decided_at or utc_now(),
        "note": note,
    }
    memory.setdefault("candidate_decisions", {})[doc_id] = decision
    return decision


def record_scan_page(
    memory: dict,
    *,
    query: str,
    payload: dict,
    query_class: str = "manual",
) -> dict:
    entry = query_entry(memory, query or payload.get("search_query", ""), query_class=query_class)
    stats = payload.get("result_stats", {}) or {}
    start = safe_int(stats.get("start"), 1)
    start_key = str(start or 1)
    if start_key not in entry["scanned_starts"]:
        entry["scanned_starts"].append(start_key)
        entry["pages_reviewed"] = len(entry["scanned_starts"])
    entry["max_start"] = max(safe_int(entry.get("max_start")), start)
    entry["last_scanned_at"] = utc_now()
    entry["last_result_stats"] = stats
    entry["status"] = "active"

    seen_doc_ids = set(entry.get("seen_doc_ids", []))
    page_yield = {
        "rows_seen": 0,
        "new_doc_ids": 0,
        "new_undecided_doc_ids": 0,
        "decided_doc_ids": 0,
        "in_profile_rows": 0,
    }
    for row in payload.get("rows", []):
        doc_id = row.get("doc_id", "")
        if not doc_id:
            continue
        page_yield["rows_seen"] += 1
        if row.get("in_profile"):
            page_yield["in_profile_rows"] += 1
        decision = candidate_decision(memory, row)
        if decision and decision.get("disposition", "") in PERMANENT_DISPOSITIONS:
            page_yield["decided_doc_ids"] += 1
        is_new_doc_id = doc_id not in seen_doc_ids
        if is_new_doc_id:
            seen_doc_ids.add(doc_id)
            page_yield["new_doc_ids"] += 1
            if not decision and not row.get("in_profile"):
                page_yield["new_undecided_doc_ids"] += 1

    entry["seen_doc_ids"] = sorted(seen_doc_ids)
    totals = entry.setdefault("yield", {})
    for key, value in page_yield.items():
        totals[key] = safe_int(totals.get(key)) + value

    if str(stats.get("has_next", "")).casefold() == "false":
        entry["status"] = "exhausted"
        entry["stop_reason"] = "no_next_page"
    return page_yield


def record_query_stop(
    memory: dict,
    *,
    query: str,
    status: str,
    reason: str,
) -> dict:
    if status not in {"active", "paused", "exhausted"}:
        raise ValueError(f"Unsupported query status: {status}")
    entry = query_entry(memory, query)
    entry["status"] = status
    entry["stop_reason"] = reason
    entry["last_scanned_at"] = utc_now()
    return entry


def resume_start_for_query(memory: dict, query: str, *, overlap_pages: int = 2, page_size: int = 10) -> str:
    entry = memory.get("query_history", {}).get(normalize_query(query))
    if not entry:
        return "1"
    max_start = safe_int(entry.get("max_start"), 1)
    if max_start <= 1:
        return "1"
    if overlap_pages < 1:
        return str(max_start + page_size)
    return str(max(1, max_start - (overlap_pages - 1) * page_size))


def format_memory_summary(memory: dict) -> str:
    queries = memory.get("query_history", {})
    decisions = memory.get("candidate_decisions", {})
    dispositions = {}
    for decision in decisions.values():
        key = decision.get("disposition", "unknown")
        dispositions[key] = dispositions.get(key, 0) + 1
    lines = [
        f"Queries tracked: {len(queries)}",
        f"Candidate decisions: {len(decisions)}",
    ]
    for key in sorted(dispositions):
        lines.append(f"  {key}: {dispositions[key]}")
    return "\n".join(lines)


def format_query_history(memory: dict, *, limit: int = 50) -> str:
    rows = sorted(
        memory.get("query_history", {}).values(),
        key=lambda row: (row.get("status", ""), row.get("query", "").casefold()),
    )
    if not rows:
        return "No Add Articles queries tracked."
    lines = []
    for row in rows[:limit]:
        yield_stats = row.get("yield", {})
        lines.append(
            f"{row.get('query', '')} "
            f"(status={row.get('status', '')}, pages={row.get('pages_reviewed', 0)}, "
            f"max_start={row.get('max_start', 0)}, "
            f"new_undecided={yield_stats.get('new_undecided_doc_ids', 0)}, "
            f"stop={row.get('stop_reason', '')})"
        )
    return "\n".join(lines)
