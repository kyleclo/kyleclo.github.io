# Scripts

## Bibliography Workflow

### 1. Scrape Google Scholar

```bash
uv run scripts/1_scrape_google_scholar.py
```

Fetches papers from Google Scholar and saves to `_bibliography/gscholar_export.db`.

### 2. Scholar Hygiene Workflow

```bash
uv run scripts/scholar_hygiene.py refresh --coauthors
uv run scripts/scholar_hygiene.py detect
uv run scripts/scholar_hygiene.py review
uv run scripts/scholar_hygiene.py verify
```

Builds a ranked queue of:

- missing profile papers
- under-clustered profile entries
- metadata anomalies

Structured outputs:

- `_bibliography/scholar_issues.json`
- `_bibliography/scholar_issues.csv`
- `_bibliography/scholar_state.json`

Scholar UI artifact paths:

- committed reference notes stay in `plans/artifacts/scholar_ui/`
- raw Playwright screenshots / HTML / parsed modal captures should go to `_local/scholar_ui/`
- `scripts/investigate_scholar_ui.py`, `scripts/mutate_scholar_add_articles.py`, and `scripts/run_scholar_add_articles_scan.py` default to `_local/scholar_ui/`
- only point `--artifact-dir` at `plans/artifacts/scholar_ui/` when intentionally promoting a small curated artifact or note into version control

Scholar merge correction helpers:

- `scripts/discover_scholar_merge_queue.py` — Read-only discovery for likely duplicate profile-row families
- `scripts/review_scholar_merge_queue.py` — Review, show, approve, skip, and annotate merge queue items
- `scripts/run_next_scholar_merge_queue_item.py` — Dry-run or execute exactly one approved merge family
- `scripts/run_batch_scholar_merge_queue.py` — Batch dry-run only; live batch execution is intentionally disabled

### 3. Legacy Wrappers

```bash
uv run scripts/2_check_paper_quality.py
uv run scripts/3_check_coauthor_versions.py
```

Deprecated wrappers around the new Scholar hygiene workflow.

### 4. Download PDFs and Thumbnails

```bash
uv run scripts/get_pdfs.py
uv run scripts/get_paper_thumbnails.py
```

Downloads PDFs to `assets/pdf/` and generates preview thumbnails in `assets/img/publication_preview/`.

### 5. Screenshot HF Dataset Cards

```bash
uv run scripts/screenshot_hf_dataset.py
```

Uses Playwright to screenshot a Hugging Face dataset card for entries without a traditional PDF. Requires `uv run playwright install chromium` first.

## CV Generation

```bash
python scripts/generate_cv.py              # generate and push to Overleaf
python scripts/generate_cv.py --short      # short (industry) CV
python scripts/generate_cv.py --dry-run    # preview without writing
python scripts/generate_cv.py --local-only # write locally, no push
```

Generates `publications.tex` from `papers.bib` and pushes to the Overleaf CV project.

## Utilities

- `scripts/sort_bib.py` — Sort `papers.bib` in reverse chronological order
- `scripts/sort_news_articles.py` — Renumber news article files
- `scripts/inspect_papers_db.sh` — Print summary of the Google Scholar SQLite DB
- `scripts/check_file_sizes.py` — Check for oversized files in the repo
- `scripts/investigate_scholar_ui.py` — Read-only Playwright helper for Scholar UI investigation, including CDP attach, bounded Add Articles pagination, and curated multi-query scanning
- `scripts/mutate_scholar_add_articles.py` — Bounded one-row Add Articles mutation helper with explicit confirmation and pre/post evidence capture
- `scripts/run_scholar_add_articles_scan.py` — File-based wrapper for bounded curated Add Articles scans

## Reviewed Scholar corrections

Build an add queue from saved evidence, review exact candidates, and preview approved items:

```bash
python3 scripts/discover_scholar_add_queue.py --artifact-dir _local/scholar_ui/add_batch
python3 scripts/review_scholar_add_queue.py list --triage
python3 scripts/run_batch_scholar_add_queue.py --cdp-url http://127.0.0.1:9223 --limit 5
```

Queue creation never approves candidates. Use the review command to record an explicit operator decision.
A successful batch preview writes a frozen manifest and prints the exact confirmation needed for execution.
Adds run serially, at most five per batch, and each must verify before the next starts. Merge execution remains
one reviewed family at a time; live merge batching is disabled. See the repository add/merge skills for exact commands.

Approval fingerprints bind candidate identity and metadata. Changed evidence invalidates approval.
Queue previews must also match the reviewed authors and venue shown in the live candidate row.
Durable journals under `_local/scholar_ui/operations/` block completed, executing, or uncertain actions from
being repeated. Never erase a journal to retry. Use `scholar_reconcile.py` with fresh before/after evidence
for an uncertain execution, then reconcile the queue record through review. No recovery command repeats the mutation.
Replay checks compare candidate or row IDs, so renaming or reordering the same targets cannot bypass an earlier journal.

All correction queues, candidate decisions, manifests, and raw browser evidence belong under `_local/scholar_ui/`.
`candidate_decisions.json` stores profile-bound candidate dispositions only; it contains no query history or approvals.
Verified additions record their disposition there. Historical decisions can prevent repeat work but do not establish
fresh verification. `scholar_hygiene.py evidence add-articles --include-decided` includes previously handled candidates
for read-only inspection. New corrections still require an exact preview and explicit approval.

The local state is ignored by Git. Back up and restore the whole `_local/scholar_ui/` directory, including journals,
before using a different checkout or machine for live corrections. An empty checkout has no knowledge of prior actions.
Do not treat a saved historical queue or an imported disposition as execution authorization.

Validation uses temporary queues and journals:

```bash
python3 -m unittest discover -s tests -v
python3 -m unittest discover -s tests/browser -v
```

The browser fixtures require Playwright and an existing CDP browser on port 9223. They create an isolated context,
intercept every request, and disable networking in that context. They cover changed or ambiguous candidates,
disabled controls, CAPTCHA, wrong profiles, login redirects, and prevention of retries after an unverified add.
Run the two suites sequentially because they exercise the same profile operation lock. Site builds use the
repository's separate Jekyll toolchain. Discovery campaigns and bulk-review reports are follow-up work.
