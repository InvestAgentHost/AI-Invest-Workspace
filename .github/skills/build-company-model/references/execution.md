# Execution and incremental updates

Use `scripts/model_pipeline.py` for new builds. It handles local caching,
reviewed observation admission, unit conversion, layout assembly and versioned
workbooks. The host still discovers sources, reads disclosures, decides
economic identities and supplies the reviewed layout. This is not a ticker-to-
complete-company automatic research service. Existing model.json files can
continue using the original builder/checker commands without migration.

## Runtime and commands

Use the host's supported Python with openpyxl. On Codex desktop, discover the
bundled runtime with `load_workspace_dependencies`; do not repeatedly install
dependencies when a working bundled runtime is already available.

```text
python3 scripts/model_pipeline.py preflight
python3 scripts/model_pipeline.py init WORKSPACE
python3 scripts/model_pipeline.py cache WORKSPACE --doc-id annual-2025 --file /path/to/filing.html --parsed /path/to/filing.txt
python3 scripts/model_pipeline.py progress WORKSPACE --phase core --blocker "Named current dependency"
python3 scripts/model_pipeline.py checkpoint WORKSPACE --layout /path/to/layout.json --phase core --reason "Reviewed statement chunk landed" --soffice /path/to/soffice
python3 scripts/model_pipeline.py checkpoint WORKSPACE --layout /path/to/layout.json --phase supporting --reason "Reviewed supporting schedules landed" --soffice /path/to/soffice
python3 scripts/model_pipeline.py merge WORKSPACE
python3 scripts/model_pipeline.py assemble WORKSPACE --layout /path/to/layout.json
python3 scripts/model_pipeline.py build WORKSPACE --soffice /path/to/soffice
python3 scripts/model_pipeline.py status WORKSPACE
python3 scripts/model_pipeline.py resume WORKSPACE      # FIRST command after a compaction or in a new session
python3 scripts/model_pipeline.py decide WORKSPACE --question "..." --answer "<the analyst's words>"
python3 scripts/analysis_sheets.py validate WORKSPACE/model.json WORKSPACE/raw/analysis_spec.json   # after assemble: needs the values
python3 scripts/front_page.py check WORKSPACE   # raw/cover_spec.json: key figures and charts of the Cover (data-schema.md L8)
python3 scripts/session_pack.py pack WORKSPACE WORKSPACE_checkpoint.zip   # to move a workspace to another computer
python3 scripts/session_pack.py unpack CHECKPOINT.zip WORKSPACE           # restore it (hashes verified)
python3 scripts/grid_audit.py WORKSPACE/outputs/RUN/model.xlsx --model WORKSPACE/outputs/RUN/model.json --reasons WORKSPACE/raw/blank_cells.json --reasons-dir WORKSPACE/raw/blank_cells --cell-map WORKSPACE/raw/workbook_cell_map.json --selected WORKSPACE/raw/selected_observations.json --plan WORKSPACE/raw/document_plan.json --register WORKSPACE/raw/metric_register.json --worklist WORKSPACE/raw/blank_worklist.json
python3 scripts/grid_audit.py ANY_DELIVERED_MODEL.xlsx   # workbook-only scan of an older delivery; cannot skip first-reported memo rows, so pass --model when available
python3 scripts/table_store.py build WORKSPACE   # once, after the documents are cached: every table row of every document, with its period
python3 scripts/table_store.py list|find|show|records WORKSPACE ...   # what agents use instead of opening documents
python3 scripts/document_types.py WORKSPACE --annual-from 2015 --quarters-from 2024 --latest 3Q26   # releases, decks, calls, reports, conference presentations and 8-Ks with item 7.01 not in the plan (needs raw/filings.json)
python3 scripts/doc_names.py WORKSPACE   # the name the workbook prints for each document; a plan entry's `reader_name` overrides it
python3 scripts/pictures.py list|fetch|sheets|packets|merge|check WORKSPACE   # chart pictures: two readers, then table rows (research-and-verify.md §0, 0P)
python3 scripts/schedules.py list|show|check WORKSPACE ...   # every schedule the documents print, one decision each, and the model measured against them (0S)
python3 scripts/feeds.py calls|transcript|sec|focusalpha|status WORKSPACE ...   # transcripts first, then the feeds that check the numbers (data-routes.md B0, C)
python3 scripts/store_results.py MODEL.xlsx   # results beside the formulas (build runs it)
python3 scripts/row_fill.py choose|run|apply|status|verify WORKSPACE ...   # name a printed row once; the script fills the other periods (research-and-verify.md §0)
python3 scripts/disclosure_inventory.py WORKSPACE --workbook WORKSPACE/outputs/RUN/model.xlsx --values WORKSPACE/outputs/RUN/model_values.json   # printed rows and repeated sentences without a row or decision
python3 scripts/required_items.py WORKSPACE --values WORKSPACE/outputs/RUN/model_values.json   # standard items the documents print and no row holds
python3 scripts/auto_blanks.py WORKSPACE WORKSPACE/outputs/RUN   # blank reasons a script can prove, and places to read first; then build again
python3 scripts/blank_recheck.py WORKSPACE WORKSPACE/outputs/RUN   # one-reader blanks the documents print a number for (build runs it; research-and-verify.md §5R)
python3 scripts/result_page.py WORKSPACE WORKSPACE/outputs/RUN   # RESULT.md: every check, its result, what is open (build writes it too)
python3 scripts/model_pipeline.py finalize WORKSPACE WORKSPACE/outputs/RUN --reviews /path/to/reviews.json --mode complete
```

