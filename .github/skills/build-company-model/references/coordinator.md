# The main session: what it reads, what it hands out, how it stays small

**In Codex** (codex-routes.md): the agents are `codex_workers.py` workers. `make_brief.py write`
puts each brief at `raw/briefs/<id>.md`, the path the worker driver reads; list the worker in
`raw/codex_tasks.json` and let the driver check the named outputs (`make_brief.py check` gives the
same check by hand). The workspace is on the local disk, so a new Codex session continues from
`resume`, and a handover needs no mirror or checkpoint zip. Stages run in one session, as in
Claude (Stages and handovers); start a new Codex session only when the current one cannot
continue. The wave saves of rule 7 and the stage zips are not needed in Codex: the workspace is
already on the local disk. Pictures for the visual review are rendered with
LibreOffice (codex-routes.md section 7) and given to a worker.

Read this file at step 0 and again after any compaction. It replaces reading every reference
in full at the start. The rules of the other references do not change; what changes is who reads
them and when.

## Why

A conversation that fills up is compacted: its earlier part is replaced by a summary, and
decisions and reasons that were never written to a file can be lost. The main session (the
coordinator) fills up from five things: reference files read in full (about 72,000 tokens if all
are read at once; with the table below, each step's sections are read when that step starts, so
the reading is spread over the build instead of coming first), documents and vendor data read in the main conversation, agents' long final
messages, workbook pictures, and re-reading after a compaction. This file keeps all five out.

## Rules for the main session

1. **No bulk material in the main conversation.** It does not read filings, decks, transcripts or
   cached documents, does not pull bulk data from FocusAlpha, and does not look at
   workbook pictures. Agents do these things and write files (shared-rules §2). Exception: to
   settle a disagreement between two agents, or to decide which row a value belongs to, it may
   read ONE named page, table or slide (one locator), and records what it read in STATE.md.
2. **Briefs by script.** Every agent prompt is written with
   `python3 tools/make_brief.py write WORKSPACE --id ID --template <section> --slice FILE
   --outputs ...`. The constraints block and the template go into the brief word for word, so the
   main session never needs to read research-and-verify.md to brief an agent. The agent gets
   `raw/briefs/ID.md` as its whole prompt ("Read raw/briefs/ID.md and do exactly what it says").
3. **One-line receipts, checked by script.** Each agent ends with one line (the brief says so).
   After it ends, run `tools/make_brief.py check WORKSPACE --id ID`. Read an agent's output only
   through scripts that print counts; open part of a file only when a script flags it.
4. **Status, not state files.** Between steps use `tools/session_status.py status WORKSPACE`
   (about 15 lines). `model_pipeline.py resume` stays the first command after a compaction or in
   a new chat; it prints STATE.md and decisions.md in full, once.
5. **Short script output.** Run scripts so that what reaches the conversation is a summary. When
   a command can print a lot, send it to a file and print the head or a count.
6. **Decisions at once.** Every answer from the analyst goes to `raw/decisions.md` with
   `model_pipeline.py decide` when it is given, not into STATE.md or only into the chat.
7. **Save to the company folder after every wave.** The cloud workspace can be gone when a
   session ends, and the first checkpoint comes late. So after every finished wave of agents
   (and after the core and supporting checkpoints), save the work to the analyst's computer:
   `python3 tools/session_status.py pack WORKSPACE --ticker TICKER --wave`, write the zip it names
   to the company folder through the device bridge (it is the rolling
   `TICKER_checkpoint_latest.zip`, without cached documents, so overwrite the previous one), then
   `python3 tools/session_status.py saved WORKSPACE --zip <zip> --where "<company folder>"
   --written "<name> <bytes>, ..."` with the names and sizes the bridge reported. Without that
   proof, or when a part is missing, no save is recorded. Tell the analyst in one line. The status screen shows when the work was last saved and how many
   files changed since; save again before starting work that takes long. Without the device
   bridge, send the zip to the analyst as a file and record `--where chat`. A zip over 20 MB
   is split into parts with a hash manifest (the bridge refuses files over about 25 MB);
   write every part and the `.parts.json`, not the whole zip, and rebuild it later with
   `session_status.py join`. An older whole zip of the same name in the company folder is then
   out of date: move it to `_to_delete/` there and tell the analyst.
