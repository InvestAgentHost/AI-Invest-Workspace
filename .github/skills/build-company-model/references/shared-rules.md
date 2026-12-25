# Shared rules & data contracts — the single authority

This file is authoritative for agent task sizing, what each agent
receives, output contracts and receipts, `raw/STATE.md`, and the
schemas of the data files under `raw/`. Every template in
research-and-verify.md operates under these rules; SKILL.md routes
here. If wording anywhere else appears to conflict with this file,
this file governs.

## 1. Task sizing

Use sourcing.md §2 for KPI eligibility: repeatedly disclosed operating metrics,
with annual and discontinued series retained for their justified history.
Establish the accepted list before historical KPI backfill; first reads capture
in-scope candidates and observations together (§9), not every number on a page.
Required statement, note, segment and material bridge disclosures retain their
own financial scope. Assign a bounded document set with a concrete
output, and admit only completed reviewed receipts or subreceipts (§3).
Never allocate a new agent just to re-read values already captured.

- **Work categories are not agent counts.** The KPI principal source
  categories (sourcing.md §3) and the six statement × period-block
  transcription slices (IS/BS/CF × annual/quarterly) are categories of
  work, not a requirement to enumerate every document in every category.
  Each agent receives a bounded DOCUMENT SET of at most ~6 relevant documents;
  combine categories when they share a table or resolve the same accepted
  metric. Add batches only for named financial, recurring-metric or comparison
  needs, not to sweep archives for new incidental figures.
- Keep unresolved value/review batches around 25 related identities or a
  bounded source set; this is a sizing guide, not a reason to fragment one
  cached table into dozens of repeated reads. Group by common document and
  semantic scope before period when that reuses the same evidence.
- Give IS/BS/CF and the comparability decisions needed for those rows first
  claim on host capacity. Launch independent statement slices together;
  notes, bridges, KPI inventory and N/D second reviews use spare capacity or
  follow the first saved workbook. Do not reserve all workers for support work.
- Land a completed document/table chunk promptly (§3). Admit its stable
  identities and build the usable statement phase without waiting for all
  aliases, historical candidate decisions, or the enclosing agent batch.
  Ambiguous identities block only their own values and dependent calculations.

## 2. What each agent receives, and the two roles

Each agent prompt = the constraints block below (verbatim) + the ONE
phase template that applies (research-and-verify.md) + the agent's own
slice (its document set; its register slice INCLUDING each metric's
`metric_id`, `aliases`, `kind`, `unit`, `definition`, and
`applicable_periods`; or the workbook row list for a verification
gate) + the period window. Never the whole workflow, never another
phase's template.

Build each prompt with `tools/make_brief.py write` (coordinator.md): it copies the
constraints block and the template below word for word, adds the agent's slice and the
receipt format, and records their hashes. Do not retype or shorten them.

**Constraints block — paste verbatim into every agent prompt:**

> Write your full output to `<working dir>/raw/<agent-name>.md` (and,
> for value collection, the machine-readable records file §9).
> After EVERY completed document or assigned table, publish a completed
> subreceipt with exact scope and source hash; land reviewed JSONL atomically
> under §3/§9. Keep unfinished records outside pipeline ingestion.
> Take numbers from the table store, not by reading documents. Every table of every
> planned document is already extracted, one line per printed row, with the period of
> each column: `python3 <skill>/scripts/table_store.py list WORKSPACE --doc ID` (the
> tables of a document), `find WORKSPACE --grep REGEX [--doc ID]` (rows by name),
> `show WORKSPACE --doc ID --table N` (the rows), and `records WORKSPACE --doc ID
> --table N --out raw/candidates/<you>.jsonl` (candidate records with value, period,
> caption and locator, so that you never retype a number). Open a document's text only
> for (a) sentences: search for the section, read that section; (b) a document or page
> the store lists as unreadable or as `image_pages`: look at the page; (c) a column whose
> period shows as `?`, or a row that looks wrong. Never print a whole document.
> Use your own temporary folder (`<working dir>/raw/tmp/<agent-name>/`); never write to
> a path another agent may use.
> Tables exactly in the requested structure, rows in the order the
> source document presents them — never re-sorted. Stay within the assigned
> financial scope or accepted recurring KPI list. For an assigned row, record
> every period the document prints — comparative columns, the Q4 or full-year
> column, quarterly tables in an annual deck — even when the period is outside
> your assigned list; the host extends the row's periods.
> KPI discovery follows sourcing.md §2; one-off numbers do not trigger new
> rows, historical searches or N/D checks. Cite a source URL
> for every number. Record figures exactly as disclosed — period
> length, units, and filing vintage included; RESEARCHERS never
> derive, annualize, or estimate (assembly-stage standalone-quarter
> derivation for additive flows is governed by
> research-and-verify §6, never done here). A blank cell is not an
> answer: every assigned in-scope cell has a sourced value, a supported
> non-disclosure finding with checked documents, or an explicit inaccessible
> / pending status with the reason and next action under §7. Never label an
> unreadable source N/D. Researcher non-disclosure findings still require the
> independent check before acceptance.
> Your FINAL MESSAGE is a receipt only, in the format your prompt
> specifies — no tables, no values in the final message.