`preflight` returns the Python, openpyxl availability and LibreOffice executable.
Use bounded subprocess checks; do not call Excel/CUA/GUI tools before the first
saved workbook. An unavailable engine is a disclosed limitation, not a reason
to start an uncontrolled UI fallback or postpone artifact creation.
`init` creates empty containers, never a fabricated source denominator.
`cache` requires an existing document-plan ID, stores immutable content-addressed
bytes plus a parsed text representation, and preserves the document's
review status. Pass `--parsed` with a text file (plain text, or HTML with its
tables) for every PDF or other binary source: the disclosure inventory reads
only text, and a reviewed document without readable text blocks `finalize`
unless the plan document records a `no_text_reason`. A source that is already
.txt, .htm/.html, .json or .csv is read directly. Download through the routes in data-routes.md (network check first). A changed/amended source gets a new document ID; an old ID cannot
be overwritten with new bytes. Cached does not mean reviewed. A completed
table/section can have its own plan ID, `parent_doc_id` and `reviewed_sections`,
sharing the original URL, source hash and cached bytes, with an exact locator.
Mark only that scoped entry reviewed while the parent remains outstanding.
Land its completed reviewed observation file atomically (shared-rules §3/§9).

`merge` and `assemble` fail without overwriting their previous accepted outputs
when an identity conflict or missing source home is detected. Source files and
agent records remain unchanged. Fix the specific record/decision and rerun.
An update does not require a new source search for unchanged history.
The first update of a model built before v1.7 is the exception for four checks: list and decide the schedules, read the pictures of the
documents already in the workspace, settle the kinds of documents, and settle the places `blank_recheck.py` finds. Old decisions with `not_core` or `not_operating` open again, because no
analyst made them. Tell the analyst first how many schedules and items that is (`schedules.py check`, `disclosure_inventory.py`); when only the
quarter is wanted now, deliver the quarter as a checkpoint and name the open list, never as final.
A model built before v1.8 gets the new look at its next build without any change to its layout: titles that hold their source are split by
rule, totals become key totals, the Cover takes its figures from `raw/analysis_spec.json`. When you touch the layout anyway, give the blocks a
`basis`, mark the key totals and write `raw/cover_spec.json`.

