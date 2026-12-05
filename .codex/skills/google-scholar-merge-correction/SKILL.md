---
name: google-scholar-merge-correction
description: Run bounded Google Scholar merge corrections in this repo. Use when Codex needs to review, approve, dry-run, or execute one Google Scholar profile merge family with exact row ids, exact title checks, queue state, explicit confirmation, and pre/post evidence capture.
---

# Google Scholar Merge Correction

## Scope

Use this skill for reviewed Google Scholar profile-row merges. It is intentionally stricter than Add Articles correction because prior live batch execution caused page-state drift.

Primary scripts:

- `scripts/discover_scholar_merge_queue.py`
- `scripts/review_scholar_merge_queue.py`
- `scripts/run_next_scholar_merge_queue_item.py`
- `scripts/run_batch_scholar_merge_queue.py`
- `scripts/mutate_scholar_merge_family.py`

## Safety

- Live execution is one reviewed family at a time.
- Batch review and batch dry-run are allowed. Live batch execution is disabled and must stay disabled.
- Use exact Scholar row ids, exact title checks, and an explicit canonical row id before any mutation.
- Dry-run before live execution.
- Use an isolated Chrome session for merge corrections, conventionally port `9224` and profile `/tmp/chrome-scholar-003`.
- Do not share the Chrome session with Add Articles correction or another Scholar worktree.
- Treat `Scim` as a known semantic false positive family. Do not merge it without fresh explicit review.
- Treat `Dolma` / `CORD-19` batch state drift as the reason live batching remains forbidden.
- Scholar may disable the primary Merge action when too many rows are selected. If a reviewed family hits this
  limit, do not execute the disabled selection. Confirm a smaller exact sub-family dry-run first, conventionally
  canonical row plus up to four duplicate rows, then merge remaining reviewed duplicates into the same canonical
  row with additional exact dry-run and confirmation steps. Record the queue result as a split execution.

## Queue Workflow

Ask the user to launch an isolated logged-in Chrome session:

```bash
open -na "Google Chrome" --args \
  --remote-debugging-port=9224 \
  --user-data-dir=/tmp/chrome-scholar-003
```

Start with the existing queue:

```bash
python3 scripts/review_scholar_merge_queue.py \
  --queue-file plans/artifacts/scholar_ui/merge_queue.json \
  list --triage --limit 20
```

Inspect one item before changing its status:

```bash
python3 scripts/review_scholar_merge_queue.py \
  --queue-file plans/artifacts/scholar_ui/merge_queue.json \
  show --id "QUEUE_ITEM_ID"
```

Approve only one reviewed family at a time:

```bash
python3 scripts/review_scholar_merge_queue.py \
  --queue-file plans/artifacts/scholar_ui/merge_queue.json \
  approve \
  --id "QUEUE_ITEM_ID" \
  --canonical-row-id "CANONICAL_ROW_ID" \
  --note "Reviewed exact duplicate family"
```

Dry-run the next approved item:

```bash
env UV_CACHE_DIR=/tmp/uv-cache uv run scripts/run_next_scholar_merge_queue_item.py \
  --cdp-url http://127.0.0.1:9224 \
  --queue-file plans/artifacts/scholar_ui/merge_queue.json
```

Execute exactly one approved item only after the dry-run succeeds:

```bash
env UV_CACHE_DIR=/tmp/uv-cache uv run scripts/run_next_scholar_merge_queue_item.py \
  --cdp-url http://127.0.0.1:9224 \
  --queue-file plans/artifacts/scholar_ui/merge_queue.json \
  --execute
```

Use batch mode for dry-run preview only:

```bash
env UV_CACHE_DIR=/tmp/uv-cache uv run scripts/run_batch_scholar_merge_queue.py \
  --cdp-url http://127.0.0.1:9224 \
  --queue-file plans/artifacts/scholar_ui/merge_queue.json
```

After approvals or executions, refresh the running reviewed-merge examples note:

```bash
python3 scripts/update_scholar_merge_examples.py \
  --queue-file plans/artifacts/scholar_ui/merge_queue.json
```

## Discovery

Rediscover only when the existing queue is stale or insufficient. Discovery is read-only and may use bounded `Show more` expansion:

```bash
env UV_CACHE_DIR=/tmp/uv-cache uv run scripts/discover_scholar_merge_queue.py \
  --cdp-url http://127.0.0.1:9224 \
  --queue-file plans/artifacts/scholar_ui/merge_queue.json \
  --expand-show-more 1
```

## Direct Bounded Merge

For a hand-reviewed family outside the queue, dry-run the exact row ids and titles:

```bash
env UV_CACHE_DIR=/tmp/uv-cache uv run scripts/mutate_scholar_merge_family.py \
  --cdp-url http://127.0.0.1:9224 \
  --target "ROW_ID_1::Exact title 1" \
  --target "ROW_ID_2::Exact title 2" \
  --canonical-row-id "ROW_ID_1"
```

Execute only with the exact confirmation phrase printed by dry-run:

```bash
env UV_CACHE_DIR=/tmp/uv-cache uv run scripts/mutate_scholar_merge_family.py \
  --cdp-url http://127.0.0.1:9224 \
  --target "ROW_ID_1::Exact title 1" \
  --target "ROW_ID_2::Exact title 2" \
  --canonical-row-id "ROW_ID_1" \
  --execute \
  --confirm "MERGE ROW_ID_1 ROW_ID_2"
```

## Stop Conditions

Stop without executing when any reviewed row is missing, duplicated, disabled, or title-mismatched; when the selected canonical row is absent from the Scholar merge-options modal; when the primary or modal Merge action is absent or disabled; when Scholar shows an unexpected merge surface; when post-merge verification is ambiguous; or when visible page state has drifted after a previous live mutation.

## Execution and evidence contract

- Direct helpers require a matching successful preview in the same CDP session.
- Approval is invalidated when reviewed identities or metadata change.
- Operation journals live in `_local/scholar_ui/operations/`. Never delete a journal to retry an uncertain action.
- `executing` or `needs_verification` requires read-only reconciliation; do not repeat the mutation.
- An operation is successful only when fresh evidence verifies the intended profile change and unchanged unrelated entries.
- Search captures must wait for loaded results; a loading dialog is not empty evidence.
- Read-only campaign coverage must record capped and blocked queries explicitly.