8. **No unchecked company facts in a brief.** A brief states only what a source or an
   agent's receipt has established. Do not write accounting adoption dates, segment
   renames, presentation order or other company history from memory; let the agent find
   them (ASML, Dec 2026: three wrong facts in briefs, all caught by agents).
9. **A document's category comes from the document.** Set each plan entry's category
   and basis (US GAAP, IFRS, statutory) from its cover page or an agent's reading, never
   from its file name or what it is expected to be (ASML: two "annual reports" were EU-IFRS
   statutory reports, not the US GAAP 20-F).
10. **Write slice files with a script or the Write tool,** not with shell here-documents:
   backticks and dollar signs in the text run as commands.
11. **Rows, not documents.** Once the documents are cached, run `scripts/table_store.py build`
   once. Fill what the script can fill (`scripts/row_fill.py`) before you brief a value agent, and give each
   agent only the lines and periods `row_fill.py status` and the review pages leave open. Slices name tables and searches (`10k-fy2025 t41-t48`, `find --grep "Item 2.*Reserves"`),
   not "read the 10-K". Agents open document text only for sentences, picture pages and
   unclear columns (constraints block). `make_brief.py` warns when a slice names more than six
   documents without naming a table or section.
12. **Never edit an agent's part by hand.** Changes to `raw/register_parts/` and
   `raw/layout_parts/` are made by the script that wrote them (`raw/assembler_scripts/<ID>.py`),
   and the script is rerun. A hand edit is lost at the next rerun (Vulcan, Dec 2026).
13. **Open questions are answered.** Copy each assembler's "Open questions" into
   `raw/open_questions.json` when its receipt arrives and close each with its answer.
   `finalize` refuses an open one.
14. **Read RESULT.md after every build.** `outputs/RUN/RESULT.md` names every check and what is
   open; the status screen names the checks that do not pass. (Vulcan: the note-coverage check
   failed in six builds in a row and nobody saw it.)
   Numbers a script filled and nobody accepted or rejected count as a check of their own since v1.7.1. (Cencora:
   21 were found only when `finalize` refused.)
15. **Refresh the Sources sheet** (document statuses, counts) before the final build; it is a
   host table and does not update itself.

## Which model does which job

The question behind the table: if the agent is wrong, does something catch the error? `make_brief.py write` prints the
model for each brief and records it in `raw/briefs/ID.json`; start the agent with that model. "main" means the session's own
model, so name none. `--model` overrides, and `--job mechanical|checked|judgement` sets the kind of job.

| Job | Templates | Model | What catches an error |
|---|---|---|---|
| Mechanical | layout and visual check (data-schema L3); any job you mark `--job mechanical`: saving a named list of files, refreshing the Sources sheet | haiku | a script or a written list checks the whole result |
| Checked reading | 0B review pages, 1A KPI inventory, 1B KPI values, 2 note detail, 3 non-GAAP bridges, 5A blank cells, 6 statement transcription, finding documents (data-routes) | sonnet | feeds, tie-outs, the table check, a second reader, the audit's samples |
| Judgement | 0A row choice, 0S schedule decisions, 0P pictures (not tested on a cheaper model), 1C disclosure decisions, 1D guide history, 1E assembler, 4 comparability, 5 verification, 5R second search, every audit and review job | main | nothing: a wrong answer passes every script |

Evidence (Martin Marietta, 21 Dec 2026, one company): Sonnet 5.6 and Opus 5.6 got the same documents. Extraction of 3Q26 and FY2022: each
held the same share of the model's own values (123 of 153, 150 of 159) and of the values later work added (21 of 25, 100 of 101).
Reading 321 blank cells: hidden test cells found 32 of 33 (Sonnet) and 31 of 33 (Opus). Choosing rows, assembling and deciding exclusions
were not tested, so they stay on the main model.

