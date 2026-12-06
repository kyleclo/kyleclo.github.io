from __future__ import annotations

from scripts.scholar_operation import atomic_json, identity, fingerprint
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from scripts.investigate_scholar_ui import default_artifact_dir
from scripts.parse_scholar_add_articles_snapshot import normalize_space
from scripts.scholar_hygiene.ui_artifacts import load_add_articles_candidates

ADD_QUEUE_STATUSES = {
    "discovered",
    "reviewed",
    "approved",
    "skipped",
    "added",
    "failed",
    "executing",
    "needs_verification",
    "stale",
    "needs_manual_choice",
}


def default_add_queue_path() -> Path:
    return default_artifact_dir() / "add_queue.json"


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def item_slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", normalize_space(text).casefold()).strip("-")
    return slug[:48] or "candidate"


def queue_item_id(candidate: dict) -> str:
    doc_id = normalize_space(candidate.get("doc_id", ""))
    if doc_id:
        return f"add:{doc_id}"
    digest_source = "|".join(
        [
            normalize_space(candidate.get("title", "")),
            normalize_space(candidate.get("search_query", "")),
            normalize_space(candidate.get("title_url", "")),
        ]
    )
    digest = hashlib.md5(digest_source.encode("utf-8")).hexdigest()[:10]
    return f"add:{item_slug(candidate.get('title', ''))}:{digest}"


def target_start(candidate: dict) -> str:
    return normalize_space((candidate.get("result_stats") or {}).get("start", ""))


def candidate_is_eligible(candidate: dict, *, include_in_profile: bool, include_disabled: bool) -> bool:
    if not candidate.get("doc_id"):
        return False
    if candidate.get("in_profile") and not include_in_profile:
        return False
    if candidate.get("disabled") and not include_disabled:
        return False
    return True


def build_discovered_queue_items(
    candidates: list[dict],
    *,
    include_in_profile: bool = False,
    include_disabled: bool = False,
) -> list[dict]:
    items = []
    for candidate in candidates:
        if not candidate_is_eligible(
            candidate,
            include_in_profile=include_in_profile,
            include_disabled=include_disabled,
        ):
            continue
        source = {
            "artifact_file": candidate.get("artifact_file", ""),
            "captured_url": candidate.get("captured_url", ""),
            "search_query": candidate.get("search_query", ""),
            "result_rank": candidate.get("result_rank", ""),
            "result_start": target_start(candidate),
        }
        items.append(
            {
                "id": queue_item_id(candidate),
                "status": "discovered",
                "doc_id": candidate.get("doc_id", ""),
                "title": candidate.get("title", ""),
                "authors_venue": candidate.get("authors_venue", ""),
                "title_url": candidate.get("title_url", ""),
                "search_query": candidate.get("search_query", ""),
                "target_start": target_start(candidate),
                "in_profile": bool(candidate.get("in_profile")),
                "disabled": bool(candidate.get("disabled")),
                "discovery_source": source,
                "review_notes": "",
                "approved_by_operator": False,
                "execution_attempts": 0,
                "result": None,
                "discovered_at": utc_now_iso(),
            }
        )
    return sorted(items, key=lambda item: (item.get("search_query", "").lower(), item.get("title", "").lower()))


def build_discovered_queue_items_from_artifacts(
    artifact_dir: Path,
    *,
    include_in_profile: bool = False,
    include_disabled: bool = False,
) -> list[dict]:
    return build_discovered_queue_items(
        load_add_articles_candidates(artifact_dir),
        include_in_profile=include_in_profile,
        include_disabled=include_disabled,
    )


def load_add_queue(path: Path) -> dict:
    if not path.exists():
        return {"generated_at": None, "items": []}
    return json.loads(path.read_text())