**Codex workers.** In the Codex version an "agent" is a fresh `codex exec`
started by `scripts/codex_workers.py`; its prompt is the brief file built
exactly as above (codex-routes.md §5), and its receipt and records are the
files the brief names.

**Coordinator vs research role (sequential mode).** The rule that no
filing, deck, or raw file enters the main conversation binds the
COORDINATOR role. One exception: to settle a disagreement between two
agents, or to decide which row a value belongs to, the coordinator may
read ONE named page, table or slide and records it in STATE.md. When no subagent facility exists, the same session
may act in the RESEARCH role for one bounded document set at a time:
read those sources, persist the full output to the raw/ files, then
return to coordination carrying only the receipt. A second pass by the
same session is NOT independent-agent verification: record that
limitation in STATE.md and the delivery message, and the corresponding
normal-completion claim is blocked unless the user accepts a clearly
labeled limited delivery.

## 3. Output contract and receipts

- **Research agents** (KPI inventory, KPI value, statement
  transcription, BS note detail, non-GAAP bridge, comparability): full
  output to `raw/<agent-name>.md` (value agents also write the §9
  records file); final message EXACTLY
  `file: <path> | rows: <n> | opened: <doc list> | failed: <doc list
  or none> | caveats: <one line>` and nothing else.
- **Completed subreceipts** use the research receipt format and identify the
  exact document/table scope, source hash and immutable output file. The host
  can count-check and admit that completed chunk while the parent task keeps
  working. A final parent receipt is not an ingestion prerequisite. For a
  table within an otherwise unfinished document, use a reviewed scoped plan
  entry with `parent_doc_id`/`reviewed_sections`, the same source hash and an
  exact locator; do not mark the whole
  parent document reviewed. Partially written files and unreviewed facts are
  never eligible. Publish new files atomically rather than reading a writer's
  mutable append buffer; keep the source evidence and original receipts.
- **Verification agents** (completeness, presentation, KPI parity,
  spot-check): full detail to `raw/<gate>_findings.md`; final message
  = one verdict line, the count checked, and the FAILING items only,
  one line each. Concise failure summaries in the final message are
  permitted and expected — that is the difference from research
  receipts. Passing items never appear in a final message.
- Wherever a template says **"Return X"**, it means: write X to the
  agent's output file, never into the final message.
- **A supported no-disclosure finding is a completed result.** When an
  agent's honest conclusion is that the company discloses nothing in
  its assigned scope (e.g. no non-GAAP measures), it writes the marker
  `completed_no_disclosure` plus a `reviewed:` line NAMING the
  documents checked and a `Conclusion:` line stating the finding.
  Each field's content sits after the colon ON THE SAME LINE —
  count_check.py parses the two lines separately and rejects an empty
  field, so the marker with a bare `reviewed:` or `Conclusion:` label
  is an empty template and fails, exactly like empty or heading-only
  outputs. The script checks presence only; whether the sources
  support the conclusion is the research agent's responsibility. The
  finding never fabricates a row and never removes expected KPI cells
  from a coverage denominator.
- On each receipt, run `python3 scripts/count_check.py` on the output
  file(s): zero data rows, a count far below the receipt, a
  failed-documents report, or a failed document that actually exists →
  inspect that ONE receipt and repair the affected output. Do not repeatedly
  retry a documented inaccessible source or a known unchanged failure.
  Record results in STATE.md and follow the bounded recovery rule (§8).

## 4. STATE.md

`raw/STATE.md`, updated after each completed source chunk and phase, holds: the period
window; the accepted recurring KPI list/cadences and scope decisions; the
document plan status summary (§6); the source-presentation and basis
map (including every definition change with its earlier-definition periods
and source, and any UNRESOLVED
balance-sheet classification flags — data-schema.md);
the register row count; agents launched and whether each output file
landed; the progress measures (§7) and current gate states; the
n/d cells awaiting a second check; recorded limitations (§2 role
limits, inaccessible evidence); id/unit/label conventions chosen; the
next phase; source/output hashes and accepted receipt IDs; changes since the
last build; retry decisions; and exact remaining work. The analyst's answers
and choices are logged verbatim in `raw/decisions.md` with `model_pipeline.py
decide`, at the moment they are given. **After a compaction or in a new
session: run `model_pipeline.py resume WORKSPACE` (it prints STATE.md and
decisions.md), then resume the named phase.** Verify existing receipt identities
and hashes; re-run count checks only on new, changed, or suspect outputs.
Never reconstruct values from memory or restart full source reads merely
because the conversation compacted.**

Run `model_pipeline.py progress` after each completed chunk and inspect its
recorded status with the current blockers. Default operator checkpoints are a
30-minute delivery review and escalation when no usable saved file exists at
60 minutes; configure them for the task and record any override. At escalation,
name the blocking dependency and reassign capacity to a core checkpoint, or
report the concrete technical blocker. These are host-invoked checks, not an
automatic daemon, wakeup or promised completion time. See execution.md for CLI
arguments. Never mark work reviewed or complete merely because time elapsed.

## 5. Register schema — canonical and coverage subsets

The deterministic pipeline uses `raw/metric_register.json` for accepted
statement, KPI, and note identities; execution.md defines its exact ingestion
contract. `raw/kpi_register.json` is the KPI subset used by the coverage checker
and legacy builds. Note coverage uses its separate subset (§7). Do not maintain
contradictory hand-edited authorities.

