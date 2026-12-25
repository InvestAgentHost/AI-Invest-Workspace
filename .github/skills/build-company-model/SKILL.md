---
name: "build-company-model"
description: "Build or update a sell-side-style historical financial model for a public company: detailed statements, balance-sheet notes, segments, and core operating metrics the company repeatedly discloses. Each line item stays on one continuous row for analysis, with definition changes shaded and explained rather than split into new rows; traceable sources, collapsed check rows with a visible pass/fail summary, pre-spin parent and carve-out history, formula analysis sheets on the same grid (revenue model, cost structure, unit economics, EPS algorithm) and a full-year guide history. Use for financial modeling, spreading financials, or historical company statements in Excel; supplies the base workbook for valuation-pages and cap-matrix-build."
---

# Build Company Model (Codex version)

> **Workspace override — FocusAlpha only.** Fiscal.ai data retrieval is disabled in this installed copy. Do not load the Fiscal.ai adapter, call Fiscal.ai MCP tools, or run `feeds.py fiscal`. Use FocusAlpha for vendor data and the filing/IR routes below. The original Fiscal.ai material is retained only inside comments for traceability.

**Codex version.** The model design, research scope, scripts and delivery gates are the same as in the
Claude version of build-company-model v1.8 (this is Codex package v1.8.1). Only the way the work gets done differs: Codex has a shell on
the analyst's computer and none of Claude's tools (the Agent tool, connectors loaded with ToolSearch, the device
bridge, the built-in browser, sending files into a chat). Read
[codex-routes.md](references/codex-routes.md) at step 0 and [codex-save.md](references/codex-save.md) before the first
FocusAlpha call, and follow it wherever this file or another
reference names a Claude tool, a browser route or "the host". Research jobs run as fresh `codex exec`
workers through `scripts/codex_workers.py` (codex-routes.md §5), so the coordinating session's context
does not fill and compact; the workspace and the delivered workbook live in the company folder
(codex-routes.md §2).

Produce a usable, detailed historical workbook for company research. The
primary product is a clean, professionally formatted, sell-side-style financial
and operating history with clear accounting boundaries, live checks, and
traceable sources. Preserve all required financial statement and note lines,
and the exact evidence for accepted recurring operating metrics. KPI scope is
bounded by repeated company disclosure; a script compares every printed table row
and every repeated sentence of the planned documents with the model by value, so
none is left out without a recorded reason.
Do not turn routine wording changes into repeated statements or invent
comparable history.

One workbook per company: `Cover → Charts → Income Statement → Balance Sheet →
BS Detail → Cash Flow → Segments → <segment sheets> → <supplementary sheets> → Revenue Model → Cost
Structure → Unit Economics → Algorithm → Guide Scorecard → Guide History →
Definition Changes → Blank Cell Audit → Sources`, with supporting
sheets as needed. Default: 11 annual fiscal years on the left, five truly empty
scratch columns, and fiscal 1Q24 through the latest filed quarter on the
right. Honor the user's requested window. This is historical modeling;
forecasting or valuation is a separate scope unless requested.

## Load references by phase

- [coordinator.md](references/coordinator.md): what the main session reads at each
  step, how agents are briefed (`tools/make_brief.py`), which model does which job, the status screen and the
  stages, saves and handovers. Read first, at step 0 and after any compaction; it
  names the sections of the files below that each step needs, so they are not read
  in full at the start.
- [shared-rules.md](references/shared-rules.md): task contracts, raw schemas,
  progress, evidence reuse, and completion rules. Read before research.
- [sourcing.md](references/sourcing.md): statement authority, core KPI scope,
  document coverage, and automatic spin-off research. Read at scope setup.
- [execution.md](references/execution.md): staged execution, deterministic
  pipeline, checkpoints, caching, and bounded recovery. Read at setup/resume.
- [research-and-verify.md](references/research-and-verify.md): bounded research
  templates (assembler §1E), independent gates, and statement transcription from filings (§6). Load the phase used.
- [data-schema.md](references/data-schema.md): model schema, continuous
  presentation, mapping evidence, statement/KPI layout, and formula semantics.
- [codex-routes.md](references/codex-routes.md): how this skill runs in Codex —
  set-up, workspace location, document routes, transcripts and data feeds in Codex,
  the `codex_workers.py` worker driver, visual inspection. Read at
  step 0; it replaces data-routes.md B0, B and D.
