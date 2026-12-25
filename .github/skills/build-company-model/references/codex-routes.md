# Codex routes: how this skill runs in Codex

> **FocusAlpha-only install.** Fiscal.ai retrieval routes are disabled and retained only in HTML comments. Use FocusAlpha for vendor calls and feeds.

This is Codex package v1.8.1 of build-company-model v1.8 (23 Dec 2026). The model design (one continuous
row per line item, definition changes marked, collapsed check rows), the research scope, every script
and every delivery gate are the same as in the Claude version. Only the way the work gets done differs:
Codex has a shell on the analyst's computer and none of Claude's tools: no Agent tool, no connectors
loaded with ToolSearch, no device bridge, no Claude in Chrome, no way to send a file
into a chat. Newer Codex versions have subagents of their own; this skill does not use them, because the worker driver
checks each worker's files, keeps the state on disk and survives the end of a session. Read this file at step 0. Wherever SKILL.md or another reference names a Claude tool, do
what the table says.

| Where the Claude version says | In Codex |
|---|---|
| Launch research agents / subagents in parallel (shared-rules §1–§3, research-and-verify) | Write one brief per worker and run them with `scripts/codex_workers.py`, which starts each as a fresh `codex exec` (section 5). Without the driver: the same jobs one after another in this session, under the coordinator/research split of shared-rules §2 (section 6). |
| Independent audit agents (independent-audit.md): "if no subagent tool is available, mark the audit `not run: no independent agents`" | The agents are `codex_workers.py` workers (section 5, wave 6). If the driver cannot start, the audit is `not run: no independent agents`; the one-after-another fallback of section 6 does not apply to it, because work done in the coordinating session is not independent. |
| A cloud workspace; files reach the analyst through the device bridge or a chat file card | WORKSPACE lives on the local disk inside the company folder (section 2). Deliverables are written there; give their paths in the reply. |
| The network setting "Allow network egress" (Settings > Capabilities) | The Codex sandbox setting `network_access = true` under `[sandbox_workspace_write]` in `~/.codex/config.toml` (section 1). |
| Browser snippets (data-routes.md D) in the built-in browser or Claude in Chrome | No browser route. Use the shell (`fetch_free.py`, section 3); a page a site will not serve to scripts is saved by the analyst into `WORKSPACE/docs/` (section 3, route 6). |
| FocusAlpha tools loaded with ToolSearch | Use them only when they are configured as MCP servers in Codex; codex-save.md shows how to find their names. Every result is saved to a file with the program of [codex-save.md](codex-save.md); see section 4. |
| Web search / web fetch | Codex web search, when it is enabled for the analyst's Codex. Otherwise `fetch_free.py doc` on a known URL. Never take a number from a search summary. |
| Look at the rendered workbook (visual inspection) | Render it to images with LibreOffice and view them (section 7). |
| Compaction and session loss: mirror to the company folder or send a checkpoint zip (execution.md, point 6) | Not needed: WORKSPACE is on the local disk. After a Codex context compaction, or in a new Codex session, run `model_pipeline.py resume WORKSPACE` first and log every analyst answer with `model_pipeline.py decide`. Use `session_pack.py` only to move a workspace to another computer or to a Claude session. |
| Guide History research (research-and-verify §1D) with FocusAlpha `get_guidance` / `get_guidance_changes` | Only when FocusAlpha is configured as an MCP server in Codex (section 4); it is a lead or a second check either way. The records cite the company's own release or call: fetch releases with `fetch_free.py doc`; call transcripts the shell cannot reach are saved by the analyst into `WORKSPACE/docs/`. |
| The analyst's saved preferences ("use FocusAlpha first") | Codex has no memory of them. The rules here hold anyway: what FocusAlpha is used for is in data-routes.md and section 3A. |

## 1. Set-up, once per computer

Check these at step 0 and say plainly which one is missing. Missing items become recorded limitations,
never a reason to stop the first saved workbook.

1. **Network from the shell.** `python3 -I $SK/scripts/fetch_free.py check --urls <IR site> --out
   WORKSPACE/raw/network_check.json` must pass. The default Codex workspace sandbox has no network; the
   setting is `network_access = true` under `[sandbox_workspace_write]` in `~/.codex/config.toml` (checked on
   Codex CLI 0.180.0, 23 December 2026; if your Codex refuses it, look up the current key in the Codex documentation
   rather than guessing). Exit 3 / `NETWORK BLOCKED` and `SITE REFUSED` keep their meaning from
   data-routes.md A: never retry, never change headers, take the SEC copy or ask the analyst.