Each register uses `{"metrics": [...]}`, one record per metric identity. The
unified pipeline additionally records `scope: "statement" | "kpi" | "note"`,
`basis_id`, and `measurement_type: "stock" | "flow" | "rate"`. Fields:

- `metric_id` — REQUIRED, unique, stable. The join key everywhere:
  register, value collection, coverage, workbook mapping,
  verification. Identity distinguishes segment/reporting perimeter,
  unit, `kind`, and definition/basis version — so a guidance series, a
  different economic unit or redefined series is a DIFFERENT id. A
  different id does NOT mean a different workbook row: the identities of one
  line item across definition changes sit on ONE analytical row through the
  layout's `"metric_ids": [earlier, ..., current]`, each covering only its own
  periods (data-schema.md L1). Currency
  scale alone (millions versus billions) need not create a new identity when
  definition, precision, period, and perimeter are compatible: preserve the
  raw unit and apply a documented conversion. Within one period, prefer the
  exact value over a rounded headline. Across periods, a rounded or deck value
  of the same metric fills a period that has no exact value, on the same row,
  as `value_kind:"approx"` with the venue in the note. Venue, precision or
  cadence alone never creates a second identity or a second row; two rows that
  each hold half of one metric's grid are a split row and fail the grid audit.
  Do not merge level measures into growth/change measures. Recommended shape:
  `<segment>.<slug>.<unit>.<kind>.v<definition_version>`.
- `name` — latest disclosed wording (the workbook row label);
  `aliases` — every other disclosed wording. A pure rename (unchanged
  meaning and unit) KEEPS its metric_id and adds an alias; a material
  definition/basis change gets a NEW metric_id with the break
  documented in both records' notes, and both ids are listed on the same
  row (`metric_ids`). First-reported values of restated periods (the
  earlier definition) get their own memo identity, e.g.
  `<segment>.<slug>.first_reported.v<n>`, whose `applicable_periods` are the
  restated periods only. Never join on display name +
  segment; never silently merge ambiguous legacy records — migrating a
  legacy register means assigning ids explicitly, with review.
- `segment` (or "company-level"), `unit`, `definition` (one line, the
  company's own), `definition_version` (integer, bump on
  redefinition).
- `kind` — `"actual" | "guidance" | "target" | "illustrative"`.
  Actuals stay separate: forward-looking or illustrative figures never
  mix into actual rows or the numeric denominator (they may get their
  own clearly labeled workbook block).
- `inclusion_basis` — for a KPI, the recurrence evidence under sourcing.md
  §2: source locators and reporting periods, or the supported new-routine
  exception. `"borderline"` belongs in candidate output, not an accepted KPI.
- `applicable_periods` — REQUIRED for actuals: the confirmed list of
  period labels where a value is expected, built from the model window
  ∩ the disclosed range ∩ the metric's cadence, with the reasoning in
  `scope_basis`. Annual-only, monthly and discontinued recurring
  metrics list only their justified periods as research targets, not every
  period of the window. Later additions/corrections are
  evidence-backed scope revisions recorded in STATE.md; a range is
  never shortened, and a metric never deleted, because collection
  failed. Event-specific periods are supported for necessary financial bridges
  or explicitly requested additions; they do not qualify a one-off as a core KPI.
  These periods direct research only. Every cell outside them still sits on
  the grid and needs a reason in `raw/blank_cells.json` (§7 item 5).
  **Test the cadence and the period range before you set them**, and name the
  documents in `scope_basis`; these tests become the evidence for the
  row-level blank reasons:
  1. Annual-only: check the latest Q4 release or deck, one 10-Q (or
     half-year report), and the prepared remarks of two quarterly calls for the
     same metric. Quarterly tables in an annual deck or supplement count, and
     so does a quarterly value the CFO gives only on the call.
  2. Quarterly-only: check the latest annual report and the Q4 release or deck
     for a full-year value.
  3. First period: read the comparative columns of the first report that shows
     the metric (a FY2018 report usually carries FY2017), and the report before it.
     When the company prints a growth rate for the first period, record it on its
     own "% change y/y (as printed)" row (data-schema.md), because the
     calculated growth row has no prior-year base there.
  4. Last period of a discontinued series: name the first report that no longer
     prints it, and read its comparative columns.
  5. Stock and rate measures (backlog, headcount, fleet, balances, year-end
     mix %): the disclosed year-end figure is the observation for both the FY
     and the 4Q label. Record it once per label from the same source locator.
     This is one disclosure under two period labels, not the derived display
     that data-schema.md L7 keeps out of coverage.
- `venues`, `first_disclosed`, `last_disclosed`, `frequency`, `basis`
  (rounded / indexed / illustrative caveats).
- `candidate` — unresolved discovery is retained in a separate candidate
  artifact with its reason, not silently admitted to the accepted actual
  register. If importing legacy candidate rows already in the register,
  preserve the old register and key-set audit; resolve their eligibility
  explicitly. A legacy one-off KPI can be excluded under the corrected scope
  with a recorded eligibility reason and before/after key sets; preserve its
  source evidence. Never drop a recurring core disclosure because collection failed.

