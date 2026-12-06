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

## Integration and live validation (November 2026)

The cleanup worktree combines the Add Articles queue with main's search memory and merge safeguards.
Operation journals and frozen batch manifests are required for execution. Old approvals require renewed review.
Uncertain or interrupted operations cannot be repeated; inspect their evidence and use `scholar_reconcile.py`
with fresh read-only captures. This command updates the operation journal; reconcile its queue record separately
through review after inspecting the journal. Do not erase journals to bypass this requirement.

Current validation: 110 offline tests pass, including campaign resume and evidence checks. Three isolated browser-fixture tests passed previously. A complete live profile snapshot contained 150 entries.
An explicitly approved single add (`8dVKLI6pdEYJ`) was verified by a fresh in-profile result and a complete
151-entry profile comparison with no unrelated changes. Loaded-result pagination was exercised over two pages.
The initial search exposed and fixed a loading-dialog capture race. The first live merge passed on December 5: the approved OLMo duplicate disappeared,
the intended canonical entry and unrelated metadata were preserved, and the survivor detail contained the added variant.
The profile went from 151 to 150 entries. Initial bounded searches on December 5
found no verified missing candidate pair. The first 120 Kyle Lo results and three title queries were reviewed;
unlinked results remained unapproved. No additional articles were added during those scans, and a fresh 150-entry profile comparison
confirmed unchanged membership and metadata after the scans. The paper-by-paper campaign has searched 10 of
170 title records (20 queries, 52 pages). The next-ten run stopped after eight additional records when three
unapproved SciBERT variants needed review. One query hit the 20-page cap. Candidate stops currently occur after
each query, so the final query raised the pending count from one to three. The final profile comparison for this
campaign checkpoint was initially pending because Playwright was unavailable in the offline cache; no download was attempted.
The December 5 follow-up found Playwright in an existing local Python environment and completed fresh profile
comparisons before and after three targeted candidate dry-runs. All 150 rows, metadata, and citation counts matched
the campaign baseline. All three SciBERT candidates passed exact-title, enabled, and not-in-profile checks.
The user then explicitly approved `rxrSJhtguLMJ` followed by `1Q4bPZGZIncJ`. The frozen two-item batch preview
matched the reviewed identities and metadata. Serial execution verified each addition before continuing:
150 to 151 to 152 entries. Fresh Add Articles captures mark both exact candidates in profile, and the final
complete profile preserves every preexisting row, its metadata, and its citation count. Both journals are verified;
do not repeat these additions. Both added rows retain the malformed year 1903. No merge was authorized or performed.
`rPpOIh2V0HAJ` remains deferred and unapproved. Campaign search coverage is unchanged; only the two verified
candidate dispositions were updated, with the preceding ledger preserved locally. Broad searches remain paused.
See `plans/artifacts/scholar_ui/campaign_progress_20261205.json` for the historical bounded campaign checkpoint,
`plans/artifacts/scholar_ui/scibert_candidate_review_20261205.json` for the pre-approval review, and
`plans/artifacts/scholar_ui/live_add_batch_test_20261205.json` for the successful batch evidence.

`scholar_campaign.py --profile-snapshot SNAPSHOT --output-dir NEW_DIRECTORY` creates a paper coverage ledger
and query list. Use 20 pages per query, eight low-yield pages, eight seconds between pages, and twelve seconds
between queries; record caps and interruptions rather than claiming exhaustive coverage. The current ledger
contains 170 distinct title records from the profile and bibliography.

`scholar_hygiene.py detect --profile-snapshot SNAPSHOT` uses current membership evidence while explicitly
labeling historical versions-based metadata issues for recapture. Raw captures stay under `_local/scholar_ui/`.

Remaining release checks: full campaign and dispositions, reconciliation of the
historical records, broader browser fixture coverage, and local Jekyll build. The available system Ruby lacks Bundler
2.5.18 and Docker is not running. No push or deployment is authorized as part of this delivery.

The December 6 PR validation review rechecked all 110 offline tests and three isolated browser fixtures.
The latest CI logs at `53e5fbf` confirmed three inherited blockers: unavailable Ruby 3.3.5 on Ubuntu 26.04,
an unused commented Unsplash redirect returning 401, and five formatting failures. Prepared fixes pin Ruby
3.3.14 as identified by the setup log, remove the unused redirect comment, format four data/documentation files,
and install the locked formatter with `npm ci`. The unchanged Liquid template passes the locked plugin;
the previous CI install command replaced locked versions. JSON values and project page behavior are preserved.
Successful CI on the corrected revision and a site build remain pending; the unchanged local build failure
was not retried. See `plans/artifacts/scholar_ui/pr_validation_20261206.json`. The bulk-discovery implementation
has not started, and this validation work performed no Scholar requests or mutations.

## Working checkout

Continue implementation on `scholar-cleanup-workflow` in `../kyleclo.github.io-scholar-cleanup/`.
The original `main` checkout is preserved. Its modified and untracked files are archived under
`_local/original-checkout-20261204/`; the tracked consolidation inventory records their hashes.
The former `_local/scholar-implementation/` staging copy is retired; do not develop or run live corrections there.

## Resumable search campaign

Prepare a fresh ledger with `scholar_campaign.py`, then run:

```bash
uv run scripts/run_scholar_campaign.py _local/scholar_ui/campaign_20261205/coverage.json \
  --cdp-url http://127.0.0.1:9223 --max-papers 2 --stop-after-candidates 2 \
  --prioritize SciBERT --prioritize S2ORC
```

The runner saves each query before starting, skips completed queries on resumption, and retains interrupted
attempts and their captures. Interrupted queries restart from page one in a new attempt directory.
Queries stop at 20 pages, eight consecutive low-yield pages, or no next page; caps are not exhaustive coverage.
Pagination drift and mismatched profile/query evidence stop the run. A profile lock excludes simultaneous mutations.
Candidates are only suggestions for review: the runner never approves or performs account changes.
Record reviewed dispositions in search memory (or update candidate status in the ledger) before resuming past a candidate stop.
