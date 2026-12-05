# /// script
# requires-python = ">=3.11"
# dependencies = ["playwright"]
# ///
"""Run a resumable, read-only Scholar campaign, stopping for candidate review."""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import difflib
import fcntl
import json
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.investigate_scholar_ui import run as scan
from scripts.scholar_browser import require_profile
from scripts.scholar_hygiene.config import get_scholar_user_id
from scripts.scholar_hygiene.search_memory import load_search_memory, normalize_query
from scripts.scholar_operation import atomic_json, fingerprint

DONE = {"exhausted", "capped", "low_yield"}


def now():
    return datetime.now(timezone.utc).isoformat()


def query_outcome(history):
    reason = history.get("stop_reason")
    if history.get("status") == "exhausted" and reason == "no_next_page":
        return "exhausted"
    if history.get("status") == "paused":
        if reason == "page_cap":
            return "capped"
        if reason and reason.startswith("low_yield_"):
            return "low_yield"
    raise RuntimeError("Query ended without a verified stop reason; inspect its capture log.")


def candidates_for_review(paper, rows, memory):
    def normalized(title):
        return " ".join(re.findall(r"[a-z0-9]+", title.casefold()))
    title = normalized(paper["title"])
    found = []
    for row in rows:
        if not row.get("doc_id") or row.get("in_profile") or row.get("disabled"):
            continue
        decision = memory.get("candidate_decisions", {}).get(row["doc_id"], {})
        if decision.get("disposition") in {"added", "already_in_profile", "rejected"}:
            continue
        candidate = normalized(row.get("title", ""))
        similarity = difflib.SequenceMatcher(None, title, candidate).ratio()
        if similarity >= 0.85 or (len(title) >= 25 and title in candidate):
            found.append({
                "doc_id": row["doc_id"], "title": row["title"],
                "authors_venue": row.get("authors_venue", ""),
                "paper_id": paper["id"], "title_similarity": round(similarity, 4),
                "status": "needs_review", "artifact_file": row["artifact_file"],
            })
    return found


