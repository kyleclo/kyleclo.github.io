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
