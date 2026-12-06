# 004 Scholar discovery and bulk review

Status: proposed, December 6, 2026. Based on local code and saved evidence at
`1c7f183`. This document authorizes no searches, account changes, or publication.

Build an automatic discovery pipeline that produces substantial review packets.
Kyle should spend time deciding which records belong on the profile, with one
execution approval for an exact reviewed set. Collection should continue without
conversation after every few candidates. Live additions remain serial and verified.

## What the current evidence tells us

- The December 5 campaign captured 52 pages across 20 queries for 10 of 170 title
  records. These are title records, not necessarily 170 distinct papers.
- Offline inspection of those captures found 360 row observations, 348 distinct
  doc_ids, and 321 doc_ids that appeared enabled and unlinked at least once. Most
  unlinked results are not established matches; 321 is not an addition backlog.
- Five captured SciBERT variants have the visible authors I Beltagy, K Lo, A Cohan.
  The campaign nominated only three. `W9-1skx7xn8J` and `Rh7BoEawfZkJ` were also
  captured, but scored approximately 0.7977 against the particular title variant
  being searched, below the 0.85 threshold. They remain unreviewed, and this old
  evidence does not establish their current availability.
- Candidate matching currently compares each result with the current query's
  paper title, not every known title/identifier in the corresponding paper family.
- The low-yield counter counts new undecided doc_ids, including unrelated papers.
  Consequently a stream of unrelated results can keep a poor query running.
- Every title gets quoted and unquoted queries. Two queries account for 34 of the
  52 pages; one exhausted 14 pages and another reached its 20-page cap.
- Discovery defaults to stopping after two review candidates, evaluated after a
  query. The CLI supports bulk updates, but lacks an evidence-focused bulk review
  interface. Increasing the stop threshold alone would leave matching and review
  problems unresolved.
- The approved two-item add test succeeded: 150 to 151 to 152 profile entries,
  with preexisting metadata and citation counts preserved. This proves the small
  serial workflow, not long-run reliability or a sustainable high request rate.
- Existing captures occupy about 41 MiB for 52 pages. Storage is modest at this
  pilot size; retain evidence rather than weaken capture to optimize prematurely.

Sources: `scripts/run_scholar_campaign.py`, `scripts/scholar_campaign.py`,
`scripts/scholar_hygiene/search_memory.py`, `scripts/review_scholar_add_queue.py`,
`_local/scholar_ui/campaign_20261205/captures/`, and
`plans/artifacts/scholar_ui/live_add_batch_test_20261205.json`.

## Intended operator experience

1. Start a bounded discovery session in the human-launched logged-in Chrome.
2. Let it collect, deduplicate, associate, and rank records without asking about
   each result. A progress report shows budget, coverage, and queued candidates.
3. Open a local review packet containing 25–100 candidates grouped by paper.
4. Mark selected records for Add, Reject, Defer, or further investigation, using
   group selection and keyboard navigation where helpful.
5. Run read-only preflight for the selected records. Review any changed evidence,
   then approve the exact executable set once, including its count and limits.
6. Execute that frozen set in small serial batches. Receive a completion report
   or an exception report, rather than repeated approval requests for unchanged
   items already authorized in the set.

```mermaid
flowchart LR
    A[Saved captures and bounded discovery] --> B[Deduplicate and associate with papers]
    B --> C[Bulk review packet]
    C --> D[Selected records: fresh preview]
    D --> E[Approve exact frozen set]
    E --> F[Serial additions in batches up to five]
    F --> G[Verify each addition and record outcomes]
    G --> B
```

Automatic collection means no per-candidate supervision. It still uses one
headful session, with the operator available for login or browser intervention.
Fully unattended scheduled collection is outside the first release. Offline
review can proceed during collection; live mutation and live discovery cannot
share or concurrently operate on the profile.

## 1. Reuse evidence and build a candidate catalog

First replay the existing 52 campaign captures and the newer review/verification
captures offline. Expand to other relevant historical capture directories only
after provenance and timestamps are checked. Exclude retired staging copies.

Keep all observations, not just the most recent row for a doc_id. Store:

- Profile identity, doc_id, raw title, raw authors/venue, membership and enabled state.
- Parsed identifiers with provenance; capture time, query, result position, and
  artifact hash/path. Truncated or malformed identifiers are not exact matches.
- Proposed paper-family links, supporting and conflicting signals, and classifier
  version. A candidate may have several uncertain links; it is not forced into one.
- Current review disposition and references to verified operation journals.