`build` runs bounded subprocesses and writes a new `outputs/RUN/` containing
`model.xlsx`, its model JSON, mechanical logs, `build_manifest.json` and
`model_values.json` — every row's evaluated value as a plain number, written by
`scripts/model_values.py` with the skill's own evaluator, with the hashes of
the model, workbook, analysis spec and cell map. Other skills (company-market-data,
company-deep-dive, earnings-review) read the model through this file, because
a workbook saved by openpyxl carries no calculated results (`build` therefore runs
`scripts/store_results.py`: LibreOffice calculates a copy and the results are written beside the
formulas, so previews on a phone or in iCloud show figures); `finalize` refuses
an edited export and records its hash in `delivery.json`. It
runs `grid_audit.py` on the saved workbook, inserts the Blank Cell Audit sheet
from `raw/blank_cells.json`, rebuilds, and writes `raw/blank_worklist.json`
for the period sweep (research-and-verify §5A). `blank_recheck.py` then searches the documents again for the
blanks one reader explained (§5R; settled in `raw/blank_recheck.json`). It then runs
`disclosure_inventory.py` on the saved workbook and the planned documents'
text, writes `outputs/RUN/disclosure_inventory.json` and
`raw/candidate_worklist.md` (research-and-verify §1C), and `required_items.py`
(standard items); `finalize` requires both to pass in both modes, and no open question in
`raw/open_questions.json`. The build ends by writing `outputs/RUN/RESULT.md`.
`raw/candidate_decisions.json`, `raw/schedule_decisions.json`, `raw/pictures.json`, `raw/blank_recheck.json`, `raw/filings.json`, `raw/kpi_admission.json`, `raw/open_questions.json` and
`raw/inventory_keywords.json` are evidence inputs: changing them reruns the
checks without rebuilding the workbook. `raw/blank_cells.json` is a
numerical-artifact input: changing it rebuilds, because the sheet changes. It
never overwrites a workbook the analyst may have edited. Unchanged input hashes,
engine and output bytes reuse the prior result. The model/artifact fingerprint
covers source observations, registry, semantic source-plan fields, layout and
code; changes require affected assembly/build work. The separate evidence
fingerprint includes the full document plan. Document-level `review_receipt`,
`review_receipts`, `reviewed_at` and `last_checked_at` are administrative fields:
changing only those refreshes evidence checks without rebuilding unchanged
numerical artifacts. Run `build` to refresh KPI/note evidence gates in
`outputs/RUN/evidence/<stamp>/` while reusing the same XLSX; `evidence_state.json`
points to the effective manifest. Until refreshed, `status` reports
`stale_evidence`. This requires current evidence evaluation, not source
re-reading. Status, required/resolution decisions, source bytes, values, units, periods, identities and basis remain meaningful dependencies.
A changed observation requires merge and assemble before a full build.

The CLI schedules fixed package scripts only; it does not execute arbitrary
commands from filings, attachments, source records or a task manifest.

## Compaction and session loss

Long builds compact the conversation, and a Claude cloud session's container
is not the analyst's computer: it can be gone when the next session starts.
So nothing that matters lives only in the conversation.

1. **State on disk.** `raw/STATE.md` (shared-rules §4) is updated after every
   completed chunk, before replying to the analyst.
2. **Decisions on disk.** Every answer or choice the analyst gives — window,
   peers, units, scope, a sign convention, a definition-change reading — is
   logged verbatim at once with `model_pipeline.py decide`. Never re-ask a
   question that `raw/decisions.md` already answers.
3. **Resume first.** After a compaction, or at the start of any session on an
   existing company, run `model_pipeline.py resume WORKSPACE` before anything
   else. It prints STATE.md, decisions.md, the document-plan counts, the build
   status and the next command. Do not redo finished steps whose outputs exist
   with matching hashes, do not re-dispatch agents whose output files exist,
   never rebuild values from memory.
4. **Small receipts.** Agents write full records to files and return one-line
   receipts; check them with `tools/make_brief.py check` and read the files only
   through scripts that print counts (coordinator.md).
4a. **A small main conversation.** The main session reads only the sections each
   step needs, never documents, vendor payloads or workbook pictures, and uses
   `tools/session_status.py status` between steps. After a compaction, run
   `resume`, then `tools/session_status.py compaction WORKSPACE` so the delivery
   message can report how many happened. A build runs in one chat; each stage
   ends with a stage save and the next stage starts at once (coordinator.md,
   "Stages and handovers").