In Codex the names are tiers: `scripts/codex_workers.py --tier-models "sonnet=<model>,haiku=<model>"` starts a task whose `tier` is named there with that
model (`codex exec -m`); a tier without a name runs on the model of the Codex configuration. The evidence above is for Claude models only: test
a cheaper Codex model on one brief before you use it for a wave.

When `make_brief.py check` reports a PROBLEM twice for a cheaper model, write the brief again with `--model main`. When the standard audit
finds a wrong value or three wrong blanks, look at which model did those rows and give that template to the main model for the rest of the
run. Never use a costlier model than the session's own unless the analyst asks.

## The order that avoids repeated work

0. Transcripts from FocusAlpha and the data feeds, in the first minutes (codex-routes.md §3A, data-routes.md C);
   `feeds.py status`. A refusal goes to the analyst at once.
1. Save the SEC filing list to `raw/filings.json`. Cache all documents, build the table store, settle the unreadable
   ones. `document_types.py`; fetch what is missing, conference presentations and 8-Ks with item 7.01 included.
   Then side by side: the statements (step 2), the picture readers (0P) and the schedule decisions (0S). No segment, note or
   KPI sheet is designed before `schedules.py check --stage plan` passes. After `pictures.py merge`, list the schedules again
   and decide the new ones.
2. Choose the rows (one or two agents, template 0A), `row_fill.py run`, one reader per review page
   (0B), `row_fill.py apply`. Then research agents only for what is open: lines whose wording
   changed, unnamed columns, sentences. KPI discovery (§1A) runs beside this step.
   Assemble; core checkpoint; layout check.
3. Supporting checkpoint: `schedules.py check --values`, table check and standard items (research-and-verify §1C). Add every
   missing schedule and row now. A row added later needs its blanks explained again and another build.
4. `auto_blanks.py`, then build, then the sweep agents on what is left (§5A), starting with
   `raw/blank_pointers.json`. The next build searches the one-reader reasons again (`blank_recheck.py`): give its open
   places to one reader (template 5R), who fills the cell or says why the number belongs elsewhere.
5. The standard audit (independent-audit.md), then the final build.

Put layout decisions before step 3 and final reviews after step 5. In the ASML build the last
143 of 226 minutes went to blank cells, layout changes and repeated reviews and added 413 of
5,611 values.

## What to read at each step

Read the named sections when the step starts. Do not read a reference in full "to be safe".

| Step | Main session reads | Agents get (in their brief) |
|---|---|---|
| 0 scope, preflight | SKILL.md, this file, sourcing.md (all), data-routes.md A–C, execution.md "Compaction and session loss" | — |
| 1 cache, feeds and research | shared-rules.md (all: roles, receipts, register, plan, admission); research-and-verify §0; codex-routes.md §3A FocusAlpha feeds | the constraints block + the ONE template (research-and-verify §0P, §0S, §0A, §0B, §1A–§1D, §2–§4, §6) |
| 2 normalize and assemble (layout) | data-schema.md in full except L9 and L10 (top level, statement sheets, row types, expressions, L1–L8) | assemblers: research-and-verify §1E; the host steps in "Assembly (host steps)" below |
| 2 core checkpoint | execution.md "First file and operator checkpoints" | the presentation gate (research-and-verify §5) and a visual preview, before any grid sweep |
| 2 analysis sheets, Guide History | data-schema.md L9, L10 | research-and-verify §1D |
| 2–3 table check | research-and-verify §0, §1C | the worklist slice and §1C |
| 3 grid completion | shared-rules.md §7, §9 (again, when this is a new chat) | research-and-verify §5A, the second reader, §5R |
| 3B audit | independent-audit.md, "Standard audit" (the rest only for a full or light audit) | the audit briefs in that file |
| 4 final build, delivery | SKILL.md step 4, the finalize commands in execution.md | research-and-verify §5 gates; the visual review brief below |

The layout step is where the presentation rules are applied, so the main session reads
data-schema.md there (all but L9 and L10); reading less would risk the quality of the
statements. What this table saves is reading everything at once, not reading what a step needs:
the main session reads only §0 and §1C of research-and-verify.md (agents get their template by script), reads
data-schema.md only at the layout step and independent-audit.md only in the audit.