Deduplicate candidate identity by profile and doc_id. Normalize titles for search
and association while preserving exact displayed titles for execution checks.
Use a rebuildable local SQLite index for observations, family links, and queries;
keep existing queue decisions and operation journals authoritative during migration.
Write decision imports through one owner and export versioned JSON snapshots.
Do not maintain two independently writable approval stores.

An older unlinked capture must never override a newer verified addition. A newer
contradiction goes to reconciliation, not back into the add queue. Missing results
and empty captures do not prove removal. Legacy timestamps and stale evidence are
visible to the reviewer and require recapture before execution.

**Deliverable:** a catalog and first review packet generated without Scholar
requests. The two already-added candidates remain completed. The two additional
SciBERT variants above appear as review suggestions, never as automatic approvals.

## 2. Search by paper family and measured useful yield

Associate bibliography entries and profile title variants into proposed paper
families using exact identifiers, distinctive title agreement, and author overlap.
Retain ambiguous family boundaries; grouping is not permission to merge records.

Search in passes:

1. Broad coverage of families using quoted canonical titles and strong known aliases.
2. Targeted expansion for unresolved families using known title variants,
   identifiers, and author-plus-distinctive-title queries supported by the visible UI.
3. A separate budget for broad queries and deeper pages, including revisiting
   capped queries. Keep an exploration allocation so ranking does not permanently
   hide unusual titles or deep results.

Do not automatically run a broad unquoted fallback for every title. Conversely,
finding an existing canonical result does not establish that no unlinked variants
exist. Track canonical-paper presence and variant-discovery coverage separately.

Process each captured page immediately. Match its rows against all relevant known
paper families, not only the current seed. Track both raw new results and new
plausible candidates. Use plausible-candidate yield for ordinary query scheduling;
keep low-confidence observations for later audit and exploration.

Rank with explainable signals: exact identifier agreement, title/core-title
similarity across aliases, author agreement, venue/year consistency, and conflicts.
Treat malformed years such as 1903 as anomalies rather than automatic exclusion.
Author initials or title similarity alone do not prove ownership. Start with
deterministic rules; an LLM or paid enrichment service is not required for the MVP.

Replace the two-candidate stop with independent session budgets: elapsed time,
query count, page count, and review-backlog capacity. Report packet readiness at
25 or 50 candidates without automatically ending the run. Check budgets between
pages, retain every row on the final page, and record the precise stop reason.

Persist page progress and candidate upserts atomically. Resume with bounded overlap
and validate query and result identities because positions can shift. Track
exhausted, capped, low-yield, interrupted, and blocked queries distinctly. A cap
or low-yield stop is deferred coverage, not proof of an exhaustive search.

**Proposed initial live pilot, subject to separate authorization:** first limit
reached among 30 minutes, 40 queries, 100 pages, or 100 pending plausible candidates.
Use one browser worker and retain the existing 8-second page and 12-second query
spacing initially. Use shallow first passes, with a reserved deeper-search budget.
The final captured page can exceed the backlog threshold slightly; preserve it all.
Based on the saved captures, 100 similar pages would use roughly 80 MiB, with a
proposed 250 MiB storage cap. These are budgets and estimates, not throughput or
candidate-yield promises. Stop on CAPTCHA, unexpected navigation, or UI drift.

## 3. Build a review packet designed for many decisions

Start with a self-contained local HTML report and JSON/CSV export. No hosted app,
third-party service, account integration, or package download is needed. The report
can export decisions as a file for a local CLI to validate and import; it cannot
directly invoke Scholar mutations. Escape captured text and avoid external assets.

The main view shows 25–100 candidates with filters, sorting, select-visible and
explicit group selection. Nothing is approved by default, and bulk selection never
silently includes hidden rows or candidates discovered after the packet was made.

Group by proposed paper family. Each row shows:

- Exact candidate title, authors/venue, and suggested matching paper.
- Why it was proposed and any conflicting signals.
- Existing profile records alongside the candidate, making additional variants
  distinguishable from papers apparently absent from the profile.
- Evidence age and local HTML/screenshot links, with exact doc_id available.
- Add, Reject, Defer, or Investigate decision and an optional note.

Display family-level actions as decisions over an explicit enumerated set. Keep
separate views for likely missing papers, additional citation variants, ambiguous
matches, and low-confidence results. Both missing papers and variants remain
eligible for review. Do not interpret family grouping as a merge instruction.

A packet contains immutable candidate and evidence fingerprints. Imports reject
unknown identities, altered metadata, conflicting decisions, and stale approval
fingerprints. Reimporting the same decision file is idempotent. Multiple open
reports cannot silently overwrite newer decisions. Make Reject reversible and
explain why a rejected candidate reappears when evidence materially changes.