- [codex-save.md](references/codex-save.md): the program that puts a FocusAlpha result of any size
  into a file, checked, without printing it.
- [data-routes.md](references/data-routes.md): the network check and refusal
  rules (section A) and the data feeds as a check on the numbers (C).
  Its browser snippets (D) do not apply in Codex.
<!-- Disabled Fiscal.ai adapter. Do not load this reference in the FocusAlpha-only install.
- [fiscal-ai.md](references/fiscal-ai.md): optional vendor adapter; load only
  when the host exposes that capability.
-->
- [independent-audit.md](references/independent-audit.md): the audit before the final
  build: the standard audit (scripts plus a small reader set) and the full blind
  audit. Read at step 3B.
- `scripts/schedules.py`, `scripts/pictures.py`, `scripts/document_types.py`, `scripts/blank_recheck.py`: the top of
  each file holds its commands, file formats and rules.
- `references/required_items.json`: the standard items a model needs when the company
  prints them; `scripts/required_items.py` checks them.

## Binding principles

1. **One continuous row per line item, built for analysis.** Keep exact
   source captions, order, values, units, periods, and filing dates in raw
   evidence. In the workbook a line stays on ONE row across the window even
   when its definition changes (e.g. cost of sales now includes
   amortization): use the company's restated values where given, shade the
   periods still on the earlier definition, and explain the change in
   comments and on the Cover (`definition_changes`, data-schema.md L1).
   Start a new row only for a new business line, product line, segment or
   end market, a measure that changes kind (EBIT → EBITDA), or newly
   disclosed components of a total. No era blocks. Never invent a split,
   allocation, restatement, or comparison; a growth rate, Q4 = FY − 9M or any
   look-back formula across a change is computed on one definition or shown
   as "n.m." Source tracking stays exact: each definition keeps its own
   identity, and the identities of one line sit on one row (`metric_ids`).
2. **Whole schedules first, and in is the default.** Missing data comes in whole
   schedules (reserves by state, cost by component, the lease table), so before any
   sheet is designed `scripts/schedules.py list` lists every schedule the documents
   print, and each one gets ONE decision in `raw/schedule_decisions.json`: in, with
   its sheet, or out. An agent may leave a schedule or a recurring item out only when it is one event, guidance, a
   market statistic, held by a named row, or holds no company figure. "Not core" is
   the analyst's word alone: a doubtful schedule goes IN, on a supplementary sheet,
   marked `close_call`, and the delivery lists it so the analyst can have it removed. Never stop
   the build to ask. Series the company repeats qualify, annual, historical and
   discontinued ones too (sourcing.md §2); test each metric's cadence and first/last
   period against documents (shared-rules §5), then backfill. One-off events do not create KPI rows.
   Discovery reads the sentences that state numbers as well as tables (MD&A
   results discussion with its price, volume, mix and cost bridges, release
   highlights, call prepared remarks), and covers each quarter's call prepared
   remarks, the standing investor presentation, investor days and 10-K Items
   1–2. The company's own KPI table is never dropped silently, and the other
   quantities in a sentence or table the model uses are candidates too.
   Required statements, financial notes (including the revenue disaggregation
   and remaining performance obligation / backlog notes), segment disclosures,
   and material comparability bridges remain complete regardless of KPI
   recurrence.
3. **Capture in-scope evidence once.** On the first relevant source read, save
   eligible candidates and their observed values together. Review recurrence,
   identity, kind, unit, basis, and cadence before register admission. Plan
   documents around financial coverage and the recurring KPI history; the plan
   includes the prepared remarks of each quarter's call in the window, the
   current and previous standing investor presentation, and the latest and
   previous investor day (sourcing.md §3). Cache each planned document with its
   parsed text, then extract every table of every document once with
   `scripts/table_store.py build` and have every chart picture read with
   `scripts/pictures.py` (two readers; a chart then counts as a table): agents get rows with their periods, not
   documents, and never retype a number. An agent names each printed row once;
   `scripts/row_fill.py` fills the other periods from the documents and accepts a
   number without a reader only when a data feed shows the same one
   (research-and-verify.md §0). A feed is a check, never the cited source. Later
   collection fills unresolved accepted cells, named
   sections, the disclosure-inventory worklist and the grid-audit worklist.
   Independent verification applies the same scope and reuses unchanged
   reviewed evidence receipts. A row's applicable periods direct its research;
   they never remove a cell from the grid audit (principle 8).
