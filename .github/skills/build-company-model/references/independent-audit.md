# Independent audit (step 3B)

Read this at step 3B, after the grid is complete and before the final build. When a separate
audit skill (`audit-company-model`) is listed in the session, use it for the full and the light
audit; the standard audit below stays here.

**In Codex:** every agent in this file is a `codex_workers.py` worker with its own brief
(codex-routes.md section 5, wave 6). Where this file says "subagent", read "worker"; use FocusAlpha only when it is configured as an MCP server in
Codex (codex-routes.md section 4). The workspace is on the local disk, so the checkpoint
rule below matters only when a workspace is moved with `session_pack.py`.

## Why this step exists

Steps 3 and 4 check the model against its own document plan and its own list of
accepted metrics. The grid audit tests blanks only in rows the build created, and only
against documents it planned. The disclosure inventory compares every table row and
repeated sentence, but it cannot read pictures or judge whether an exclusion is right. So
four kinds of gap pass every earlier check:

1. Documents never planned. A deck, supplement, investor day, older 10-K or Q4 call
   that was never in the plan cannot produce a value or a candidate.
2. Quantities the inventory did not flag. A chart or table filed as a picture, a number in a
   sentence the company worded differently each time, or a value matched to the wrong row by
   coincidence.
3. Wrong blank reasons. The scripts check that a reason has the required form. They do
   not check that it is true.
4. Wrong exclusions. An `excluded` decision with a weak note removes a metric for good.

Chenyu found these gaps by hand after delivered builds (Sep and Dec 2026). This audit
works blind first and compares second. The agents that read documents never see the
workbook, the registers, the blank reasons or the candidate decisions. A script then
compares their records with the workbook by value and period, not by label.

## Mode

| Mode | When | Scope |
|---|---|---|
| Standard | Every first build and rebuild, unless a full audit is called for | Scripts over every table and repeated sentence of every document; readers for pictures, call remarks, the exclusions and a random sample (section "Standard audit" below) |
| Full | Chenyu says the model will feed a buy decision or asks for a full audit; the standard audit's sample fails; or a light audit found a gap in an older period | Every period in the window |
| Light | An update of an existing delivered model (a new quarter or year) | The new periods in full, plus the comparative columns of the new documents; every cell marked not disclosed, in every period; and the latest release's KPI list checked against the model (section "Light mode" below) |

Until v1.4.2 the full audit was the default for a first build. It cost a large part of the
run, and the script now finds most of what its readers found: on Martin Marietta's first
delivered model (26 Nov 2026) the table check lists as open 95% of the cells that the 15 Dec
text audit filled later (2,241 of 2,354), in 20 seconds. It cannot read pictures: of the cells
filled by v3, which also read charts and decks, it lists 80%. So the standard audit gives
the pictures, the remarks and a random sample to readers.

Record the mode and the reason in `raw/STATE.md` before step 1. A light audit that
finds any FILLABLE or MISMATCH record for a period that is not new stops, records the
reason, and continues as a full audit. A value found for an older cell marked not
disclosed (A4b or A4c) is such a gap.

Cost (first real run, MLM, Dec 2026): a light audit of one quarter used about 2.4 million
agent tokens and 45 minutes (1 census agent, 4 extraction agents, 3 triage agents). A full
audit of an 11-year window costs several times that. Say so to Chenyu before a full audit
that he did not ask for.

### Standard audit

1. **Scripts first.** On the latest build: `disclosure_inventory.py` and `required_items.py` pass
   (every open item added or decided), `auto_blanks.py` has run, `RESULT.md` shows no failing or
   blocked check apart from what this audit will close. If they do not pass, that work comes
   first: a reader's time is wasted on a gap a script has already listed.
2. **Was the workbook edited after the build?** Step A0, point 0.
3. **Census (one agent, step A1).** Every company document that exists for the window, without
   the build's plan; then `audit_tools.py census`. Missing documents are cached, added to the
   table store and checked by the scripts before the readers start.