Recurrence is a semantic admission decision, not something the coverage script
infers from a numeric count. Record the evidence in `inclusion_basis` before
backfill. Once the KPI list is established, revise it only for evidence of an
omitted or newly established recurring series, a disclosed definition/cadence
change, or explicit user scope. Necessary financial bridges belong in their
financial schedules, not the core KPI list. Excluded incidental facts need no
exhaustive candidate log, expected cells or independent N/D checks; the
disclosure inventory (research-and-verify §1C) is the candidate log, built by a
script, and each recurring item in it needs one decision. Keep a
short reason for a plausible candidate exclusion; unresolved incidental
candidates do not block delivery. A suspected omitted recurring series does
require a bounded eligibility review.

Sparse disclosure is explicit: two unrelated event observations do not imply a
recurring series. A cumulative interval, CAGR, period-end stock, annual
flow, quarterly flow, level, percentage growth, and currency change are
separate bases. Define justified actual periods from the source itself; do
not spread event facts, targets, or qualitative milestones across all years.
Currency amounts alone default to reporting-currency millions. Counts, flight
hours, capacity, percentages, ratios, and per-share measures retain their
stated units and suitable precision. Keep source scale, exact disclosed text,
and conversion factors with each observation.

Period identity is canonical: fiscal annual (`FY2024`), fiscal quarter
(`3Q25`), month (`2025-07M`), and event (`EV:<id>`) labels are
distinct — a monthly value never fills a quarter.

## 6. Document plan — `raw/document_plan.json`

The plan is defined up front BY company, period, source category and concrete
financial/recurring-KPI need (sourcing.md §3). It covers required statements,
notes, segments and pre-spin history plus bounded KPI discovery and backfill.
Supplemental calls/decks are required when they resolve an in-scope need,
not simply because they exist. The plan is the denominator for source review — never
define it from whatever happened to download. Fields per document:
unique `id`, `category`, `periods`, `url`, `status`:
`"reviewed" | "outstanding" | "inaccessible"` (inaccessible REQUIRES a
reason),
`image_pages` (a list of pages or slides that are pictures and must be looked at; an agent
adds them when the table store finds no row in a document that shows tables),
`no_table_reason` (15+ characters, for a reviewed document that truly prints no table: a
letter, a short announcement), `no_text_reason` (no text layer at all), `no_picture_reason` (15+ characters, for slides of which only the text
could be kept: how their charts were read, or why nobody can see them), optional `required` (default true — set false only for a
document that turned out irrelevant to the accepted scope or superseded, with
the evidence-backed reason; never merely because access failed),
and optional `resolution: {by: <reviewed plan doc id>, note}` when a
documented, adequate alternative source resolves the evidence an
inaccessible document would have supplied. Newly discovered in-scope
documents are ADDED to the plan when found; an inaccessible document
is never removed to make the plan look complete, and missing evidence
is never silently dropped. Every requested period of every statement
must have a named source candidate or a documented source-availability
research task before collection is treated as complete. A missing historical
filing is a research question, not permission to fabricate a source.
Beside `documents` the plan holds `not_available`: kinds of documents that cannot be had, each with type, periods, reason
(`none_published`, `site_refused`, `not_found`) and the places looked. `scripts/document_types.py` checks that every fiscal year has its
annual report, fourth-quarter release and deck, and every quarter its release, deck, call and quarterly report, and that the
plan holds an investor day, a conference presentation and the standing investor presentation. It also reads the SEC
filing list `raw/filings.json`: every 8-K with item 7.01 (Regulation FD: conference slides, investor days, recasts) filed in
the model's years is in the plan, or stands under `filings_read` with its accession and what it holds
(`{"accession": "0001140361-26-001234", "holds": "press release on a new director; no figures"}`). finalize
refuses a gap that is neither filled nor settled there, and the delivery names what was not obtained.
A plan entry may carry `title` and `reader_name`: the workbook prints a document's name from them, else from its
category and periods (`scripts/doc_names.py`), so write the `category` so that a reader knows the document.
Outstanding required documents block normal completion; a REQUIRED
inaccessible document with no resolution puts source_review in the
blocked state — never a normal PASS — until an alternative resolves it
or the user accepts a clearly labeled limited delivery (which stays
labeled limited). A document that does not exist yet (next year's
comparative) is `not_yet_published`: it is simply absent from the plan
until it exists — it is never recorded as inaccessible and never
blocks.

## 7. Progress and completion — `raw/kpi_coverage.json`

`{"cells": [...]}` with unique key **(metric_id, period)**. The expected
set is the union of each accepted `kind:"actual"` metric's
`applicable_periods`, never the records that happen to exist. Missing,
duplicate, unknown, and out-of-range keys are checked before percentages.
Every cell has `metric_id`, `period`, `status` and the following payload:

- `sourced`: `source: {doc_id, locator}` referring to the document plan.
  `value_kind:"exact"` (default) or `"approx"` requires a finite numeric
  `value`; preserve approximations in `reported_text`/`disclosed_as` and the
  visible label/note. `value_kind:"range"` has no numeric point `value`,
  requires `range:{lower,upper}` and `reported_text`. `value_kind:"bound"`
  has no point value, requires `bound:{operator,value}` and `reported_text`;
  operator is `>`, `>=`, `<`, or `<=`. Never invent a midpoint or remove a
  disclosed qualification. Range/bound observations use a visible text/table
  home instead of a fabricated scalar modeling input.