5. **Usable checkpoints early** (the core checkpoint below).
6. **Moving a workspace.** In Codex the workspace lives on the analyst's own
   disk, so nothing is lost when a Codex session ends: start the next session
   with `resume`. Each `codex exec` worker (codex_workers.py) starts with no
   memory, so its brief must carry everything it needs, and its results go to
   files, never only to its reply. The rest of this point applies when the
   same workspace moves to a Claude cloud session or another computer:
   - when the device bridge to the analyst's computer is available, mirror
     `raw/` (records, state, decisions, plan, register), `outputs/` and the
     current workbook into the company folder, e.g.
     `<company folder>/model_<date>/`;
   - otherwise pack a checkpoint with `session_pack.py pack WORKSPACE
     <TICKER>_checkpoint_<date>.zip` (state, decisions, records, register,
     plan and outputs, with a SHA-256 manifest) and send it to the analyst as
     a file. Add `--include-docs` so the zip can CONTINUE the build: without
     the cached source documents a restored workspace can be read and
     resumed, but merge and build stop with "Cached document missing" until
     the documents are cached again. Leave them out only when the zip would
     be too large to send, and say so.
   At the start of a session on a company, look for an existing workspace in
   the company folder or a checkpoint zip the analyst attached, and restore it
   (`session_pack.py unpack` verifies every hash) before planning anything.
   Fingerprints and manifests use workspace-relative paths, so a workspace
   restored into another folder keeps its status; `resume` prints the run
   folder, the workbook and the next command.

## First file and operator checkpoints

`checkpoint WORKSPACE --layout LAYOUT --phase core|supporting --reason TEXT`
saves a versioned phase artifact without changing the master register,
observations, document plan or final-completion obligations. Supply the normal
reviewed layout; a core phase assembles usable statement work, and a supporting
phase adds available segment, note and recurring-KPI homes. Phase exclusions,
unresolved work and review limitations remain explicit. An unmapped future
KPI or unrelated pending review must not stop core statement assembly. Keep
necessary perimeter decisions and formula dependencies within the phase;
missing operands or financial errors are not waived.

At the core checkpoint, also check the layout before any grid sweep: run the
presentation gate for the latest annual and latest quarter columns
(research-and-verify.md §5, "Presentation") and give a fresh agent a short
visual preview of the income statement, balance sheet, cash flow and one
segment sheet (coordinator.md, "Visual review"). Fix what they find in the
layout first. A layout change after the grid is complete forces another sweep,
rebuild and review round (ASML, Dec 2026: two of the four final reviews failed
on layout after the data was complete).

Statuses are `working_checked` (phase mechanical checks passed; independent
review still pending), `working_limited` (such as unavailable recalculation),
and `working_issues` (known phase problems). None is final acceptance and no
checkpoint artifact can be promoted through `finalize`. Continue the normal
full-scope merge/assemble/build/finalize commands after remaining work lands.
Keep the last usable artifact available even if a later checkpoint fails.
A failed or timed-out generation is `working_issues`; partial bytes do not count
as output. A coherent snapshot retains its captured generation when other
research subsequently changes; changed retained source bytes still invalidate
its checks. Empty/unstarted KPI and note schedules remain explicitly pending.

The host runs `progress WORKSPACE [--phase PHASE --blocker TEXT
--review-minutes 30 --first-output-minutes 60]` after each completed source
chunk and at delivery reviews. It records durable execution status from the
actual artifacts and supplied blocker; it does not invent completed research.
Default thresholds call for a 30-minute progress review and escalation at
60 minutes without a usable saved file. Escalation means identify the precise
dependency, prioritize statement workers and attempt a usable core checkpoint,
or report a concrete technical blocker. Override thresholds explicitly for the
task. This is host-invoked monitoring, not a background daemon/wakeup or a
completion-time guarantee. Run useful independent work between checks.

## Accepted metric register

`raw/metric_register.json` is the unified admitted register. Keep unreviewed
candidates in separate research output, not this file. A stable identity is a
metric's economic definition and perimeter, not its venue or display caption.
For `scope: kpi`, apply sourcing.md §2 before admission: retain repeatedly
disclosed operating series with evidenced cadence, including annual and
discontinued history. Record recurrence evidence in `inclusion_basis` and
justified periods in `scope_basis`, then use that list for historical backfill.
The CLI checks accepted identities and periods; it cannot decide recurrence.
Required statement/note/segment rows and financial bridges retain their own
scope and do not depend on passing the KPI test.

Incidental or one-off context belongs in separate research notes when useful,
outside the accepted register and `raw/observations/*.jsonl`. Do not register
it as pending guidance or an event-period KPI: those records would create
coverage/assembly obligations. Capture a necessary financial bridge in its
supporting schedule with source evidence; it does not become a recurring KPI.