4. **Readers, about six to eight agents in one wave, fresh, each with frozen inputs:**
   - *Pictures (2 to 3):* every page listed in `image_pages`, and every deck or investor-day
     document in which the store found few tables for its length. They record every number of a
     chart or picture in the extraction schema (step A2).
   - *Call remarks and text (1 to 2):* the prepared remarks of the latest four calls, and MD&A,
     Items 1 and 2 of the latest 10-K: numbers in sentences that are not in the model
     (extraction schema). The scripts find a sentence only when it repeats.
   - *Exclusions (1):* `raw/exclusions_for_analyst.md` and a sample of 40 other `excluded` and
     `in_model` decisions: is the reason true, does the named row hold the number?
   - *Random sample (2):* `python3 tools/audit_sample.py draw WORKSPACE RUN AUDIT_DIR` draws 120
     blank cells, 25 filled cells and, when row_fill.py was used, 60 numbers it accepted because a data feed
     agreed. The readers search the documents for each blank under the
     row's name and other wordings, and check each value against its source. They write
     `verdicts_<agent>.json`.
5. **Decide.** `python3 tools/audit_sample.py result AUDIT_DIR`. Three or more blanks with a
   printed value, or one wrong value, means the full audit runs. Two or more wrong numbers among the
   60 accepted ones (exit 4) mean that the feeds are not a good enough check for this company: set
   `"accept": false` in every file of `raw/row_choices/`, run `row_fill.py run` again and have a reader decide every
   number. One wrong accepted number is corrected and named in the report. (Test on finished models: a
   sample of 120 would have called the full audit for Martin Marietta's first delivered model
   with a probability of 99%: 7.8% of its blanks were filled later. For the Vulcan draft, where
   0.4% were filled later, it would have done so in 1% of draws.)
6. **Match and fill.** The readers' records go through steps A3 to A5 as usual (value match,
   triage, double entry, fill through the pipeline), then step A6 with 15 values and step A7.

The report says "standard audit" and gives the sample's counts, not "every blank was read".

### Light mode

Chenyu's rule for quarterly updates (20 Dec 2026): the light audit checks the new
quarter's column, every cell marked not disclosed, and the KPI list against the latest
release. So a light audit runs the steps below with this scope:

- **A1 census.** In full for the new periods. For each older period that has a cell
  marked not disclosed, list only the documents needed to re-check those cells: that
  period's report, release, deck and supplement, and the next report (its comparative
  column); for a 4Q cell, the 10-K and the Q4 release.
- **A2 extraction.** The new periods' document sets in full.
- **A4a KPI list.** Every metric in the latest release's KPI or key-metrics tables and
  highlights, and every operating metric in the latest call's prepared remarks, gets a
  decision (`in_model`, `admit` or `exclude` with evidence). The scope rules and the
  close-call rule apply as usual.
- **A4b and A4c.** Every cell marked not disclosed at cell level (`not_disclosed`), in every
  period of the window, not only the new ones. Cells covered by a row-level reason are
  checked two ways: in the new periods, every blank whose reason is `after_last_disclosure`
  or `cadence_not_disclosed` is checked against the new documents for that row's measure;
  in older periods the reason itself is re-tested through A4d. (First real run, MLM, Dec
  2026: the build had explained its quarterly blanks only with row-level reasons, 798
  `cadence_not_disclosed`, 123 `before_first_disclosure` and 84 `after_last_disclosure`,
  and no cell-level ones, so a second reader alone had nothing to check.)
- **A6 spot check.** 15 values at random instead of 25.

## Roles and context protection

- You (the build coordinator) dispatch agents, run scripts and settle disputes. You do
  not extract figures yourself. You read a source document only to settle a
  disagreement between two agents.
- Census, extraction, triage, sweep, second-reader and spot-check agents are fresh
  subagents. Census agents get only the company, the ticker, the periods in scope and
  their brief: never the build's document plan or any other build file, because the
  census exists to find the documents the plan missed. Extraction agents get only
  their documents from the census and their brief.
- Every agent writes its full output to a file under `AUDIT_DIR` and returns one
  receipt line: `file: <path> | items: <n> | docs opened: <n> | docs failed: <list or
  none> | caveats: <one line>`. Never paste agent output or document text into the
  conversation; read agent files through scripts.
- Give each agent at most about six documents.
- **Frozen inputs.** Before dispatching an agent, freeze its input files with
  `python3 tools/audit_tools.py freeze AUDIT_DIR <step> <agent> <files>`; the brief points
  the agent at `AUDIT_DIR/<step>/input_<agent>/` only. Never rewrite a file an agent is
  reading: when the matcher or a list changes, dispatch a new agent on new frozen copies.
  Run `audit_tools.py verify-frozen AUDIT_DIR <agent>` before using its result. (First real
  run: a triage agent read match files that were overwritten under it while the matcher
  was being tuned; it triaged records that no longer matched the files on disk.)