def save_add_queue(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(path, payload)


def get_queue_item(payload: dict, item_id: str) -> dict:
    for item in payload.get("items", []):
        if item.get("id") == item_id:
            return item
    raise KeyError(f"Unknown add queue item id: {item_id}")


def merge_discovered_items(existing_payload: dict, discovered_items: list[dict]) -> dict:
    existing_items = [dict(item) for item in existing_payload.get("items", [])]
    items_by_id = {item["id"]: item for item in existing_items}
    for discovered in discovered_items:
        existing = items_by_id.get(discovered["id"])
        if existing is None:
            items_by_id[discovered["id"]] = discovered
            continue
        updated = dict(existing)
        for key in [
            "doc_id",
            "title",
            "authors_venue",
            "title_url",
            "search_query",
            "target_start",
            "in_profile",
            "disabled",
            "discovery_source",
            "discovered_at",
        ]:
            updated[key] = discovered.get(key)
        if updated.get("status") == "approved" and identity(existing) != identity(updated):
            updated["status"] = "stale"
            updated["approved_by_operator"] = False
            updated.pop("approval_fingerprint", None)
        items_by_id[discovered["id"]] = updated
    items = sorted(items_by_id.values(), key=lambda item: (item.get("search_query", "").lower(), item.get("title", "").lower()))
    return {"generated_at": utc_now_iso(), "items": items}


def update_queue_item_status(
    payload: dict,
    *,
    item_id: str,
    status: str,
    note: str | None = None,
    approved_by_operator: bool | None = None,
) -> dict:
    if status not in ADD_QUEUE_STATUSES:
        raise ValueError(f"Unsupported add queue status: {status}")

    updated_payload = {"generated_at": utc_now_iso(), "items": [dict(item) for item in payload.get("items", [])]}
    item = get_queue_item(updated_payload, item_id)
    item["status"] = status
    if note is not None:
        item["review_notes"] = note
    if approved_by_operator is not None:
        item["approved_by_operator"] = approved_by_operator
    if status == "approved":
        item["approved_by_operator"] = True
        item["approved_at"] = utc_now_iso()
        item["approval_fingerprint"] = fingerprint(identity(item))
    elif status in {"skipped", "reviewed", "needs_manual_choice", "stale"}:
        item["approved_by_operator"] = bool(item.get("approved_by_operator", False) and status == "reviewed")
        if status != "reviewed":
            item.pop("approved_at", None)
    return updated_payload


def select_approved_items(payload: dict, *, limit: int | None = None) -> list[dict]:
    approved_items = [
        item
        for item in payload.get("items", [])
        if item.get("status") == "approved" and item.get("approved_by_operator") and item.get("approval_fingerprint") == fingerprint(identity(item))
    ]
    approved_items.sort(key=lambda item: (item.get("approved_at", ""), item.get("title", "").lower()))
    if limit is not None:
        return approved_items[:limit]
    return approved_items


def update_queue_item_result(
    payload: dict,
    *,
    item_id: str,
    result: dict,
    status: str,
    increment_execution_attempts: bool,
) -> dict:
    if status not in ADD_QUEUE_STATUSES:
        raise ValueError(f"Unsupported add queue status: {status}")
    updated_payload = {"generated_at": utc_now_iso(), "items": [dict(item) for item in payload.get("items", [])]}
    item = get_queue_item(updated_payload, item_id)
    item["status"] = status
    item.setdefault("attempt_history", []).append(result)
    item["result"] = result
    if increment_execution_attempts:
        item["execution_attempts"] = int(item.get("execution_attempts", 0)) + 1
    return updated_payload


def item_matches_filters(
    item: dict,
    *,
    status: str | None = None,
    contains: str | None = None,
    exclude_contains: str | None = None,
) -> bool:
    if status and item.get("status") != status:
        return False
    haystack = " ".join(
        [
            item.get("title", ""),
            item.get("authors_venue", ""),
            item.get("search_query", ""),
            item.get("doc_id", ""),
        ]
    ).casefold()
    if contains and contains.casefold() not in haystack:
        return False
    if exclude_contains and exclude_contains.casefold() in haystack:
        return False
    return True


def select_queue_items(
    payload: dict,
    *,
    status: str | None = None,
    contains: str | None = None,
    exclude_contains: str | None = None,
    limit: int | None = None,
) -> list[dict]:
    items = [
        item
        for item in payload.get("items", [])
        if item_matches_filters(
            item,
            status=status,
            contains=contains,
            exclude_contains=exclude_contains,
        )
    ]
    items.sort(key=lambda item: (item.get("search_query", "").lower(), item.get("title", "").lower()))
    if limit is not None:
        return items[:limit]
    return items


def format_add_queue_item(item: dict) -> str:
    lines = [
        f"ID: {item.get('id', '')}",
        f"Status: {item.get('status', '')}",
        f"Doc ID: {item.get('doc_id', '')}",
        f"Title: {item.get('title', '')}",
        f"Query: {item.get('search_query', '')}",
        f"Target Start: {item.get('target_start', '')}",
        f"In Profile: {item.get('in_profile', False)}",
        f"Disabled: {item.get('disabled', False)}",
    ]
    if item.get("authors_venue"):
        lines.append(f"Meta: {item.get('authors_venue', '')}")
    if item.get("review_notes"):
        lines.append(f"Review Notes: {item.get('review_notes', '')}")
    if item.get("approved_at"):
        lines.append(f"Approved At: {item.get('approved_at', '')}")
    source = item.get("discovery_source", {})
    if source:
        lines.append(
            "Discovery: "
            f"artifact={source.get('artifact_file', '')}, "
            f"rank={source.get('result_rank', '')}, "
            f"url={source.get('captured_url', '')}"
        )
    if item.get("title_url"):
        lines.append(f"Title URL: {item.get('title_url', '')}")
    if item.get("result") is not None:
        lines.append(f"Result: {json.dumps(item.get('result', {}), sort_keys=True)}")
    return "\n".join(lines)


def format_add_queue(items: list[dict], *, status: str | None = None, limit: int = 20) -> str:
    if status:
        items = [item for item in items if item.get("status") == status]
    if not items:
        return "No add queue items found."
    lines = []
    for index, item in enumerate(items[:limit], start=1):
        lines.append(
            f"{index}. {item.get('title', '')} "
            f"[status={item.get('status', '')}, doc_id={item.get('doc_id', '')}, query={item.get('search_query', '')}]"
        )
        meta = item.get("authors_venue", "")
        if meta:
            lines.append(f"   Meta: {meta}")
    return "\n".join(lines)


def format_add_queue_triage(items: list[dict], *, status: str | None = None, limit: int = 20) -> str:
    if status:
        items = [item for item in items if item.get("status") == status]
    if not items:
        return "No add queue items found."
    lines = []
    for index, item in enumerate(items[:limit], start=1):
        flags = []
        if item.get("in_profile"):
            flags.append("in-profile")
        if item.get("disabled"):
            flags.append("disabled")
        flag_text = f", flags={','.join(flags)}" if flags else ""
        lines.append(
            f"{index}. {item.get('title', '')} "
            f"[status={item.get('status', '')}, doc_id={item.get('doc_id', '')}, query={item.get('search_query', '')}{flag_text}]"
        )
        meta = item.get("authors_venue", "")
        if meta:
            lines.append(f"   Meta: {meta}")
    return "\n".join(lines)