```json
{
  "metrics": [{
    "metric_id": "aero.revenue.actual.v1",
    "name": "Revenue",
    "aliases": ["Net sales"],
    "scope": "statement",
    "segment": "Aerospace",
    "kind": "actual",
    "measurement_type": "flow",
    "unit": "USD millions",
    "basis_id": "carveout-aero-v1",
    "definition": "Company-reported combined carve-out revenue",
    "scope_basis": "Annual statements disclose FY2024 and FY2025",
    "applicable_periods": ["FY2024", "FY2025"],
    "unit_conversions": {
      "USD": {"factor": 0.000001, "reason": "Currency amount displayed in millions"}
    }
  }]
}
```

Required `scope`: `statement | kpi | note`; `kind`: `actual | guidance | target |
illustrative`; `measurement_type`: `stock | flow | rate`. Identity differences
such as absolute amount vs change amount need separate IDs/definitions even
when both are flows. `unit_conversions` are optional, explicit, reviewed
source-unit-to-display-unit factors; no blanket million scaling of counts,
percentages or prices is performed. The source unit and pre-conversion amount
remain in the accepted record and original JSONL.

For `scope: note`, also supply `face_row_ref` (such as `BS:inventory`),
`schedule_id` and `reconciliation_kind: component | rollforward | supplemental`.
Give each note line its justified historical periods; do not infer that all
notes exist every quarter because the balance sheet does.

An issuer with no separate core KPI or no note disaggregation must have actual
review evidence. Optional top-level `kpi_na` or `note_detail_na` has the shape
`{"basis":"reason","evidence":[{"doc_id":"annual-2025","locator":"reviewed sections"}]}`.
The reviewed documents must exist in the plan. Zero expected cells are shown as
zero, not fictitious 100% numeric coverage.

`basis_id` separates parent segment, carve-out, standalone, pro forma and
material accounting/definition changes. It is not an invitation to fabricate
missing parent-era BS/CF. Row/period comparability is separately recorded as
`comparable_prev` and `comparability_reasons` (data-schema.md).

## Capture once, admit explicitly

Research agents save in-scope candidates AND observed values on the first
relevant pass, not every number in the source. After bounded discovery, pursue
unresolved accepted cells, named financial/comparability gaps and the
grid-audit worklist (research-and-verify §5A).
After the assembler confirms the chunk's identities, accepted records land
atomically in `raw/observations/*.jsonl`. Do not wait for unrelated alias
questions, the full KPI inventory or a parent batch to finish. Keep unfinished
records outside that ingestion directory. One object per observation:

```json
{"observation_id":"annual-2025-revenue-FY2025","metric_id":"aero.revenue.actual.v1","period":"FY2025","kind":"actual","measurement_type":"flow","basis_id":"carveout-aero-v1","unit":"USD millions","status":"sourced","value_kind":"exact","value":120,"source":{"doc_id":"annual-2025","locator":"Combined income statement, p. 12"}}
```

The sample is synthetic. Every sourced record requires a reviewed plan document
or scoped child entry and locator. `basis_id`, `kind` and `measurement_type` must match the register;
unit differences require the explicit reviewed conversion. An observation
outside accepted `applicable_periods` is rejected, not silently discarded.
Keep other-period discoveries in candidate raw output, then extend the row's
`applicable_periods` (shared-rules §5; in its register part when the register
came from `tools/merge_parts.py`) and re-merge; a value the company
printed for a model row is never left blank on the grid. YTD inputs needed for quarterly formulas belong to explicit supporting
source rows/schedules with their own cadence; they never silently fill a
standalone-quarter cell.

Statuses and value shapes:

| Status / kind | Required payload and display |
|---|---|
| `sourced` + `exact` (default) | Finite numeric `value`, including genuine zero. |
| `sourced` + `approx` | Numeric `value` and `reported_text`; preserve the qualifier in the saved row note. |
| `sourced` + `range` | `range:{lower,upper}`, `reported_text`, no scalar value; display text, no midpoint. |
| `sourced` + `bound` | `bound:{operator,value}`, `reported_text`, no scalar value; operator `>`, `>=`, `<`, `<=`. |
| `ndisclosed` | No value; `checks:[{doc_id,by},...]` with at least two distinct reviewers/check methods using reviewed documents. Distinct names alone do not prove genuine independence. |
| `inaccessible` | No value; `doc_id` or `source.doc_id` points to an inaccessible plan document with a reason. |
| `pending` | No value; preserve unresolved work and its reason. |

