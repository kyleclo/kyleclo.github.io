"""Shared durable operation gates for direct and queue-driven Scholar actions."""

from __future__ import annotations
import fcntl
import functools
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from scripts.scholar_hygiene.config import (
    LOCAL_SCHOLAR_UI_ARTIFACT_DIR,
    get_scholar_user_id,
)


def atomic_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(payload, stream, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def identity(item):
    return {
        "profile_id": get_scholar_user_id(),
        "targets": sorted(
            (t.get("row_id", ""), " ".join(t.get("title", "").split()).casefold())
            for t in item.get("targets", [])
        ),
        "canonical_row_id": item.get("canonical_row_id", ""),
        "doc_id": item.get("doc_id", ""),
        "title": " ".join(item.get("title", "").split()).casefold(),
        "authors_venue": item.get("authors_venue", ""),
    }


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def same_operation_targets(first, second):
    if any(first.get(key) != second.get(key) for key in ("profile_id", "kind")):
        return False
    if first.get("kind") == "add":
        return first.get("doc_id") == second.get("doc_id")
    return {t.split("::", 1)[0] for t in first.get("targets", [])} == {
        t.split("::", 1)[0] for t in second.get("targets", [])
    }


def guarded_operation(kind):
    def decorate(fn):
        @functools.wraps(fn)
        async def wrapped(**kwargs):
            if kwargs.get("list_visible_rows") or kwargs.get("list_visible_actions"):
                return await fn(**kwargs)
            fields = (
                ("targets", "canonical_row_id")
                if kind == "merge"
                else ("doc_id", "title")
            )
            specification = {key: kwargs.get(key) for key in fields}
            specification.update(kind=kind, profile_id=get_scholar_user_id())
            key = fingerprint(specification)
            path = LOCAL_SCHOLAR_UI_ARTIFACT_DIR / "operations" / (key + ".json")
            lockpath = Path(tempfile.gettempdir()) / (
                "scholar-" + fingerprint(get_scholar_user_id()) + ".lock"
            )
            with lockpath.open("a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise RuntimeError("Another Scholar operation is active.")
                previous = json.loads(path.read_text()) if path.exists() else {}
                if previous.get("state") in {
                    "executing",
                    "needs_verification",
                    "verified",
                }:
                    raise RuntimeError(
                        "Prior operation requires read-only reconciliation; refusing to repeat it."
                    )
                # Older journals include titles and target order in their filename.
                # Keep them intact, but prevent changed presentation from bypassing them.
                for recorded_path in path.parent.glob("*.json"):
                    if recorded_path == path:
                        continue
                    recorded = json.loads(recorded_path.read_text())
                    if recorded.get("state") in {"executing", "needs_verification", "verified"} and same_operation_targets(
                        recorded.get("specification", {}), specification
                    ):
                        raise RuntimeError(
                            "Prior operation requires read-only reconciliation; refusing to repeat it."
                        )
                execute = kwargs.get("execute", False)
                if execute and (
                    previous.get("state") != "previewed"
                    or previous.get("cdp_url") != kwargs.get("cdp_url")
                ):
                    raise RuntimeError(
                        "Run a matching preview in this browser session before execution."
                    )
                if execute:
                    preview = await fn(**{**kwargs, "execute": False, "confirm": None})

                    def reviewed_summary(result):
                        summary = (result or {}).get("summary", {})
                        return {
                            k: summary.get(k)
                            for k in ("doc_id", "title", "authors_venue")
                        } | {
                            "rows": sorted(
                                (r["row_id"], r["title"])
                                for r in summary.get("reviewed_rows", [])
                            ),
                            "canonical": (
                                summary.get("selected_canonical_choice") or {}
                            ).get("row_id"),
                        }

                    if reviewed_summary(preview) != reviewed_summary(
                        previous.get("preview")
                    ):
                        raise RuntimeError(
                            "Preview evidence changed; obtain a new review before executing."
                        )
                record = {
                    "specification": specification,
                    "cdp_url": kwargs.get("cdp_url"),
                    "state": "executing" if execute else "previewing",
                    "preview": previous.get("preview"),
                    "attempts": previous.get("attempts", []),
                }
                attempt = {
                    "at": datetime.now(timezone.utc).isoformat(),
                    "execute": execute,
                }
                record["attempts"].append(attempt)
                # Persist before any live click, including for abrupt process termination.
                atomic_json(path, record)
                try:
                    result = await fn(**kwargs)
                    verified = (result or {}).get("outcome", {}).get(
                        "verification", {}
                    ).get("status") == "verified"
                    record["state"] = (
                        ("verified" if verified else "needs_verification")
                        if execute
                        else "previewed"
                    )
                    if not execute:
                        record["preview"] = result
                    attempt.update(
                        completed_at=datetime.now(timezone.utc).isoformat(),
                        result=result,
                    )
                    atomic_json(path, record)
                    return result
                except BaseException as exc:
                    record["state"] = "needs_verification" if execute else "failed"
                    attempt.update(
                        completed_at=datetime.now(timezone.utc).isoformat(),
                        error=str(exc),
                    )
                    atomic_json(path, record)
                    raise

        return wrapped

    return decorate