2. **Write access to the company folder.** Start Codex in the sector folder (e.g. `~/Desktop/Claude/Aerospace`)
   or add it as a writable root in the sandbox settings. If the company folder cannot be written, use
   `./runs/<TICKER>_model_<date>/` in the current folder and say where the files are.
3. **Python packages.** `python3 -m pip install --user openpyxl`. `pdftotext` (poppler) lets
   `fetch_free.py text` read PDFs; `pdftoppm` (also poppler) renders pages for section 7.
4. **LibreOffice** for the real-engine recalculation (`workbook_check.py --recalc-scan`): the scripts find
   `soffice` on the PATH; otherwise pass `--soffice /Applications/LibreOffice.app/Contents/MacOS/soffice` to
   `model_pipeline.py preflight`, `checkpoint` and `build` (or set `WORKBOOK_CHECK_SOFFICE` to that path). Without it
   the recalculation is a stated limitation (`draft_limited`), never a claimed pass.
5. **The Codex CLI** on the PATH for the worker driver (`codex exec --help` works). The driver's defaults are
   `--sandbox workspace-write --skip-git-repo-check -c approval_policy=never -c sandbox_workspace_write.network_access=true`.
   They were run with Codex CLI 0.180.0, which refuses the older `--full-auto`. Other flags: `--exec-args="..."`.

## 2. Where the work lives

- WORKSPACE = `<company folder>/model_<yyyy-mm-dd>/` (for example
  `~/Desktop/Claude/Aerospace/Safran/model_2026-11-18/`), created with `model_pipeline.py init`. It stays on
  disk; no packing or committing is needed. An update reuses the newest WORKSPACE of that company.
- The delivered workbook is `WORKSPACE/outputs/<RUN>/model.xlsx`; after `finalize`, also copy it to the
  company folder as `<TICKER> Model <yyyy-mm-dd>.xlsx` and give both paths in the reply. Never overwrite a
  workbook the analyst has edited (execution.md).
- `raw/STATE.md` is the resume point. A new Codex session (or a worker) reads it first.

## 3. Route order for documents (replaces data-routes.md B; section C still applies)

Every planned document ends as a cached file with its text (`model_pipeline.py cache --parsed`).

1. **Files already on the computer**: the company folder, the sector's Industry folder, earlier
   workspaces. Earlier models and notes are leads only.
2. **The shell, when the network check passed**:
   `fetch_free.py filings <CIK> --since <first window year − 1>-01-01 --out WORKSPACE/raw/filings.json`,
   `fetch_free.py doc <URL> --out WORKSPACE/docs/<name>.htm` (or `page` for an IR page or PDF), then
   `fetch_free.py text <file> --out WORKSPACE/docs/<name>.txt`, and `fetch_free.py tables` for segment and
   KPI tables. Releases are exhibit 99.1 to the 8-K; many decks are filed as 8-K exhibits too.
   This comes first in Codex because files go straight to disk and no number passes through the conversation.
<!-- Disabled Fiscal.ai route. The original route is retained here for traceability but must not be used.
3. **Fiscal.ai through MCP, if configured**: document URLs (`company_filings`, `company_ir_events`) and
   as-reported statements, segments and KPIs as a transcription aid (fiscal-ai.md), saved as section 4
   says. Each value is still checked against the cached document. When the shell cannot reach
   www.sec.gov, Fiscal.ai is also the first fallback for the documents themselves: `filing_pdf` (the
   complete filing as a base64 PDF; decode it to `WORKSPACE/docs/`, check the page count, cache with
   `--parsed`) and `company_ir_events_transcript` for call transcripts (data-routes.md B route 3).
-->
3. **Codex web search, if enabled**: to find a deck, supplement or transcript URL. Fetch the document with
   route 2.
4. **FocusAlpha through MCP, if configured** (data-routes.md B route 4), with section 4.
5. **Ask the analyst** to save the document into `WORKSPACE/docs/` (a deck behind a consent page, a call
   transcript). Name the document and why. Until then the plan document is `inaccessible` with the routes
   tried (shared-rules §8).