4. **One authoritative home per observation.** Prefer the authoritative
   source within the same period and accounting perimeter, not simply the
   newest publication. Normalize currency amounts to reporting-currency
   millions once; keep operating units, ranges, and approximations faithful.
   Reported inputs, derived values, pro forma, and guidance stay identifiable.
5. **Deliver working statements before full-scope closure.** Prioritize IS,
   BS, CF and the perimeter decisions needed to interpret them. Use a `core`
   checkpoint as reviewed statement chunks become usable; add segments,
   notes and KPIs in `supporting` checkpoints. Unrelated identity questions,
   unfinished note/KPI work and N/D second reviews cannot block a first file.
   Checkpoints retain the master scope and disclose omitted/pending work;
   they cannot finalize. Financial errors stay visible and require repair.
   Verified N/D resolves evidence work but never becomes a numeric value.
6. **Validate changed work and the final file.** Tie-outs, independent source
   samples, source-to-row mappings, and real-engine formula checks remain
   required. Reuse unchanged source reviews by hash/scope; re-run affected
   checks after edits and bind final evidence to the delivered original file.
   The look belongs to `scripts/look.py` and `scripts/build_workbook.py`; edit JSON and rebuild.
   The layout gives each section a short `title` and a `basis` (unit and source) and marks the
   key totals (`"key": true`, at most six per section; data-schema.md). Cover, Charts, Guide Scorecard and
   Definition Changes are generated; `raw/cover_spec.json` chooses the key figures and charts (data-schema.md L8).
   Judge the saved workbook for a readable continuous main statement, clear
   hierarchy and subtotals, consistent units/formats, comparable growth and
   margin rows, and restrained styling. Put long source and basis explanations
   in supporting sheets, comments or collapsible notes (data-schema.md).
   Check rows stay inline under the subtotal they test but are grouped and
   collapsed; the visible summary in row 5 of each sheet and on the Cover
   shows pass/fail (an error value counts as a failure; tolerance follows the
   row's number format), and a failure is fixed, never hidden. On the
   filings-only path the face row carries the derived Q4 itself, so the face
   statement has no blank 4Q column.
7. **Each segment page is a complete financial view.** Its first section runs
   revenue → disclosed expenses → company-disclosed segment profit measures
   → matching margins, followed by other financial schedules and then recurring
   operating KPIs. Every segment profit measure shown in the summary also
   appears on that segment's page under its actual disclosed name and definition;
   EBITDA is not a default or a required substitute for another measure. Identify
   the definition, adjustments, perimeter and applicable periods, not just the
   caption. A measure whose definition or perimeter changes stays on its row
   with the change marked (L1); a measure that changes kind (operating profit
   → adjusted EBITDA) or a new business line gets its own row. Follow
   data-schema.md L7 for source homes, row order and exceptions.
8. **Every blank cell has a reason; completeness is measured on the grid.**
   The completeness denominator is the saved workbook's grid: every input row
   × every period column of the window. It is not the accepted register or its
   applicable periods, because the build chose those itself and a cell left out
   of them can never show as missing. `scripts/grid_audit.py` lists every blank
   and requires a reason in `raw/blank_cells.json` from a fixed list, with the
   documents checked (research-and-verify.md §5A). `scripts/auto_blanks.py` writes
   the reasons a script can prove first, so agents read only the open cells. Row-level reasons cover bulk
   cases such as an annual-only disclosure or years before a metric existed.
   Cells that match a typical miss need a cell-level check: a blank 4Q column,
   a blank fiscal year whose quarters are all filled, a gap inside a series,
   the year before a series starts or after it stops, and a cadence that other
   rows in the block carry. One metric is one row across venues and cadences:
   never split annual-report and deck values of the same metric into two
   half-filled rows. The 4Q column is always researched: the Q4 release or
   deck, FY − 9M for compatible additive flows, or the year-end value for a
   stock. A reason "before the first" or "after the last" disclosure needs one reader, so
   `scripts/blank_recheck.py` searches the documents again for those cells in every build
   and `finalize` refuses a place that nobody settled (research-and-verify.md §5R). The
   reasons appear in the workbook on the Blank Cell Audit sheet. A
   workbook with an unexplained or pending blank is never labelled final.
9. **Every recurring disclosed quantity has a row or a reason.** The grid audit
   cannot see a row that was never created. `scripts/disclosure_inventory.py`
   compares what the documents print with the model BY VALUE AND PERIOD: every
   table row, every sentence repeated in three or more periods with new numbers,
   and numbers in sentences next to a driver word (price, volume, mix, orders,
   backlog, ...) or a segment, product or end-market name. A row name that fits is
   not a match. Each open item is admitted as a new metric, mapped to the row that
   holds it, or excluded with a reason code and the evidence in
   `raw/candidate_decisions.json` (research-and-verify.md §1C). "Held in another
   schedule" must name the row. `scripts/required_items.py` checks about 36 standard
   items (dividends, share counts, repurchases, cash interest and taxes, liquidity,
   lease cost, ...) that the documents print. Run both BEFORE the blank-cell sweep.
   `scripts/schedules.py check` measures the finished model against the list of
   schedules, and RESULT.md and the delivery open with that sentence: how many schedules the company prints, how many
   the model holds, how many were left out. A
   year-to-date figure becomes a YTD-as-filed row with derived quarters, and a
   growth rate printed for the first window year goes on its own "as printed"
   row. A ratio printed for trailing twelve months gets its own row. `finalize`
   refuses a workbook with an unresolved recurring item, a missing standard item, a schedule that is
   neither in the model nor left out for an allowed reason, an unread picture, or a kind of document
   missing from the plan (`scripts/document_types.py`: decks, releases, calls, investor days, conference
   presentations, and every 8-K with item 7.01).
10. **Analysis sheets are formulas over the model, on the same grid.** Revenue
   Model (where $1 of revenue goes through the three statements; the recurring
   share by the company's own split), Cost Structure (each cost line as % of
   revenue and its growth), Unit Economics (revenue, AVERAGE cost and cash
   profit per unit — never "the cost of one unit") and Algorithm (EPS growth
   split into volume, price/mix, margin, non-operating, tax and share count in
   log points) are generated from `raw/analysis_spec.json` by
   `scripts/analysis_sheets.py` during assemble. They add no inputs and run
   over the same 11-year annual and quarterly window, so trends read across
   (data-schema.md L9). Guide History lists every full-year guide the company
   gave — initial, each raise, hold or cut, and the final actual — from
   company documents, on its own table (data-schema.md L10; research-and-verify §1D;
   shared-rules §9A). It runs after the first usable workbook and never blocks delivery:
   unfinished history is stated on the sheet's coverage line.
11. **Nothing that matters lives only in the conversation.** Conversations
   compact and cloud sessions end. State goes to `raw/STATE.md` after every
   chunk, the analyst's answers to `raw/decisions.md` verbatim
   (`model_pipeline.py decide`), and the first command after a compaction or in
   a new session is `model_pipeline.py resume`. In Codex the workspace is already
   on the local disk in the company folder; `session_pack.py` is only for moving
   a workspace to another computer or to a Claude session (execution.md,
   Compaction and session loss; codex-routes.md). Keep the main conversation small
   so a run finishes before it compacts: no documents, vendor data or workbook
   pictures in it, worker briefs written by `tools/make_brief.py`, one-line
   receipts and the status screen between steps (coordinator.md). `tools/` holds
   these session and audit helpers; they are not build scripts and do not change
   any build's fingerprint.

## Execution

**Resume first.** On an existing company, or after any compaction, run
`model_pipeline.py resume WORKSPACE` before anything else (restore the
workspace from the company folder or a checkpoint zip first if this session
does not have it).

**0. Lock scope and preflight.** Record issuer/security, fiscal calendar,
cutoff, requested periods, source boundary, and output path in `raw/STATE.md`.
Build `raw/document_plan.json` by statement-period need and bounded recurring
KPI discovery/backfill needs, not by successful downloads or every available
document. For spin-offs automatically inspect Form 10 /
10-A, S-1 and amendments, their actual financial exhibits/information
statements, and the parent's historical segment disclosures. Separate parent
segment, combined/carve-out, pro forma standalone, and post-spin standalone
perimeters. Put pre-spin history on the same continuous rows, marked with its
basis ("carve-out basis", "parent segment basis"); no era blocks. Parent segment revenue/profit can extend operating
history without supplying an otherwise undisclosed pre-spin BS or CF.
Run bounded Python/builder/LibreOffice subprocess preflight before large
research. Do not call Excel or CUA/GUI tools before the first saved workbook;
a failed engine check becomes a disclosed limitation, not a GUI fallback loop.
Missing FocusAlpha or one failed auth retry activates the filings-only path.
Run the network check once (`fetch_free.py check`, data-routes.md A) and choose
each document's route from codex-routes.md §3. When the shell is blocked, never
download from it or retry; tell the analyst once which Codex sandbox setting
opens it (codex-routes.md §1) and continue with files on the computer, MCP
routes and documents the analyst saves into `WORKSPACE/docs/`. When
a site refuses the script (`SITE REFUSED`), never change headers to get past it;
take the SEC copy or another route.
Then, before any research, fetch the call transcripts from FocusAlpha and save the data feeds with
`scripts/feeds.py` (codex-routes.md §3A, data-routes.md C). When a feed refuses
(exit 4, for example "credits used up"), tell the analyst at once which calls may be
missing. FocusAlpha is the only vendor data source in this install. Company filings and IR documents remain
the underlying sources.
Use the progress/checkpoint commands in execution.md: review delivery progress
at 30 minutes and escalate a missing first usable file at 60 minutes by default.
These configurable operator checkpoints are not delivery-time guarantees.

**1. Cache and research.** Archive source bytes and immutable vendor responses.
Use bounded document sets with in-scope candidate-plus-observation output,
source hashes and locators. Authoritative filings control statement detail;
vendors accelerate transcription. Give statements and necessary comparability
work first claim on agent capacity. Admit completed reviewed source chunks
without waiting for a parent batch or a global alias inventory; unrelated
pending identities stay isolated. Schedule notes, bridges and recurring KPI
work behind the first-file path, using spare capacity in parallel. Record the
accepted KPI list and justified periods before its backfill. The host performs
source discovery and semantic research; the pipeline does not research a
company automatically. Cache every planned document with `--parsed` text, run
`table_store.py build`, and settle every document in which it finds no table
(`image_pages` or `no_table_reason`) before research starts. Save the SEC filing list first
(`fetch_free.py filings`, to `raw/filings.json`). Run `document_types.py`: a missing deck, call or conference
presentation is fetched now, not found missing at the end. Start the picture readers (template 0P), then
`schedules.py list` and the schedule decisions (template 0S); no segment, note or KPI sheet is designed
before `schedules.py check --stage plan` passes (the three statements need not wait). Then fill the rows
(research-and-verify.md §0): one or two agents choose the printed rows (template 0A; `row_fill.py choose
--schedule` takes a whole schedule),
`row_fill.py run` follows them through all documents, one reader per review page decides
what the feeds did not confirm (template 0B), and the research agents get only the lines
and periods still open. Put
the segment, product-line, technology and end-market names in
`raw/inventory_keywords.json`, run `disclosure_inventory.py` after discovery,
and decide each item in `raw/candidate_worklist.md` before the KPI backfill.
Update durable progress after each completed chunk.

**2. Normalize and assemble.** Review identity before admitting observations.
Select compatible source versions, preserve rejected/ambiguous candidates,
then join accepted records by identity and period. Build analytical rows and
reviewed source mappings, period bounds, explicit gaps, segment reconciliations,
and note coverage. Derive additive standalone flows only from compatible
inputs, with each operand's source and date; never difference EPS, shares,
ratios, or balance-sheet stocks. Write `raw/analysis_spec.json` (unit KPI,
revenue, cost lines with signs, CFO, capex, EPS, shares — data-schema.md L9) and `raw/cover_spec.json`
(key figures and charts, L8) once the statement rows exist; assemble then adds the analysis sheets and the front page. Run `model_pipeline.py checkpoint` for each
usable phase without waiting for full-scope coverage; preserve the master
register, observations and remaining work. Continue all accepted scope.

**3. Complete the rows, then the grid, then verify.** On the supporting
checkpoint or the first build, run the table check and the standard items
(research-and-verify.md §1C) and add every missing row. Then run `auto_blanks.py`,
build, and work what is left of `raw/blank_worklist.json` with the period sweep in
research-and-verify.md §5A, starting with the places in `raw/blank_pointers.json`. One agent per period's document set reads each
document once against every blank row for that period, records values as
observations or blanks as reasons, and lists table rows and sentence
quantities in those documents that have no model row. A second, independent
reader confirms inside-series not-disclosed cells. Rebuild and re-run the
audit until it shows no unexplained cell, and re-run the disclosure inventory
until no recurring item is unresolved; run the sweep off the core delivery path and reuse receipts
for unchanged sources and exact scopes. Stable source-value reviews may run
beside assembly; bind them to the final saved identities afterward. Run
completeness, mapped presentation,
independent KPI parity, and source samples as described in
research-and-verify.md. Fix real financial, identity, or mapping errors before
final delivery. Use `coverage_check.py raw/ --policy evidence_complete` for
this workflow: report numeric fill and evidence resolution separately. The
legacy numeric-target policy is available for compatibility, not the sole
acceptance rule for a sparse but fully evidenced model.

**3B. Audit (fresh agents; stage 3 of the same chat).** Steps 3 and 4 test the
model against its own document plan, and scripts cannot read pictures or judge a
reason. Before the final build, run the STANDARD audit of
references/independent-audit.md: the scripts over every table and repeated sentence;
a fresh census of the company's documents; about six to eight readers for picture
pages, call remarks, exclusions, 120 random blanks, 25 random values and 60 numbers
that the script accepted without a reader.
Run the FULL blind audit when Chenyu says the model will feed a buy decision or asks for
it, when the random sample fails (three or more blanks with a printed value, or one wrong
value), or when a light audit finds a gap in an older period; run it LIGHT on an update: the
new periods, every cell marked not disclosed in any period, and the latest release's
KPI list against the model. **Both belong to the separate skill `audit-company-model`:** start it
when it is installed, best in a new chat, then put its findings in with
`tools/audit_fill.py` (independent-audit.md, step A5). When it is not installed, follow the
full and light modes in independent-audit.md. Record the mode and the reason in `raw/STATE.md`; the
audit's files go under `raw/audit_<date>/` so checkpoints carry them. First check
whether the delivered workbook was edited after the build
(`tools/audit_tools.py delivered`); if it was, ask before filling. The grid, the
census comparison, the value comparison and the double entry are run with the
scripts in `tools/` (audit_grid, audit_tools, audit_match, audit_sample, audit_fill), never with code written
during the run. A light audit of one quarter cost about 2.4 million agent tokens on
its first real run; a full audit several times that. Fill accepted values
through the pipeline, never by hand. At most three fill-and-rebuild rounds; anything
still unmatched after that is listed as open, never passed.

**4. Final build and delivery.** Run `tools/model_warnings.py WORKSPACE` after the
final build: it lists the same typed series on two rows (one should usually be a
link), point-in-time rows whose fiscal-year and fourth-quarter columns of the
same date differ (the row note must say which basis each column uses), and guide
actuals whose sign is opposite to every guide. Read `RESULT.md` of the final build: it
names every check and what is open. Warnings
never fail a build; fix or explain each one. Run `verify_model.py`, saved workbook fidelity,
real-engine recalculation/error scan, populated reconciliation checks, and
focused visual inspection on the final original workbook, and the grid audit:
pass for a complete delivery, limited only when every remaining blank is
inaccessible evidence or a not-disclosed cell whose second reading rests on
declared reviewer names (shared-rules §7). `finalize` refuses any unexplained
or pending blank, any recurring disclosed quantity without a row or a decision
(the disclosure inventory must pass in both modes), a schedule missing from the model or
left out for a reason that is not allowed, a chart picture nobody read, a kind of document missing from the plan, a
number the documents print for a cell one reader called before the first or after the last disclosure, a
standard item the documents print and no row holds, an open question of an assembler, and any blocked check
(`draft_blocked`: unfinished work such as an outstanding required document) —
a limited delivery is only for evidence that stayed inaccessible.
The Cover never calls the model final: the workbook hash is bound at
`finalize`, so the file cannot carry that result. The audit's summary line
sits on the Blank Cell Audit sheet; delivery status lives in `delivery.json`
and in the delivery message. Preserve the immutable source layer and audit receipts. Deliver
the path with the schedules sentence of RESULT.md first ("Schedules the company prints in two or more periods: ..."),
covered periods/perimeters, numeric fill over the whole grid, documents that could not be obtained,
resolved N/D, inaccessible limits, and open issues, the list
`raw/exclusions_for_analyst.md` (what was left out, and the close calls that are in), plus the audit's mode, its
before-and-after counts, the result of the random sample, the numbers a script accepted, the data feeds that refused, the gaps it found by cause, and the close calls waiting for
Chenyu, the model warnings and how each was handled, and the number of compactions and
handovers (`tools/session_status.py status`). If evidence is inaccessible after bounded recovery,
finish all unaffected work and present the concrete limited workbook for user
acceptance. If an engineering defect remains, report it as such; do not
relabel it N/D. Apply the bounded stopping rules in shared-rules §8 and
execution.md. Never restart full research solely because a context compacted.