- `ndisclosed`: supported non-disclosure or not-applicable, no numeric value,
  and `checks` with at least two distinct `{doc_id,by}` pairs. Both documents
  must resolve to the plan. Mechanical presence is not independence: the
  second reviewer must independently assess the exact metric, period, scope,
  aliases, and available evidence. Never convert unreadable evidence to N/D.
- `inaccessible`: refers to a plan document marked inaccessible; remains an
  unresolved evidence limitation unless an adequate documented alternative
  supplies the evidence.
- `pending`: unfinished work, with the next research or review action.

Use `python3 scripts/coverage_check.py raw/ --policy evidence_complete`.
The legacy numeric-target policy is retained for compatibility; it is not
this workflow's sole acceptance criterion. Report separately:

1. **Source review:** reviewed / planned, with outstanding and inaccessible
   documents and any adequate replacements identified.
2. **Register completeness:** independent recurrence/identity and parity findings
   for the agreed financial scope and recurring KPI history; never inferred
   from a percentage. Parity applies the same inclusion test as collection,
   not every numeric observation in the document. Supplemental one-off facts
   outside the accepted scope never enter denominators or block completion.
3. **Numeric fill:** exact/approximate numeric sourced cells / ALL expected
   actual cells. N/D, inaccessible, pending, missing, ranges, and bounds
   remain in the denominator. Also report nonpoint disclosed cells separately.
4. **Evidence resolution:** supported disclosed observations plus independently
   confirmed N/D against the same expected set. A fully evidenced sparse
   model can pass even when numeric fill is below 95%; report that fill
   honestly. Outstanding work and inaccessible evidence cannot count as
   resolved merely to attain a threshold.
5. **Grid completeness:** from `scripts/grid_audit.py` on the saved workbook —
   grid cells (every input row × every period column), populated, blanks
   explained by reason, and unresolved (unexplained, likely misses without a
   cell-level check, unacknowledged split rows). Measures 3 and 4 use the
   register's own expected set, which the build chose; this measure does not,
   so it is the one that shows cells the build never planned. Normal
   completion needs zero unresolved cells; `finalize` enforces it.
6. **Disclosure inventory:** from `scripts/disclosure_inventory.py` on the
   saved workbook and the planned documents' text — documents scanned,
   recurring disclosed quantities, how many are matched to a model row, mapped
   (`in_model`), admitted, excluded by reason code, and unresolved. Table rows are
   compared with the model by VALUE and period: a row name that fits is not enough.
   Measure 5 shows blank cells in rows that exist; this measure shows rows that were
   never created. Delivery in either mode needs zero unresolved items, zero
   invalid decisions, no reviewed document without readable text and no document whose
   tables could not be read; `finalize` enforces it.
7. **Standard items:** from `scripts/required_items.py` — about 36 items every company
   model needs when the company prints them (dividends per share, shares repurchased,
   average price, remaining authorization, shares outstanding, cash interest and taxes,
   capital expenditure not yet paid, debt by instrument, unused credit capacity, lease
   cost, goodwill by segment ...; the list is `references/required_items.json`). An item
   the documents print and no row holds blocks the build. Decide it with the key
   `REQ:<id>` in `raw/candidate_decisions.json` (`in_model` with the row, or `excluded`
   with a reason), or add the row. When a delivered model lacked something the documents
   print, add that item to the list.
8. **Open questions:** `raw/open_questions.json` — `{"questions": [{"id", "by",
   "question", "status": "open"|"closed", "answer"}]}`. The host copies every open
   question of an assembler's log into it and closes each with its answer. `finalize`
   refuses an open one.

`outputs/RUN/RESULT.md` names every check of a build, its result and what is open. Read it
after every build; never infer a pass from the build's status word alone.

**Blank-cell reasons.** `raw/blank_cells/auto.json` holds the reasons a script proved
(`scripts/auto_blanks.py`, research-and-verify §5A; its reviewer name is `auto`; it is
rewritten on every run, so never edit it). `raw/blank_cells.json` holds the host's entries;
`raw/blank_cells/<agent>.json` holds one file per sweep agent, and the file
name is that agent's reviewer name (reviewer names written inside agent files
are ignored). Never change another agent's file without keeping its
original: to withdraw entries that the audit refused, first copy the file to
`raw/blank_cells/_superseded/<agent>.<date>.json` (the audit does not read that
folder), then remove the entries from the live file, and log who removed what
in STATE.md. A whole empty row (`not_disclosed_any_period`) is cleared by two
agents' files for the same row that cite two different documents between them,
or by one host entry naming two reviewers and two documents. N/D, inaccessible and pending cells already in the pipeline
coverage are read from `raw/workbook_cell_map.json`; do not enter them twice.
Each entry is `{"entries": [...]}` with `sheet` and `row_id` (or `row_ids` for
several rows sharing the same evidence), a selector — `periods` (cell level)
or `scope` `annual|quarterly|all` with optional `from`/`to` (row level) — a
`reason`, `docs` (a list of plan document IDs), `reviewers` (a list), and a
`note`. A person who checks lines is named `analyst` or `person:<name>` among the reviewers of a host entry; the Blank
Cell Audit sheet then says how many lines a person checked, and otherwise that none did. When the plan gives each document its `periods`, a cell-level reason
must cite a document that covers the cell (its own period, the next report's
comparative column, the annual report for a 4Q cell, or the Q4 report for a
full-year cell).