### 3A. Transcripts and data feeds in Codex (step 0, before any other research)

The coordinating session makes these calls itself, with the program of codex-save.md section 2. Nothing enters the
conversation, and workers cannot make the calls (codex-save.md section 3). Save the results in `WORKSPACE/raw/feeds/raw/`.

- **Transcripts** as in data-routes.md B0: `list_documents` (limit 100) saved to a file, `feeds.py calls WORKSPACE <file> --since
  <year>`, then `get_document_segments` (limit 100) per call, saved to a file, and `feeds.py transcript WORKSPACE <file> --id
  call-2q25`. When FocusAlpha refuses ("credits used up"), tell the analyst at once and record it:
  `feeds.py missing WORKSPACE focusalpha_calls --why "<its words>"`. Then take the text from the IR site
  or ask the analyst to save the calls the list names into `WORKSPACE/docs/`, in one message, at the start.
- **SEC feed: always.** `python3 -I $SK/scripts/feeds.py sec WORKSPACE --cik <CIK>` downloads one file from the shell. It
  covers statements and tagged notes, not operating data.
<!-- Disabled Fiscal.ai feed. The `feeds.py fiscal` route is commented out in this install. -->
- **FocusAlpha release figures.** `get_8k_operating_metrics` per release as in data-routes.md C, each saved to a file, then
  `feeds.py focusalpha WORKSPACE <files>`.
- Then `row_fill.py choose`, `run`, `apply` as in research-and-verify.md §0. Templates 0A and 0B are worker jobs. With
  fewer feeds more numbers go to the review pages; the accuracy of what is accepted does not change.

**A Codex model without the program** (codex-save.md section 1): pull FocusAlpha datasets one at a time,
keep each result in a file, check it with `mcp_file.py` when markers are available, and give checked files to
`feeds.py focusalpha` or the relevant FocusAlpha transcript command. Do not use the disabled Fiscal.ai route.

Record the route of every data pull on the Sources tab: "files", "shell fetch_free", "FocusAlpha (MCP) <tool>",
"Codex web search" or "analyst file", with the date.

## 4. Results of FocusAlpha in Codex

- **Save every FocusAlpha result to a file with the program of [codex-save.md](codex-save.md) section 2.** It checks the length and a hash and
  prints one line. Size does not matter.
- A result with `@@JSON_BEGIN@@` markers is taken out of its file with `python3 -I $SK/scripts/browser_payload.py <file> <out>`.
- Without that program (gpt-5.5 and older): codex-save.md section 4, small payloads, each checked and taken out of its file with
  `python3 -I $SK/scripts/mcp_file.py text <file> <out>`. `browser_payload.py` is not enough here: its sum check lets a small
  change in a large number pass.
- A document saved with the program (a transcript, `filing_pdf`) can be cached like one from data-routes.md. Text that passed
  through the conversation is never a cached source document.
- Never retype a number from a tool result into a layout, an observation or a note.
- No FocusAlpha tools in this Codex: use the filings-only path (research-and-verify.md §6) and record "FocusAlpha not configured in
  Codex" in `raw/STATE.md`.

## 5. Workers: `codex_workers.py`

Every research template in research-and-verify.md is a worker job. In Codex the coordinating session
(the one the analyst talks to) does what the Claude host does — scope, document plan, caching, briefs,
identity admission, layout, merge, assemble, checkpoint, build, finalize — and the jobs run as workers:

1. **Write one brief per worker** to `WORKSPACE/raw/briefs/<id>.md`: the constraints block of shared-rules
   §2 verbatim, the ONE template that applies, the worker's own slice (document set with plan IDs and
   cached paths; register slice with `metric_id`, aliases, kind, unit, definition, applicable periods; or
   the row list for a verification gate) and the period window. Name the files the worker must write:
   its receipt `raw/<id>.md` and, for value collection, `raw/observations/<id>.jsonl` (shared-rules §3/§9);
   for a grid-sweep reader, `raw/blank_cells/<id>.json` (its file name is the reviewer name).