**Deliverable:** Kyle can review a large packet and export decisions in one sitting,
without issuing a separate chat instruction for each row.

## 4. Separate review size from execution size

The existing helper supports at most five live additions per batch. Preserve that
batch size and serial per-item verification initially. Add a campaign controller
that partitions one explicitly approved exact set into ordered batches of at most
five, with checkpoints and pauses between batches. This is a new capability, not
something the current batch helper already supports.

Refactor preview selection so reviewed-but-unapproved candidates can be preflighted
without falsely marking them operator-approved. Freeze an execution proposal only
after these previews. A single explicit authorization can cover that proposal's
exact candidates and bounded execution budget; it cannot cover future discoveries.

The parent manifest binds profile, exact candidates, metadata/evidence fingerprints,
ordered child manifests, and execution limits. Each child manifest must be a subset
of the approved parent and contain no completed item. Execution revalidates the
exact candidate just before Add and verifies the resulting profile state before
the next item. Keep complete membership/metadata comparison and durable journals.

Pause the entire run on changed reviewed identities/metadata, browser state drift,
or uncertain mutation. Reconcile uncertain operations read-only; never retry their
Add automatically. Completed items are never replayed. Restarted sessions require
fresh matching previews; changed candidates return for review. Unchanged candidates
within the original approved scope do not need redundant conversational approval.

Update the add skill and documentation together with this controller to distinguish
large review packets, parent execution authorization, and five-item live batches.
The merge workflow remains separately approved and one family at a time.

## Implementation sequence and validation

| Milestone                           | Scope                                                                                                 | Completion evidence                                                                                                                                                                              |
| ----------------------------------- | ----------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| A: Offline catalog and first packet | Import captures, preserve provenance, family-aware ranking, HTML/CSV/JSON report                      | Five historical SciBERT variants surfaced; the two verified additions excluded from pending adds; false-positive and ambiguous examples retained appropriately                                   |
| B: Bounded continuous discovery     | Page events, durable progress, independent budgets, adaptive query scheduling, coverage state         | Replay tests prove progress survives interruption, duplicate results do not duplicate candidates, unrelated novelty does not reset useful-yield counters, and budget stops retain the final page |
| C: Bulk decisions and authorization | Explicit selection, validated decision imports, reviewed-only previews, frozen parent/child manifests | Offline and local-browser tests reject stale or altered approvals, changed group membership, hidden-row inclusion, and duplicate decision imports                                                |
| D: Serial execution controller      | Partition exact approved set, reuse verified add helper, checkpoint and reconcile                     | Fixtures cover interruption before/after Add, unverified outcomes, and resume without duplicate mutations; separately approved five-item live validation before a larger exact set               |

Run the existing offline suite plus focused tests for each changed behavior. Use
local browser fixtures for loading dialogs, reordered results, CAPTCHA/redirects,
disabled rows, and review export/import. Capture safety failures deterministically;
do not induce them on the live account. No existing successful add is repeated as
a test. Broader browser validation remains a release requirement.

Measure candidate recall and false positives using a manually reviewed sample of
saved rows, including low-ranked results and difficult negatives. The five SciBERT
variants are regression examples, not a complete accuracy benchmark.

For a live discovery pilot, report pages/queries per useful new candidate, fraction
of top-ranked suggestions accepted, reviewer minutes per 50 records, repeated-query
work, capped/interrupted coverage, and all browser interventions. Compare collection,
preflight, review, execution, and verification time separately. Increase the next
budget based on observed results rather than promise a fixed number of adds/hour.

Pilot acceptance goals: produce a usable packet without candidate-by-candidate
interruptions; preserve every decision and observation across restart; obtain
evidence for all approved actions; and make no unapproved, duplicated, or unverified
mutation. A packet may contain fewer than 25 suitable candidates if the search
budget is exhausted; never fill it with weak matches to meet a count target.

## Boundaries and next step

Implement A first: it directly tests the proposed bulk-review experience with
existing data. Then implement B and C before running the separately authorized
discovery pilot; D follows after review quality and failure handling are validated.
Routine offline implementation is distinct from permission for a broad live scan
or a new set of account mutations. This plan requests neither execution nor push.

Do not add parallel Scholar browser workers, bypass browser friction, use hidden
APIs, automate login, or introduce paid enrichment in this phase. Offline indexing
and ranking can be optimized independently of the browser. External bibliographic
sources can be considered later under their own access and budget authorization.

The current 152-row profile, existing verification records, original checkout, and
raw local evidence remain preserved. The previous 10/170 title-record coverage
must remain visible when introducing family-based coverage; do not overwrite it
or claim that re-grouping constitutes additional search.