| Reason | Use | Minimum evidence |
|---|---|---|
| `not_disclosed` | inside the row's series, the period's documents do not print it | cell level; 2 documents and 2 independent reviewers for the cell, proven by two agent files (or the pipeline coverage checks). Reviewer names typed only in the host file give a `limited` result, never `pass` |
| `not_disclosed_any_period` | an empty row kept on purpose (e.g. adjusted EPS the company never publishes) | the row has no values; 2 documents; 2 reviewers |
| `cadence_not_disclosed` | the company does not publish the metric at this frequency | scope `annual` or `quarterly`; 2 documents of that cadence (§5 tests 1–2) |
| `before_first_disclosure` / `after_last_disclosure` | outside the series' life | `boundary` = the row's first/last POPULATED period of the same cadence (a period column of the row; the audit refuses any other label); 1 document; `comparative_checked` (required) = the boundary report, listed in `docs`, covering the boundary period |
| `not_applicable` | the concept did not exist (product, segment, standard) | 1 document |
| `no_item_this_period` | a statement or note line absent from that period's full presentation (IS, BS, CF, BS Detail) | 1 document covering that period |
| `in_other_row` | the value sits on another row (YTD-as-filed row, the line an item moved into after a definition change, a derived Q4 formula row) | `other_row` that holds the value, or a formula row whose recomputed value (strict: every operand present) is a number; 1 document covering the period; the same metric by row id or label, or a `relation` of `ytd_as_filed`, `derived`, `old_definition`, `new_definition`, `same_metric_other_row`; the cited documents must cover each cell, also at row level; a `same_metric_other_row` relation needs a `note` saying how the other row holds the value; `derived` and `ytd_as_filed` are valid only on additive flows |
| `inaccessible` | the needed document could not be read | a plan document marked inaccessible → limited |
| `pending` | not yet checked | a `note` with the next action; blocks completion |
| `user_excluded` | the user removed it from scope | a `note` quoting the instruction |

Likely-miss flags accept only these reasons:

| Flag | Pattern | Accepted |
|---|---|---|
| `Q4_GAP` | 4Q blank while 1Q–3Q are filled, or the FY value is filled on a row used in quarters or on a stock row (an annual-only rate such as a margin is not flagged) | `not_disclosed` or `inaccessible` at cell level, `in_other_row`, `pending` |
| `FY_GAP` | FY blank while 1Q–3Q are filled | as `Q4_GAP` |
| `INTERIOR_GAP` | blank inside the row's filled range | as `Q4_GAP`, plus `no_item_this_period` at cell level on statement and note sheets only (a gap inside a KPI series needs two readers) |
| `EDGE_PRIOR_YEAR` / `EDGE_NEXT_YEAR` | the year before the first or after the last filled year | cell-level `not_disclosed`/`inaccessible`, `in_other_row`, or a row-level before/after entry with `comparative_checked` |
| `CADENCE` | the row fills one cadence while its block or a same-name row fills both | `cadence_not_disclosed`, before/after, `not_disclosed`, `in_other_row`, `inaccessible` (row level allowed) |

`not_applicable` and `user_excluded` never clear a flag. A before/after entry
that covers cells of the other cadence (annual cells of a quarter-only row)
must cite a document of that cadence, and the first quarterly column of the
window is never a boundary for annual cells. Two entries that give different
reasons for the same cell at the same level are a conflict and leave the cell
unresolved; a host entry that replaces an agent's different reason needs an
`override_note` saying why. When the plan gives documents their `periods`, a
cell-level reason must cite at least one document that covers the cell (the
same quarter this year or next, the same year's annual report for a 4Q cell,
the Q4 report or next annual report for a full-year cell). The Blank Cell Audit sheet shows every `note` to the analyst: write what the
documents show, never remarks about agents, files under `raw/` or the build itself.
A split row (two rows that each hold part of one metric's
grid — the same id once cadence/venue tokens are removed, or the same caption
with one row annual-only and the other quarterly-only) is merged, or
acknowledged with `distinct_from`, a note saying how the series differ, and 2
documents. Generating reasons from the register without reading the named
documents is fabrication, like an invented number.

With `evidence_complete`, normal completion requires the applicable source,
register, input, evidence-resolution, and other workbook gates to pass. A
verified N/D is completed evidence work, not a fabricated number. Unresolved
inaccessible evidence is `limited`; pending/missing work is `blocked`; an
invalid input or financial failure is never a limited PASS. The checker
reports gate states `pass | fail | blocked | not_applicable` and an overall
`pass | limited | blocked | fail`; pass exits 0, limited/blocked exits 3,
validation/gate failures exit 1, and unreadable inputs or structural/schema
errors may exit 2. Read the actual result, not only the process return code.