**Visual review.** Pictures of the workbook are looked at by a fresh agent, not the main
session. Its brief holds data-schema.md L3 (word for word), the analyst's presentation rules
(HWM reference hierarchy: detail regular and indented, subtotals bold with a thin rule, key totals
filled light blue, major totals with a double rule, memo rows grey, checks compact when passing and red when failing),
the Cover and the Charts sheet (right figures chosen, charts readable), and the list of sheets. It writes its findings with sheet, row and what is wrong. The main
session looks at a picture only of a place the reviewer flags.

## Stages and handovers

A build runs in ONE chat, without waiting for the analyst between stages. The
stages are still the units of work and of saving:

| Stage | Work | Ends with |
|---|---|---|
| 1 | scope and research (steps 0–1) | research receipts checked, decisions logged, stage save |
| 2 | assemble, fill the grid, build (steps 2–3) | a verified draft build, stage save |
| 3 | audit (step 3B) | the audit report and the accepted findings, stage save |
| 4 | apply the findings, final build, delivery (step 4) | delivery |

At the end of each stage: update STATE.md (results, open questions, next step),
log any decision not yet logged, save the stage
(`tools/session_status.py pack WORKSPACE --ticker TICKER --stage N`, write the
zip or its parts to the company folder, then `session_status.py saved`), and
start the next stage in the same chat. Stop only for a decision that is the
analyst's to make. (First real test, ASML, Dec 2026: a full build ran in one
chat with 0 compactions under the rules above; planned breaks into new chats
only made the analyst start each stage by hand.)

**Handover to a new chat** only when this session is about to end (the
conversation is close to full after compactions) or the analyst asks for one:
run `python3 tools/session_status.py handover WORKSPACE --stage N --next
"<first step>" --mirror "<company folder path>"`, adding `--unfinished` when
stage N is not finished (the new chat then continues stage N, not N+1). It
refuses when STATE.md is stale, `raw/decisions.md` is missing or workers are
still running. Save the stage, and give the analyst the line it prints to
paste into a new chat. If a session ends without warning, the last wave save
(rule 7) is the restart point: a new chat restores it and runs `resume`.

## Assembly (host steps)

The assemblers' own work is research-and-verify §1E. The host:

1. Before the first assembler: writes `raw/layout_skeleton.json` with the
   layout's `company` and `periods` and the host's table sheets (Cover and
   Sources) under `sheets` (or puts those sheets in `raw/layout_parts/host.json`).
2. Briefs each assembler (`make_brief.py write ... --template 1E --outputs
   raw/register_parts/<ID>.json,raw/layout_parts/<ID>.json,raw/<ID>.md`); the
   slice names its sheets, sheet shorts, period window, input files and the
   company decisions (basis, source vintage per period, net or gross lines).
3. Merges: `python3 tools/merge_parts.py WORKSPACE --order <every sheet, in
   workbook order>`. It refuses a metric_id defined differently in two parts, a
   sheet from two parts, a row whose metric_id is in no part, duplicate row ids,
   sheets missing from the order or unknown to it, and a sheet of the existing
   layout.json that no part holds (name it in `--drop` to remove it).
4. Checks that every admitted candidate is in the merged register or listed in
   an assembler's log (ASML, Dec 2026: the dividend per share was lost between
   two assemblers), then runs `model_pipeline.py merge` and `assemble`.
5. After the first merge, makes every register or layout change in the parts
   (`raw/register_parts`, `raw/layout_parts`) and re-merges. A direct edit to
   `raw/metric_register.json` or `layout.json` is refused at the next merge
   (`--discard-edits` overwrites it; the old file is kept in
   `raw/merge_backups/`).

## After a compaction

1. `model_pipeline.py resume WORKSPACE` (prints STATE.md and decisions.md once).
2. `tools/session_status.py compaction WORKSPACE` (records it; the delivery message reports the
   number of compactions).
3. Read this file again, then only the sections the current step needs (table above). Do not
   re-read the references in full, do not re-dispatch agents whose output files exist, and never
   rebuild values from memory.