async def run_campaign(coverage_file, *, cdp_url, max_papers=5,
                       stop_after_candidates=2, prioritize=(), scanner=scan,
                       sleep=asyncio.sleep):
    if max_papers < 1 or stop_after_candidates < 1:
        raise ValueError("Paper and candidate limits must be positive")
    coverage_file = Path(coverage_file)
    ledger = json.loads(coverage_file.read_text())
    if ledger["profile_id"] != get_scholar_user_id():
        raise ValueError("Campaign belongs to another Scholar profile")
    limits = ledger["limits"]
    if limits != {"pages_per_query": 20, "low_yield_pages": 8,
                  "between_pages_seconds": 8, "between_queries_seconds": 12}:
        raise ValueError("Campaign limits differ from the reviewed 20/8/8/12 configuration")
    query_records = ledger.setdefault("query_results", {})
    candidates = {c["doc_id"]: c for c in ledger.get("review_candidates", [])}
    memory = load_search_memory()
    for candidate in candidates.values():
        decision = memory.get("candidate_decisions", {}).get(candidate["doc_id"], {})
        if decision.get("disposition") in {"added", "already_in_profile", "rejected"}:
            candidate["status"] = decision["disposition"]
    def review_count():
        return sum(c.get("status") == "needs_review" for c in candidates.values())
    lockpath = Path(tempfile.gettempdir()) / ("scholar-" + fingerprint(get_scholar_user_id()) + ".lock")
    with lockpath.open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another Scholar operation is active")
        def save():
            ledger["updated_at"] = now()
            ledger["review_candidates"] = list(candidates.values())
            atomic_json(coverage_file, ledger)
        def order(paper):
            match = any(term.casefold() in paper["title"].casefold() for term in prioritize)
            return (not match, not bool(paper.get("bibliography_ids")), paper["title"].casefold())
        papers = sorted(ledger["papers"], key=order)
        processed = 0
        for paper in papers:
            keys = [normalize_query(q) for q in paper["queries"]]
            if all(query_records.get(k, {}).get("status") in DONE for k in keys):
                paper["status"] = "searched"
                continue
            if processed >= max_papers:
                ledger["stop_reason"] = "paper_budget"
                save()
                return ledger
            if review_count() >= stop_after_candidates:
                ledger["stop_reason"] = "candidate_review"
                save()
                return ledger
            processed += 1
            for query, key in zip(paper["queries"], keys):
                record = query_records.setdefault(key, {"query": query, "attempts": []})
                if record.get("status") in DONE:
                    continue
                if record.get("status") == "running":
                    record["attempts"][-1]["status"] = "interrupted"
                # Every new query, including resumed work, observes the query delay.
                await sleep(limits["between_queries_seconds"])
                attempt_dir = coverage_file.parent / "captures" / fingerprint(key) / str(len(record["attempts"]) + 1)
                attempt_dir.mkdir(parents=True, exist_ok=False)
                attempt = {"started_at": now(), "status": "running", "artifact_dir": str(attempt_dir)}
                record["attempts"].append(attempt)
                record["status"] = "running"
                save()
                memory_path = attempt_dir / "search_memory.json"
                # Fresh per-attempt query history avoids treating overlap as low yield.
                atomic_json(memory_path, {"version": 1, "query_history": {},
                                         "candidate_decisions": memory.get("candidate_decisions", {})})
                print(json.dumps({"event": "query_started", "paper": paper["title"], "query": query}), flush=True)
                try:
                    with (attempt_dir / "scan.log").open("w", buffering=1) as log, contextlib.redirect_stdout(log):
                        await scanner(query=None, add_articles_queries=[query], capture_profile=False,
                            detail_url=None, capture_detail=False, capture_current_page=True,
                            wait_for_add_articles=True, trace_navigation=False, wait_for_enter=False,
                            wait_seconds=20, artifact_dir=attempt_dir, cdp_url=cdp_url,
                            use_existing_page=True, parse_add_articles=True,
                            capture_add_articles_pages=limits["pages_per_query"],
                            between_pages_seconds=limits["between_pages_seconds"],
                            between_queries_seconds=limits["between_queries_seconds"],
                            update_search_memory=True, search_memory_path=memory_path,
                            resume_search_memory=False, overlap_pages=2,
                            low_yield_stop_pages=limits["low_yield_pages"])
                    history = load_search_memory(memory_path)["query_history"][key]
                    status = query_outcome(history)
                    paths = sorted(attempt_dir.glob("*_add_articles.json"))
                    if not paths:
                        raise RuntimeError("Query produced no parsed captures")
                    rows = {}
                    for path in paths:
                        payload = json.loads(path.read_text())
                        require_profile(payload["captured_url"])
                        if normalize_query(payload.get("search_query", "")) != key:
                            raise RuntimeError("Captured query differs from requested query")
                        for row in payload["rows"]:
                            rows[row["doc_id"]] = {**row, "artifact_file": str(path)}
                    for candidate in candidates_for_review(paper, rows.values(), memory):
                        candidates.setdefault(candidate["doc_id"], candidate)
                    attempt.update(status=status, finished_at=now())
                    record.update(status=status, stop_reason=history["stop_reason"],
                        page_starts=history["scanned_starts"], pages=len(paths),
                        result_count=len(rows), unlinked_count=sum(not r.get("in_profile") for r in rows.values()))
                    if all(query_records.get(k, {}).get("status") in DONE for k in keys):
                        paper["status"] = "searched"
                    save()
                    print(json.dumps({"event": "query_finished", "query": query,
                        "status": status, "pages": len(paths), "review_candidates": len(candidates)}), flush=True)
                except BaseException as exc:
                    attempt.update(status="interrupted", finished_at=now(), error=str(exc))
                    record["status"] = "interrupted"
                    ledger["stop_reason"] = "interrupted"
                    save()
                    raise
                if review_count() >= stop_after_candidates:
                    ledger["stop_reason"] = "candidate_review"
                    save()
                    return ledger
        ledger["stop_reason"] = "all_queries_searched"
        save()
        return ledger


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("coverage_file", type=Path)
    p.add_argument("--cdp-url", default="http://127.0.0.1:9223")
    p.add_argument("--max-papers", type=int, default=5)
    p.add_argument("--stop-after-candidates", type=int, default=2)
    p.add_argument("--prioritize", action="append", default=[])
    a = p.parse_args()
    ledger = asyncio.run(run_campaign(a.coverage_file, cdp_url=a.cdp_url,
        max_papers=a.max_papers, stop_after_candidates=a.stop_after_candidates, prioritize=a.prioritize))
    print(json.dumps({"stop_reason": ledger["stop_reason"],
        "searched_papers": sum(p["status"] == "searched" for p in ledger["papers"]),
        "total_papers": len(ledger["papers"]), "review_candidates": len(ledger["review_candidates"])}))


if __name__ == "__main__":
    main()
