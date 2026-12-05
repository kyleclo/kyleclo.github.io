---
name: google-scholar-add-correction
description: Run bounded Google Scholar Add Articles corrections in this repo. Use when Codex needs to scan Add Articles candidates, build/review an add queue, or dry-run/execute one or more approved adds through the logged-in Scholar UI with exact title checks, explicit confirmation, and pre/post evidence capture.
---

# Google Scholar Add Correction

## Scope

Use this skill for Add Articles corrections after evidence has been collected from the logged-in Scholar UI. Prefer the queue workflow when reviewing many candidates; use the single-candidate workflow only for surgical fixes.

Primary scripts:

- `scripts/mutate_scholar_add_articles.py`
- `scripts/discover_scholar_add_queue.py`
- `scripts/review_scholar_add_queue.py`
- `scripts/run_next_scholar_add_queue_item.py`
- `scripts/run_batch_scholar_add_queue.py`

Supporting commands:

- `scripts/scholar_hygiene.py evidence add-articles`
- `scripts/run_scholar_add_articles_scan.py`

## Safety

- Mutate only after specific `doc_id` candidates have been reviewed from Add Articles evidence.
- Dry-run first. For batches, dry-run all approved queue items before live execution.
- Live batch add is serial. It only runs queue items marked `approved` and requires `--confirm "ADD BATCH <manifest fingerprint>"`.
- Stop a batch on the first failed exact-match check; do not continue through ambiguous state.
- Use exact title checks whenever a title is available.
- Use an isolated Chrome session for add corrections, conventionally port `9223` and profile `/tmp/chrome-scholar-002`.
- Do not run live Scholar mutations concurrently with merge automation or another Scholar worktree.
- Do not use network requests or hidden APIs. The helper must act through the visible Scholar UI over CDP.
- Keep pre/post raw artifacts in `_local/scholar_ui/` unless intentionally curating a small evidence artifact for the repo.

## Workflow

### Queue workflow for many candidates

Capture a broader read-only Add Articles evidence set. Use explicit caps when scanning more than the conservative default:

```bash
env UV_CACHE_DIR=/tmp/uv-cache uv run scripts/run_scholar_add_articles_scan.py \
  _local/scholar_ui/add_queries.txt \
  --cdp-url http://127.0.0.1:9223 \
  --artifact-dir _local/scholar_ui/add_batch \
  --capture-add-articles-pages 5 \
  --max-add-articles-pages 5 \
  --max-queries 20
```

Build or refresh a local add queue from parsed evidence:

```bash
uv run scripts/discover_scholar_add_queue.py \
  --artifact-dir _local/scholar_ui/add_batch \
  --queue-file _local/scholar_ui/add_batch/add_queue.json
uv run scripts/review_scholar_add_queue.py \
  --queue-file _local/scholar_ui/add_batch/add_queue.json \
  list --triage --limit 100
```

Show candidates and record operator decisions:

```bash
uv run scripts/review_scholar_add_queue.py \
  --queue-file _local/scholar_ui/add_batch/add_queue.json \
  show --id add:DOC_ID
uv run scripts/review_scholar_add_queue.py \
  --queue-file _local/scholar_ui/add_batch/add_queue.json \
  update --id add:DOC_ID --status approved --note "Operator approved"
uv run scripts/review_scholar_add_queue.py \
  --queue-file _local/scholar_ui/add_batch/add_queue.json \
  update --id add:OTHER_DOC_ID --status skipped --note "Not my paper"
```

Dry-run approved candidates serially:

```bash
env UV_CACHE_DIR=/tmp/uv-cache uv run scripts/run_batch_scholar_add_queue.py \
  --cdp-url http://127.0.0.1:9223 \
  --queue-file _local/scholar_ui/add_batch/add_queue.json \
  --artifact-dir _local/scholar_ui/add_batch \
  --limit 5
```

If the dry-run results are correct and the operator approves the live batch, execute approved candidates serially:

```bash
env UV_CACHE_DIR=/tmp/uv-cache uv run scripts/run_batch_scholar_add_queue.py \
  --cdp-url http://127.0.0.1:9223 \
  --queue-file _local/scholar_ui/add_batch/add_queue.json \
  --artifact-dir _local/scholar_ui/add_batch \
  --execute \
  --confirm "ADD BATCH <manifest fingerprint>" \
  --limit 5
```

For one approved item by id:

```bash
env UV_CACHE_DIR=/tmp/uv-cache uv run scripts/run_next_scholar_add_queue_item.py \
  --cdp-url http://127.0.0.1:9223 \
  --queue-file _local/scholar_ui/add_batch/add_queue.json \
  --id add:DOC_ID
```

### Single-candidate workflow

Review existing add-articles evidence:

```bash
uv run scripts/scholar_hygiene.py evidence add-articles --status not-in-profile --limit 5
uv run scripts/scholar_hygiene.py review
```

Ask the user to launch an isolated logged-in Chrome session:

```bash
open -na "Google Chrome" --args \
  --remote-debugging-port=9223 \
  --user-data-dir=/tmp/chrome-scholar-002
```

Dry-run the reviewed candidate. Include `--query` when the helper should open/search the Add Articles modal from the profile page:

```bash
env UV_CACHE_DIR=/tmp/uv-cache uv run scripts/mutate_scholar_add_articles.py \
  --cdp-url http://127.0.0.1:9223 \
  --doc-id DOC_ID \
  --title "Exact reviewed title" \
  --query "Reviewed query"
```

If the dry-run proves the row and the operator approves, execute the same candidate with the exact confirmation phrase:

```bash
env UV_CACHE_DIR=/tmp/uv-cache uv run scripts/mutate_scholar_add_articles.py \
  --cdp-url http://127.0.0.1:9223 \
  --doc-id DOC_ID \
  --title "Exact reviewed title" \
  --query "Reviewed query" \
  --execute \
  --confirm "ADD DOC_ID"
```

Refresh evidence after any live add:

```bash
env UV_CACHE_DIR=/tmp/uv-cache uv run scripts/run_scholar_add_articles_scan.py \
  plans/artifacts/scholar_ui/curated_queries.txt \
  --cdp-url http://127.0.0.1:9223
uv run scripts/scholar_hygiene.py detect
uv run scripts/scholar_hygiene.py review
```

## Stop Conditions

Stop without executing when a candidate is missing, duplicated, disabled, title-mismatched, already marked `in profile`, or when the Add button stays disabled. Stop on CAPTCHA, unexpected navigation, modal state drift, repeated screenshot/capture failure, or any mismatch between the reviewed evidence and visible UI.

## Execution and evidence contract

- Direct helpers require a matching successful preview in the same CDP session.
- Approval is invalidated when reviewed identities or metadata change.
- Operation journals live in `_local/scholar_ui/operations/`. Never delete a journal to retry an uncertain action.
- `executing` or `needs_verification` requires read-only reconciliation; do not repeat the mutation.
- An operation is successful only when fresh evidence verifies the intended profile change and unchanged unrelated entries.
- Search captures must wait for loaded results; a loading dialog is not empty evidence.
- Read-only campaign coverage must record capped and blocked queries explicitly.

Live add batches are limited to five exact candidates. The successful batch preview writes a frozen manifest and prints its confirmation. Review that manifest before executing. Each item must verify before the next starts.