**Batch N/D evidence and reuse.** A reviewer may issue one receipt for a
bounded set of exact metric-period keys sharing documents and semantic scope.
Store reviewer identity, document IDs/hashes, checked sections/aliases,
perimeter/cadence, dispositions, and covered keys. Coverage cells still carry
the required checks; a batch receipt is their provenance, not an exemption.
Reuse it only for unchanged hashes, exact keys, and the same basis. A new
filing, new period, changed definition, or conflicting evidence invalidates
the affected part; re-review that part only. Same-session re-reading is not an
independent reviewer, and hashes alone do not prove source semantics.
Schedule these batches outside the core workbook delivery path. A one-reader
no-disclosure conclusion stays pending until the independent check lands;
meanwhile release the mechanically checked statement checkpoint with its scope
and limitations. Pending is not N/D and not final acceptance.

**BS note coverage.** Maintain `raw/note_detail_register.json` and
`raw/note_detail_coverage.json` using the same metrics/cells structure. Each
note identity adds `face_row_ref`, `schedule_id`, and
`reconciliation_kind: "component" | "rollforward" | "supplemental"`.
Expected keys are face-line/note identity × justified annual/interim periods,
including the original missing periods. Annual-only detail creates no
1Q-3Q register keys; for a stock (balance) row the year-end value is also the
4Q observation (§5 test 5), so its 4Q keys are expected and its 1Q-3Q grid
cells take a row-level cadence reason in the grid audit. Record sourced components, verified no-detail,
inaccessible, or pending by period. Run:

```
python3 scripts/coverage_check.py raw/ --policy evidence_complete \
  --register note_detail_register.json --coverage note_detail_coverage.json --scope notes
```

A genuinely inapplicable KPI or note register may be empty only with
`register_na:{basis,evidence:[{doc_id,locator}]}` whose cited documents are
reviewed. Under evidence_complete this evidenced N/A can pass with an explicit
limitation; it reports zero expected cells and no invented 100% numeric fill.
An empty unsubstantiated register does not pass.

Note coverage does not itself prove that components reconcile. Separate live
checks require the compatible face line, disclosed subtotal or rollforward
endpoint, and source classification. A supplemental table need not add to a
face balance; record why and never force a residual.

## 8. Stopping rule — finish work without unlimited retries

Use the `checkpoint` command in execution.md to save an isolated `core`
workbook as reviewed statements become usable, then `supporting` workbooks as
segments, notes and recurring metrics land. Keep master scope/register and
observations intact; exclusions from a phase are visible outstanding work,
not removed completion obligations. Missing placement for a future KPI or
unfinished source review outside the phase must not block statement assembly.
Checkpoint status reports only the tested phase and cannot finalize. Continue
the full accepted scope with evidence-backed corrections recorded under §5.
After bounded discovery and the independent recurring-metric omission check,
stop expanding the KPI list and finish its unresolved cells and the grid-audit
worklist. A row the period sweep reports as missing from the model gets the
§2 admission test once; it does not restart discovery. Do not launch new
archive sweeps for incidental figures. Stopping the KPI list never stops the
grid audit: every blank on the delivered grid still needs its reason. Do not call a staged or limited
workbook complete simply because it exists or a time budget elapsed.

For each failed source route: attempt once, retry once only if transient,
then use a different relevant route (official alternative, cached source,
filing exhibit, or bounded visual extraction). After the distinct available
routes fail, save the attempts, source hash/error, and evidence gap. Do not
repeat identical protected/corrupt downloads or indefinite native-app calls.
Use bounded subprocess LibreOffice preflight/recalculation; do not invoke
Excel/CUA/GUI before the first saved workbook or launch an uncontrolled GUI
fallback after a timeout. Record unavailable engine checks as limitations and
continue the affected phase honestly. Revisit failed routes only on changed
evidence or a newly available route.

When all accessible planned work and independent gap checks are finished but
evidence remains inaccessible, stop automatic retries, finish unaffected
checks and formatting, then show the concrete limited workbook and exact
limitations for user acceptance. Do not remove the source or expected cell.

A formula, assembly, unit, row-mapping, or presentation defect supported by
existing evidence is an ENGINEERING failure. Fix it and revalidate the
changed dependencies. After about three distinct diagnostic/fix hypotheses
without progress, preserve the last usable workbook, document the defect and
bounded next action, and report the blockage plainly. Do not turn that defect
into N/D, suppress its check, fabricate a residual, or declare PASS. Broad
re-tests or full re-reads require a new change, failed check, or unresolved
concern; a metadata-only edit does not require recollecting unchanged values.
An administrative review-receipt update alone should not rebuild unchanged
numerical artifacts. Source-plan status/required/resolution changes and source
bytes, values, identities, basis, units, periods, layout or formula changes
still invalidate their affected work (execution.md).

When resuming a pre-update task with an oversized KPI register, preserve the
old register, observations and workbooks before an explicit migration. Re-admit
only evidenced recurring scope under sourcing.md; record old/new key counts,
retained financial obligations, exclusions with reasons and unresolved keys.
Reuse accepted evidence and restart only affected checks. Do not erase hard
missing disclosures or silently rewrite other historical sample workspaces.

## 9. Observation output and reviewed admission