For range/bound unit conversions, preserve `reported_text` from the source and
provide an explicitly reviewed `display_text` in the destination unit. Merge
retains `source_reported_text` and uses `display_text` for the worksheet. Do not
turn a bound into an exact observation to satisfy a fill-rate target.

Equal duplicate observations are deduplicated, with all equivalent IDs retained.
Conflicting values or sourced-vs-N/D claims require
`raw/selections.json`:

```json
{"selections":[{"metric_id":"aero.revenue.actual.v1","period":"FY2025","observation_id":"annual-2025-revenue-FY2025","evidence_reason":"Same-basis filed exact statement governs over later rounded slide"}]}
```

Selection cannot override an identity mismatch. Keep incompatible perimeters as
separate metrics, or make an explicitly supported correction to the research
record. The pipeline never selects a conflicting number merely because its
publication date is later. Unresolved choices are written to
`raw/merge_conflicts.json`; the previous accepted selection remains intact.

Outputs: `raw/selected_observations.json {cells:[...]}` and the existing
`kpi_register.json` / `kpi_coverage.json` plus
`note_detail_register.json` / `note_detail_coverage.json` subsets. These are
generated files, not hand-edited alternative data homes.

## Assemble into the house layout

The reviewed `layout.json` uses data-schema.md with source-home rows carrying
`metric_id`; input values are filled from selected observations:

```json
{"id":"revenue","label":"Revenue","type":"input","metric_id":"aero.revenue.actual.v1"}
```

Each accepted metric has one source home. Other appearances use ordinary `link`
or formula rows. Nonempty source input values without an ID are rejected;
formula rows and structural captions remain normal layout fields. A routine
rename can keep the same row ID and metric ID with reviewed caption mappings.
Major changes use separate source identities (listed on one row through
`metric_ids`, each covering its own periods), explicit comparison boundaries
(`definition_changes`), never a name-only join.
Separate source identities never create separate statement eras. A line whose
definition changes stays on one analytical row with `definition_changes`
marking the earlier-definition periods (data-schema.md L1); additional rows only
for new business lines, measures of a different kind, and newly disclosed
components. Extend spin-off history on the same rows with the available parent
segment and carve-out disclosures, marking their basis and computing growth
only on one definition.

For segment assembly apply data-schema.md L7: each segment's first block holds
revenue, disclosed expenses, company-disclosed segment profit measures and
matching margins in that order; other financial schedules precede operating
KPIs. Summary revenue/profit rows
link to the segment's canonical input homes. A revenue line whose definition changes
stays on its row with the change marked (data-schema.md L1); new breakdown rows
sit next to related revenue rows in that same first block. Validate the
summary-to-detail mapping from existing accepted records, not another source
collection pass. A completed segment profit series must not be left only in
`SEG`. Admit its identity from the company's definition, disclosed adjustments,
perimeter and periods; the caption or a vendor's generic EBIT/EBITDA field is
not an identity decision. Use L7's exact-name and definition-change rules.

Assembly propagates `applicable_periods`, normalized values, qualifiers, per-cell
source locators and missing-data status into the model. It sets new calc/check
rows to `missing_policy: strict` unless the reviewed layout explicitly chooses
zero for a genuinely sparse calculation. Range/bound text is not arithmetic.
`raw/workbook_cell_map.json` links every accepted metric-period to its saved
sheet/row. `cell_mapping_check.py` reads the final workbook, not merely this map,
and compares against authoritative selected observations, including blank N/D,
approximation qualifiers and historical note cells.

Keep EPS/share/ratio quarter-difference prohibitions and the current∪prior
source-row rule in research-and-verify.md. The CLI does not invent quarterly
derivations or infer restatement bridges. Encode reviewed derivations as live
formulas with their source operands, dates, period lengths and basis visible.

## Completion, bounded recovery and updates