- Write each agent's brief with `tools/make_brief.py write ... --reference
  independent-audit.md --template "Step A2"` (or the step it runs), so the brief holds this
  file's text word for word (coordinator.md).
- `AUDIT_DIR = WORKSPACE/raw/audit_<YYYY-MM-DD>/`. It must sit under `raw/`: both
  cloud-session routes carry `raw/` (the mirror to the company folder and
  `session_pack.py pack` with its default paths), and neither carries a folder
  elsewhere in the workspace. Save any document an agent downloads under
  `AUDIT_DIR/cache/`; checkpoints leave cache folders out unless `--include-docs` is
  given, as with the build's own documents. Update `AUDIT_DIR/STATE.md` after every
  completed step. After a compaction or a restore, read it first, do not re-dispatch
  an agent whose output file exists, and never rebuild values from memory.
- If no subagent tool is available, say so in the delivery message and mark the audit
  `not run: no independent agents`. Never run the extraction yourself and call it
  independent.

## Fixed rules for every agent

Sources
- Company documents are the authority: 10-K, 10-Q, 20-F, 6-K, annual and interim
  reports, 8-K exhibits, earnings releases, decks, supplements and IR data workbooks,
  call transcripts, investor day and capital markets day materials, monthly or traffic
  releases, and Form 10 / S-1 for pre-spin history.
- To find documents and values quickly, use FocusAlpha when it is configured. It is a lead
  or a second check for this skill. A vendor value is a pointer: every value written into the model
  cites the company document with a locator. When they disagree, the company document
  wins and the difference is recorded.
- If the shell cannot reach a site, do not retry it with another command. Use a
  connector or the browser route (data-routes.md), or list the document as
  inaccessible.

Scope (the same as sourcing.md)
- Statements, balance-sheet note detail, segment disclosures and the company's
  non-GAAP reconciliations: complete, whether or not they recur.
- Core operating metrics: in scope when the company identifies them as important
  operating measures or uses them to explain performance, scale, growth drivers or
  efficiency, and discloses them in more than one period or in a table with
  comparative columns. Annual-only series and discontinued series qualify.
- Out of scope: one-off event numbers, market-size statistics, promotional figures,
  numbers given for one period only.
- Actuals stay separate from guidance, targets and illustrative figures.
- One metric is one row across venues and cadences.

Values
- Record values exactly as disclosed, in the document's unit and precision.
- A missing value is never written as a number: not zero, not an estimate.
- Derive only additive flows from compatible inputs (Q4 = FY - 9M and similar). Never
  derive balances, EPS, share counts or ratios by subtraction.

## Step A0: snapshot (you)

0. **Was the workbook edited after the build?** Run `python3 tools/audit_tools.py delivered
   WORKSPACE <delivered workbook>`. EDITED means the workbook differs from the file the
   workspace built, so `model_pipeline.py build` would drop those edits (first real run:
   MLM v4 was v3 edited by hand, rows moved by two, and the newest workspace was v3). Audit
   the delivered workbook as usual, but stop before step A5 and ask Chenyu: (a) move the
   hand edits into the workspace (observations, register, decisions) and rebuild, or
   (b) fill a copy of the delivered workbook, with a change log of every cell written.
   Record the answer in `raw/decisions.md` and STATE.md.
1. Copy, without editing, into `AUDIT_DIR/build_snapshot/`: `document_plan.json`,
   `metric_register.json`, `kpi_register.json`, `kpi_coverage.json`, `blank_cells.json`,
   `blank_cells/`, `candidate_decisions.json`, `disclosure_inventory.json`,
   `workbook_cell_map.json`, `decisions.md`.
2. Run `python3 tools/audit_grid.py <delivered workbook> AUDIT_DIR`. It writes `grid.csv`
   (one line per row and period column: sheet, row, label, section, row type, period,
   value, comment) from a recalculated copy, and `grid_summary.md` (per sheet: rows, input
   cells, blank input cells), the "before" picture. A formula cell that is blank or an
   error counts as blank. Without a spreadsheet engine it says LIMITATION: then formula
   values are missing and the comparison must not be called complete.

## Step A1: document census (agents)

Goal: every company document that could hold in-scope data for each period in scope,
listed without using the build's plan.

- Full: one agent per block of about three fiscal years, plus one for the quarters.
  Light: one agent for the new periods.
- For each period: the annual or interim report, the earnings release and its tables,
  the deck, any supplement or IR data workbook, the call transcript, any investor day
  or capital markets day that year, monthly or traffic releases, and for spin-offs the
  Form 10 / S-1 and amendments. For each document: title, date, period, URL, how it was
  found, and whether it opened.
- Output: `AUDIT_DIR/census/<agent>.jsonl`.

Then run `python3 tools/audit_tools.py census AUDIT_DIR AUDIT_DIR/build_snapshot/document_plan.json
AUDIT_DIR/census/*.jsonl`. It writes `missing_docs.md`: every document that exists but was
not in the plan, by type and period. It compares by document type and period (and date),
with the URL only as a tie-breaker: one document often has several URLs (first real run:
the plan stored the IR events page, the census the transcript, and the call showed as
missing although it had been read).

## Step A2: blind extraction (agents, in waves of six to eight)

One period's document set per agent. Quarters: that quarter's 10-Q, release, deck,
supplement and call. Years: the 10-K or annual report, the Q4 release, deck,
supplement and call, and that year's investor day. Split a set larger than six
documents by document type, never by metric.

Brief for each extraction agent (fill the angle-bracket slots):

> You are extracting disclosed figures for <COMPANY> (<TICKER>). Read each of these
> documents once: <doc_id, title, date, URL for each>. Do not open any other document,
> and do not look at any spreadsheet model of this company.
>
> Read these sections in full: the primary financial statements; the notes that break
> down balance-sheet lines (goodwill and its rollforward, intangibles by class,
> property and equipment, debt by instrument, inventories, leases, accrued and other
> liabilities, other assets, deferred taxes, equity and AOCI); the segment note; the
> revenue disaggregation note; the remaining performance obligation or backlog note;
> MD&A (results, key metrics, segments, liquidity); 10-K Items 1 and 2; every table and
> highlight bullet in the earnings release, including non-GAAP reconciliations; every
> deck slide that shows numbers, including charts (read the data labels; a chart
> without readable labels is recorded as a chart without values, with its locator);
> the supplement or data workbook in full; the call's prepared remarks in full, and
> the Q&A only where management states a figure.
>
> Skip risk factors, legal proceedings, executive pay, exhibit lists and
> forward-looking-statement boilerplate.
>
> For every number in those sections, in a table or a sentence, write one JSON line to
> <AUDIT_DIR>/extract/<agent>.jsonl with: doc_id, section, locator (page, table title,
> slide or paragraph), caption (the exact words naming the figure, including row label
> and column header), scope (company, segment, product line, end market or geography
> as printed), period_printed, period (FY2025, 3Q25, 9M25, Dec-2025, or 2025-12-31),
> period_length (3M, 6M, 9M, 12M, month, point-in-time), value_printed (as printed,
> including "approximately", "over", "~"), value (numeric), unit (as printed), kind
> (actual, guidance, target, illustrative, prior-year comparative), form (table,
> sentence, chart, bullet), group_id (the same id for all figures from one table or
> one sentence), restated (true if the document says restated or recast).
>
> Record every column of a table, including comparative periods. Record every quantity
> in a sentence, not only the first. Record growth rates, mix percentages, bridge items
> (price, volume, mix, FX, acquisitions, productivity, inflation) and margins exactly
> as printed. Never calculate, convert, round or interpret a figure. Never skip a number
> because it looks unimportant; the coordinator decides scope. A document that does not
> open is recorded as failed, never as "no data".
>
> Then write <AUDIT_DIR>/extract/<agent>.md listing each document, the sections you
> read, and any section you could not read. Your final message is the receipt line.

In parallel, pull the tagged XBRL facts for each 10-K and 10-Q in scope into
`extract/xbrl.jsonl` in the same schema (form: "xbrl"), when reachable. This catches
note detail that agents skim past. If it is not reachable, record that in STATE.md.

## Step A3: compare by value (script)

Run `python3 tools/audit_match.py AUDIT_DIR [--new-periods 3Q26] [--fy-end-month 12]`
(light mode: the new periods; a company whose fiscal year does not end in December: its
last month). Never write a new matcher during a run. Its rules come from the first real
run, where each one fixed an observed false match: a printed dash or a number in words is
NIL; round numbers do not count as distinctive; a percentage matches only a percent-like
row or one with label support; per-share and per-unit figures are never rescaled; a value
under 100 needs label support; label similarity is Jaccard on word stems, never on
characters. tests/test_audit_match.py holds those cases. Classes beyond the four below:
WEAK (value found but small or round, without label support: may be a coincidence),
OUT_OF_GRID (9M, 6M, a month), NOT_ACTUAL, NO_VALUE, NIL.

For each extracted `actual` record in scope:

1. **MATCHED**: the workbook column for that period holds a cell equal to the value,
   allowing for scale (thousands, millions, billions), the printed precision and sign
   convention. Percentages match within the printed precision.
2. **FILLABLE**: no value match, but caption and scope match a row label or a register
   alias, and that row's cell is blank.
3. **MISMATCH**: the matched row holds a different value for the period. Note whether
   either side is marked restated.
4. **UNMODELED**: none of the above.

Then: every blank input cell in grid.csv is HAS_SOURCE when a FILLABLE record points
to it, otherwise NO_SOURCE_FOUND. Group UNMODELED records into families by normalized
caption and scope; a family in two or more periods, or in a table with comparative
columns, is RECURRING_UNMODELED.

It writes `match_summary.md` (counts), one `m_<class>.jsonl` per class,
`unmodeled_families.jsonl`, `blank_no_source.jsonl` and `sample_check.md`.

FILLABLE is cautious: the caption must share most of its words with the row label and
section, so a blank cell that a document fills often shows up as WEAK or not at all (first
real run: 0 FILLABLE; the four fillable cells were found by triage). That is why A4b
re-reads the blanks and the weak matches are reviewed.

Before trusting the matcher, a fresh agent marks each of the 20 records in
`sample_check.md` SAME or WRONG (small numbers and percentages can match by
coincidence). If more than one in 20 is wrong, record the pattern, fix the matcher with a
new test case after the run (never during it), and treat the run's MATCHED records as
WEAK. Keep this check on every run: a new company can bring a new kind of coincidence.

## Step A4: triage (agents)

Triage verdicts are provisional. An `admit`, or a verdict that a figure is not in the model,
made from the extraction records alone rests on one agent's transcription; it is confirmed
by the double entry in A5 before anything is written (first real run: 116 measures were
marked not in the model without reopening the 10-Q).

- **Weak matches.** The script settles a caption that has figures in several periods (one row in
  most periods = same measure; another row each time = coincidence). One agent checks each line of
  `weak_families.jsonl` that is left against the row it matched: same measure (then it is MATCHED)
  or a coincidence (then its caption joins the unmodeled families).
- **A4a. Unmodeled families.** One agent per sheet group (statements and notes; each
  segment; company KPIs). Each family gets one decision in
  `AUDIT_DIR/triage/<agent>.jsonl`: `in_model` (name the row and the difference in
  form), `admit` (label, sheet, section, position, unit, cadence, first and last period
  disclosed), or `exclude` (one_off, guidance, market_statistic, duplicate or
  boilerplate, with evidence). "Not core" is not an agent's reason: admit the family and mark it a close call. A condensed line equal to the sum of model rows is
  `in_model`, naming the rows (a release's "intangible assets, net" = goodwill + other
  intangibles). The matcher does not test sums: tried on the first run, two-row sums
  matched by coincidence far more often than not.
- **Close calls.** An exclusion is a close call when the figure comes from the
  company's own KPI or key-metrics table, sits beside a figure the model already holds
  (same table or sentence), or appears in the prepared remarks every quarter. Close
  calls are not excluded. Admit them, fill them, and mark them "close call, admitted
  pending Chenyu's decision" in `candidate_decisions.json` and in the delivery message.
  A row is easy to remove later; a metric left out is the gap Chenyu keeps finding.
- **A4b. Blanks with no source.** One agent per one or two periods re-reads that
  period's documents plus the next report's comparative column (and, for a 4Q cell,
  the 10-K and Q4 release), under the row's label, aliases and other wordings. Each
  cell gets: a value with locator, `in_other_row`, a possible Q4 derivation, or
  `not_disclosed` with the documents checked.
- **A4c. Second reader.** A different agent, which has not seen A4b's output, checks
  every `not_disclosed` against the same documents plus one more venue. A cell stays
  not disclosed only when both agree; when they disagree, you read the source.
- **A4d. Challenge the build's reasons.** Every build reason whose cell is now
  FILLABLE is wrong; list it. For row-level reasons (annual-only, before the series
  started), one agent opens a named document of the other cadence or the boundary year
  and confirms. For every `excluded` decision, check that the note is evidence, not a
  phrase such as "not needed". Write `wrong_reasons.md`. When a reason type is wrong
  more than once, re-test every cell that uses it.
- **A4e. Mismatches.** One agent decides, for each, which value is authoritative (same
  perimeter, definition and basis) and the fix. Never change a number to pass a check.

## Step A5: fill through the pipeline

**When the findings come from the `audit-company-model` skill** (its `findings/` folder), start here:
1. `python3 tools/audit_fill.py AUDIT_DIR WORKSPACE` writes the confirmed values of `cells_to_fill.jsonl`
   as observations (unit, sign and size are checked against the row; two readers have already seen
   each value, so point 2 below is done for them). `raw/auditfill_todo.md` lists what it could not
   decide: documents to add to the plan (then run it again), units and signs to settle by hand,
   calculated values.
2. `missing_metrics.jsonl` holds the metrics without a row: treat them as admitted families (points 1
   to 3 below). A line with `close_call` true is added and marked "pending Chenyu's decision".
3. `wrong_values.jsonl`: open each place again and correct the observation.
4. `wrong_reasons.jsonl`: remove each reason from the blank-cell records and test every other cell of
   that row that has the same reason.
Then `merge`, `assemble` and `build`, and step A6 on the rebuilt workbook.

**When the findings come from the audit in this file:**

1. For every admitted family, one fill agent per sheet group collects the full history
   across the window from the census documents, in the extraction schema, to
   `AUDIT_DIR/fill/<agent>.jsonl`.
2. **Double entry.** Every value going into the workbook, and every verdict that a figure
   is not in the model, is captured twice from the source document: by an extraction or
   sweep agent and by a fill agent or second reader that does not see the first value.
   Compare with `python3 tools/audit_tools.py double-entry AUDIT_DIR <name> <first.jsonl>
   <second.jsonl>` (it pairs by sheet, row and period, or by document, locator, caption
   and period). When they disagree, a third agent re-reads the locator and you settle it.
3. Write accepted values as observations, register entries, candidate decisions and
   blank-cell reasons in the pipeline's formats, then `model_pipeline.py build`. The
   pipeline owns styling and layout; never hand-edit the rebuilt workbook. When step A0
   found the workbook EDITED and Chenyu chose (b), write the accepted values into a copy
   of the delivered workbook instead, and list every cell written (sheet, row, period,
   old value, new value, document and locator) in `AUDIT_DIR/change_log.md`.
4. Run the matcher again on the rebuilt workbook. Every FILLABLE record must now be
   MATCHED, and every MISMATCH resolved or listed as open. **At most three
   fill-and-rebuild rounds.** Anything still unmatched after the third is listed as
   open in the delivery message, with what blocks it. Never mark it resolved.

## Step A6: fresh spot check

A fresh agent that took no part in extraction or filling checks, against the source
documents: every new row's earliest and latest value, every value written into a cell
the build had marked not disclosed, and 25 other new values at random across sheets
(light mode: 15). It records sheet, row, period, workbook value, source value, locator,
and MATCH or MISMATCH. Any mismatch sends that agent's whole batch back for a re-check.
For every additive flow row, the four quarters must sum to the fiscal year within
rounding, unless the row carries a recorded reason.

Then go on to step 4 of SKILL.md (verify_model.py, recalculation, finalize), which
binds the final file's hash.

## Step A7: report

Write `AUDIT_DIR/report.md` and put its headline in the delivery message:

- Mode and why.
- Before and after, per sheet: input cells, blank cells, cells filled, rows added,
  values corrected.
- The three progress measures, separately: source review (documents read / documents
  in the census, inaccessible ones named); register completeness (recurring families
  found, and how many are in the model, admitted, close calls, or excluded with
  evidence); numeric fill (numeric cells / expected cells, with the denominator
  stated).
- **Where the build failed, counted by cause:** documents missing from the plan (by
  type), quantities the inventory did not flag (by form: sentence, chart, table,
  transcript), wrong blank reasons (by reason type), wrong exclusions, value
  mismatches, with a concrete example of each. This section is the input for fixing
  the skill; keep it even when every count is zero.
- Remaining blanks by reason, with both readers and the documents for every not
  disclosed.
- Close calls and open items for Chenyu, in one list.
- Source routes used (FocusAlpha tools, company documents).