In-scope candidate discovery and source observation capture occur in the same
first relevant read. This is a capture-once rule, not an obligation to transcribe
every number in the document. Save candidate identities and observed facts
separately from accepted
coverage: each observation preserves a local candidate key, document ID/hash,
locator, exact caption/text, period or interval, raw unit/scale, value kind,
raw value/range/bound, and perimeter/basis. These are research artifacts, not
automatically accepted values. The host records a reviewed candidate → stable
metric_id decision and admits only observations whose definition, unit, kind,
period, and scope match. Keep rejected/ambiguous observations and reasons.
Use the actual pipeline ingestion contract in execution.md; a collector must
not assume a JSON file alone performs semantic canonicalization. Unless the
assignment names another path, captured records go to
`raw/candidates/<agent>.jsonl`, where the assemblers read them
(research-and-verify §1E).

The pipeline's reviewed observation files are
`raw/observations/<agent>-<completed-chunk>.jsonl`, one JSON object per line.
Write unfinished batches to a temporary path outside `raw/observations/`, then
atomically rename each completed reviewed chunk into that directory. Preserve
landed chunks unchanged; corrections use explicit new records/selections.
There is no requirement to wait for the entire agent assignment. For example:

```json
{"observation_id":"release_3q25_modules_01",
 "metric_id":"aero.modules_produced.count.actual.v1",
 "period":"3Q25", "basis_id":"aero_standalone_reported_v1",
 "kind":"actual", "measurement_type":"flow", "unit":"count",
 "status":"sourced", "value":68,
 "source":{"doc_id":"3Q25 release","locator":"KPI table, p. 4"},
 "disclosed_as":"68 modules", "limitations":""}
```

`status` and exact/approx/range/bound payloads follow §7; N/D records carry
checks instead of a number. `observation_id` uniquely identifies source
observations; `metric_id` is assigned only after reviewed identity admission.
Preserve source URL/hash and raw unit/period/wording in the immutable evidence
and review trail. The value-agent input includes ID, name, aliases, kind,
unit, definition, segment/perimeter, basis, and assigned unresolved periods.

`model_pipeline.py merge` reads these reviewed records and the canonical
register; conflicts require a documented selection rather than silently
choosing the latest record. Its generated `raw/selected_observations.json`
and KPI/note coverage subsets are the assembly inputs. Source discovery,
core-metric classification, candidate decisions, and source-selection judgment
remain host research work; scripts do not perform them automatically. Legacy
`raw/values_<agent>.jsonl` receipts may be preserved and explicitly adapted,
but do not assume the new pipeline scans that older file pattern. See
execution.md for the exact command and schema contract.

## 9A. Guide history records

Full-year guidance for the Guide History sheet (data-schema.md L10) is collected as its own nonactual series under research-and-verify
§1D. The existing separation rules apply unchanged, and this is how:

1. **Own files, own sheet.** Guide records live in `raw/guidance/*.jsonl` and
   nowhere else. They are not observations (`raw/observations/`), not register
   entries (`raw/metric_register.json`, `raw/kpi_register.json`), and not
   coverage cells (`raw/kpi_coverage.json`). The Guide History table sheet is
   the "own clearly labeled block" of shared-rules §5 and data-schema L7. It is
   a table sheet, so it adds nothing to the grid audit, the numeric fill
   denominator or the cell-mapping check.
2. **Never an actual.** A guide never fills, replaces or estimates a model
   cell, including a blank one. A blank actual cell keeps its blank-cell
   reason; a guide for that year is not evidence for it.
3. **Not a KPI.** Being guided does not make a metric a core KPI. A guided
   metric enters the model only if it passes sourcing.md §2 on its reported
   actuals (Intuitive Surgical's procedure growth is judged on its reported
   history, not on the fact that it is guided). Guide records create no KPI rows, no
   applicable periods and no N/D work.
4. **Actuals on the sheet come from the model first.** The Guide History
   compares each year's final and initial guide with the actual. The actual is
   a live link to the model cell when the model carries the metric on the
   guide's basis and unit, so the number keeps one home. An `actual` record in
   `raw/guidance/` is used only for years before the model window or for a
   company-stated comparison figure the model does not carry. It is research
   evidence for the comparison and is not admitted into the register. When the
   model and an actual record disagree, the sheet shows both; the model value
   stays as it is unless its own evidence is wrong.
5. **Disclosure inventory.** The inventory's forward-looking items stay
   non-blocking. When the Guide History is in scope, a guidance item the
   inventory lists is decided as `excluded` with reason code `guidance` and a
   note naming the guide record ("recorded in raw/guidance/<file>:
   <guide_id>"), so the decision points to where the guide went.
6. **Same evidence standards.** Guide records follow the capture-once rule
   (§9): exact quote, document date, source locator, numbers as stated, no
   derived or estimated figures, a scoped no-disclosure receipt for a document
   with no guide, and inaccessible (never "no guide") for a document that
   could not be opened. Vendor guidance tables are leads or second checks; the
   record cites the company document.
7. **Not a delivery blocker for the statements.** Guide research runs on
   spare capacity after the first usable workbook, like other supporting
   work (SKILL.md principle 5). An unfinished guide history is disclosed on
   the sheet's coverage line ("why history starts at ...: not researched")
   and in the delivery message; it does not block `checkpoint`.