Build statuses are `verified_draft`, `draft_limited` (only inaccessible
evidence or a missing spreadsheet engine), `draft_blocked` (unfinished work:
outstanding required documents, pending or unresolved cells, an unresolved
inventory item) or `draft_issues` (a failed check, including a check that timed
out). The build CLI exits 0, 3, 3 or 1 respectively; input/schema errors exit 2.
`finalize` refuses `draft_blocked` and `draft_issues` in both modes; a limited
delivery is only for evidence that stayed inaccessible after bounded recovery.
No successful build alone certifies source completeness. `draft_issues` includes
known mechanical errors and cannot finalize. The separate `checkpoint` command
uses `working_*` statuses and remains inspectable while final-scope work is
pending. Finalization checks exact saved model/workbook hashes, the grid audit
(`pass` for `--mode complete`; `pass` or `limited` for `--mode limited`; any
unexplained, pending or flagged-without-check blank refuses both modes), and
real review records:

```json
{
  "model_sha256": "actual saved model hash",
  "workbook_sha256": "actual saved workbook hash",
  "evidence_fingerprint": "current effective build manifest evidence fingerprint",
  "source_inventory": {"status":"pass","reviewed_scope":"actual scope reviewed","evidence":"path to actual source/inventory findings"},
  "presentation": {"status":"pass","reviewed_scope":"actual statement periods/mappings checked","evidence":"path to actual saved-workbook mapping findings"},
  "source_spotcheck": {"status":"pass","reviewed_scope":"actual sample and limitations","evidence":"path to actual independent source findings"},
  "visual": {"status":"pass","reviewed_scope":"actual final ranges viewed","evidence":"path to actual visual review"}
}
```

These records are evidence references, not generated approvals. Do the review;
do not fill a template to get a pass. Referenced evidence files must exist and
be nonempty; relative paths resolve against the workspace. Their hashes are
recorded with the final delivery. Bind the review JSON to the current effective
manifest's `evidence_fingerprint`; missing or stale bindings cannot finalize.
Unchanged source-value reviews can be reused after confirming their exact scope
and semantic evidence are unchanged, then bound to that current evidence state.
Do not copy an old binding to bypass a changed review scope.
`--mode complete` requires every mechanical gate and each review to pass. `--mode limited` permits explicitly limited
evidence/engine review with a nonempty `limitations` list, while retaining the
unfinished full-scope objective. It never permits a known engineering failure.
No new permission round is needed to save a labeled phase workbook; honor any
user instruction about acceptance of a limited final result.

Source-inventory and parity reviews use the same recurring-KPI inclusion test
as collection. Out-of-scope event facts are not missing disclosures. The visual
review must assess the sell-side presentation criteria in data-schema.md on
the saved workbook: continuous readable statements, hierarchy and subtotals,
consistent units/formats and comparative rows, with detailed explanations in
supporting areas. A source-complete but cluttered workbook needs a layout fix.

The complete workflow uses `coverage_check.py --policy evidence_complete`.
Stable independent source-value reviews can run in parallel with assembly.
Bind their unchanged economic identities/values to final saved row IDs and
hashes afterward; changed content requires affected re-review. Numerical
rebuilds are not required just because an administrative receipt is attached.
Numeric coverage keeps its honest denominator; verified N/D and disclosed
nonpoint values resolve evidence without becoming numeric points. Inaccessible
evidence remains limited. Outstanding/missing/pending work blocks complete
status. The legacy threshold policy remains available for older workflows.

Engine calls use an isolated LibreOffice profile and a 60-second default timeout.
The pipeline adds a bounded outer timeout and records unavailable results rather
than an engine pass. Preflight and recalculation stay in bounded subprocesses;
there are no Excel/CUA/GUI calls before the first saved workbook and no
uncontrolled UI fallback. Reuse the known-good engine/preview route after a file
exists; keep previews limited to representative saved ranges.

New quarters: extend scope and document plan deliberately, cache only new/revised
files, append observations, review comparative restatements, merge, assemble,
build. Unchanged records are reused. The CLI currently rebuilds the workbook as
a unit when its inputs change (normally cheap); it avoids duplicate research and
no-change rebuilds, not a claim of cell-level execution scheduling. After a
source/formula change, review affected areas plus the final saved-file checks.
At most one auth retry and about three distinct engineering fix attempts are
reasonable starting bounds; then surface the specific unresolved issue. Do not
silently shrink scope or keep retrying an unchanged failure.