2. **List the workers** in `WORKSPACE/raw/codex_tasks.json` (format in the script's help), with
   `"phase": "core"` on the IS/BS/CF transcription slices and the perimeter decisions they need.
3. **Run** `python3 -I $SK/scripts/codex_workers.py WORKSPACE --parallel 3` (three is a sensible start;
   the analyst's Codex plan sets the real limit). Each worker gets a fresh context, reads only its brief,
   writes only its files and ends with `DONE <id>`, `BLOCKED <id>: <question>` or `FAILED <id>: <reason>`.
   The driver checks the named outputs (present, non-empty, `count_check.py`), retries a failed worker
   once, and keeps state in `raw/codex_tasks_state.json`; `--status` prints it.
   A worker cannot ask for approval, so Codex cancels its FocusAlpha calls unless the analyst has approved the server
   in his configuration (codex-save.md section 3). Pull the data in the coordinating session first and name the files in the
   brief.
4. **Back in the coordinating session**: read the receipts (not the full outputs), admit identities, then
   `merge`, `assemble`, `checkpoint` or `build` as in execution.md. Answer BLOCKED questions or put them to
   the analyst.

**Pictures (template 0P).** A worker sees a chart only when the driver attaches it: give the task `"images":
"raw/pictures/packet-A-01.md"` and the driver passes every file of that packet with `codex exec -i`. Keep packets small
(`pictures.py packets --size 10`). When the installed Codex has no `-i` option, tell the analyst that the pictures cannot be read
here; never write "no_numbers" for a picture nobody saw.

Waves follow the Claude order: (0) the picture readers (0P: sorter, A, B, C) beside the schedule worker (0S), then the row-choice worker (template 0A), `row_fill.py run`, one review-page
worker per choice file (0B), `row_fill.py apply`; (1) statement workers only for the lines and periods still open, and
the comparability checker for the rows they need → first `core` checkpoint; (2) KPI inventory per bounded document set,
balance-sheet notes and non-GAAP bridges; (3) KPI value workers for admitted metrics; (4) the grid sweep
(one worker per period's document set, plus the independent second reader for not-disclosed cells, then one worker for the
places `blank_recheck.py` finds, template 5R);
(5) the verification gates; (6) the independent audit (SKILL.md step 3B, independent-audit.md), whose
census, extraction, triage, second-reader, fill and spot-check agents are all workers: their briefs hold only
what that file allows (a census brief names the company, the ticker and the periods, never the build's
document plan; a freshly saved FocusAlpha `list_documents` result may be named in it, because the worker cannot make that call), and
their named outputs are the `AUDIT_DIR` files. Each worker in a separate `codex exec`
with its own brief is an independent agent for shared-rules, the grid audit and the independent audit; a
re-check inside the coordinating session is not.

**Starting the driver.** It runs best from a terminal on the computer. The coordinating Codex session may
try it once from its own shell; if the first worker does not start (exit 5: the sandbox may not let
`codex` start or reach its credentials), give the analyst the exact command and continue with work that
does not depend on the workers.

## 6. Without the driver

Run the same jobs one after another in the coordinating session, under the coordinator/research split of
shared-rules §2: each job reads its documents, writes its files to `raw/`, and only then returns to
coordination. Start a new Codex session at each wave boundary and resume from `raw/STATE.md`, so the
context does not fill and compact mid-wave. Same-session re-checks are a recorded limitation, never
independent verification.

## 7. Visual inspection

Render the saved workbook and look at it:

```
soffice -env:UserInstallation=file:///tmp/lo_profile --headless --convert-to pdf --outdir WORKSPACE/outputs/<RUN>/render WORKSPACE/outputs/<RUN>/model.xlsx
pdftoppm -r 90 -png WORKSPACE/outputs/<RUN>/render/model.pdf WORKSPACE/outputs/<RUN>/render/page
```

(The profile folder in /tmp is needed: the Codex sandbox does not let LibreOffice write to the user's own profile.)
Render a copy whose sheets are set to landscape, fit-to-width, so each sheet is one readable page wide.
View the PNG pages with Codex's image viewer when it has one; otherwise ask the analyst to open the
workbook and confirm the hierarchy, shading and the row-5 check summary. Never report a visual pass
without having seen the pages.

## 8. What does not change

The scope rules (sourcing.md), the task contracts and receipts (shared-rules.md), the research templates
and gates (research-and-verify.md), the model schema and layout (data-schema.md), the pipeline commands
and statuses (execution.md), the refusal rules and the SEC contact (data-routes.md A), and every script's
gate. The 30- and 60-minute progress reviews (`model_pipeline.py progress`) run in the coordinating session
between waves.
