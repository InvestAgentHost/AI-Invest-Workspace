# Research fan-out & verification protocols

Every agent here runs under **shared-rules.md**: task sizing (§1), what
each agent receives (§2), the output contract and receipt formats (§3).
The templates below are the per-phase instructions — fill the `<>`
slots, prepend the shared constraints block, and attach only the
agent's own slice. Prioritize independent IS/BS/CF transcription slices and
the §4 perimeter decisions needed for their rows. Use spare capacity for §1A
and §2–§3 without delaying the first saved statement workbook; assign §1B only
to unresolved admitted values. First reads save in-scope candidates AND observed
values. Admit completed source chunks independently; a parent batch or global
alias inventory is not a delivery gate. Ambiguous identities remain pending and
block only their own values/dependent calculations.
In Codex, each job is a fresh `codex exec` worker started by
`scripts/codex_workers.py` from a brief (codex-routes.md §5); a separate worker
is an independent agent. If no worker facility is available, do the same
bounded jobs sequentially with the host's available tools;
the file-writing contract is unchanged. Sequential mode runs under the
coordinator/research role split of shared-rules §2: bounded source
reading happens in the research role and is persisted to raw/ before
returning to coordination, and a same-session re-check is a recorded
limitation, never independent-agent verification.

Reminder from shared-rules §3: "Return X" in any template means write X
to the agent's output file; final messages are receipts (research) or
verdict-plus-failures (verification), never tables.

## 0. Tables first — extract once, then hand out rows

Reading the same filing again for every agent was the largest cost of earlier runs (Vulcan,
Dec 2026: each document was cited by 8.7 agent files on average, the largest 10-Ks by 16 to
19). So the documents are read once, by script, before any agent starts:

```
python3 scripts/table_store.py build WORKSPACE      # after the documents are cached; 15-60 seconds
```

It writes one line per printed table row, with the period of each column, to
`raw/tables/<doc_id>.jsonl`. On two finished models it gave the right value and period for
95% (Vulcan) and 90% (ASML) of the model values that sit in a table; most of the rest show the
period as `?` and need a look at the header. Exit 3 names the documents in which it found no table. For each one: give
the plan document `image_pages` (pages that are pictures; `pictures.py` hands them to readers), or `no_table_reason`. Do this
before research starts: a document whose tables cannot be read is a document whose numbers will be missing.

**Then the kinds of documents, the pictures and the schedules, before any sheet is designed.**

```
python3 scripts/document_types.py WORKSPACE --annual-from 2015 --quarters-from 2024 --latest 3Q26   # a deck, release, call, conference presentation or 8-K with item 7.01 not in the plan
python3 scripts/pictures.py list WORKSPACE && python3 scripts/pictures.py fetch WORKSPACE
python3 scripts/pictures.py sheets WORKSPACE        # one agent sorts charts from photos on contact sheets
python3 scripts/pictures.py packets WORKSPACE       # readers A; then --reader B, then --reader C (template 0P)
python3 scripts/pictures.py merge WORKSPACE         # charts become table rows
python3 scripts/schedules.py list WORKSPACE --annual-from 2015 --quarters-from 2024                 # template 0S decides
python3 scripts/schedules.py check WORKSPACE --stage plan
```

- *Pictures.* A 10-K with tables can still hold its cost breakdown only in a pie chart. (Martin Marietta: 132 of the 857
  rows the first model missed stood in pictures of 10-Ks the build had read; no script had said so.) Do not wait for the
  readers before the statements: run `schedules.py list` once without the charts and again after `merge`.
- *Schedules.* The list replaces the question "is this metric core?" The answer to "which rows does the model need?" is: the
  rows of every schedule that is in. (The first Martin Marietta model passed its check with 0 open items; 857 rows in 37
  sections were missing, 513 of them in the reserves tables, which no list had ever shown.)

Every template below then works on rows. An agent lists the tables of its documents
(`table_store.py list`), names the ones in its scope, and writes their numbers with
`table_store.py records`; it adds the metric identity and never retypes a number. It opens the
document text only for sentences, picture pages and unclear columns.

**Choose a row once, let the script fill the other years.** Agents used to write every number of every
period: in the Vulcan run 14 of 55 agent jobs did nothing else, 18,347 records. Now an agent names the
printed row in the newest annual report and the newest quarterly report, and `scripts/row_fill.py` follows
that row through all documents, by its label and by the prior-year columns that two reports share. The
data feeds (data-routes.md C) are the check. On Vulcan, six statement tables gave 135 lines, 2,110 accepted
numbers and 557 for a reader, in 12 seconds.

```
python3 scripts/feeds.py status WORKSPACE            # the feeds are saved (data-routes.md C)
python3 scripts/row_fill.py choose WORKSPACE --id is --doc 10k-fy2025 --table 123 --doc 10q-3q26 --table 12
python3 scripts/row_fill.py run WORKSPACE --annual-from 2015 --quarters-from 2024
python3 scripts/row_fill.py apply WORKSPACE          # after the reader's decisions
```

1. *Choice (template 0A, one or two agents):* every schedule that is in (`choose --schedule KEY` takes all its rows): the
   statements, the segment note, the balance-sheet notes, the non-GAAP tables, the KPI tables and the supplements.
2. *Run:* accepted numbers go to `raw/candidates/rowfill-<ID>.jsonl` with their document and table;
   the rest go to `raw/row_fill/review-<ID>.md`.
3. *Reader (template 0B):* looks at every number on the review page and decides.
4. *What is still missing* goes to the research agents below: rows whose wording changed, tables with
   unnamed columns, sentences, pictures. Their slices name the lines and periods row_fill left open, not
   whole documents.

A number is accepted without a reader only when a feed agrees, or when it comes from a picture two readers read. Never widen that rule during a run: two
documents that print the same number are not enough (93% to 98% right on three companies), because both can be the
wrong row. The standard audit samples 60 accepted numbers; two wrong ones switch the rule off for
that company (`"accept": false` in the choice files).

**Order of the work.** (0) transcripts first and the feeds (codex-routes.md §3A, data-routes.md C); (1) cache the documents,
build the table store, check the kinds of documents, start the picture readers, list and decide the schedules; (2) choose and fill the rows, then transcribe what is left of the
statements, segments, notes and KPIs; (3) at the supporting checkpoint, compare
every printed row with the model (§1C) and check the standard items, and add the missing ROWS;
(4) only then explain blank cells (§5A). A row added after the blank-cell sweep needs a second
sweep, so the table check always comes first.

### 0P. Pictures — read every chart exactly as printed

> You read chart pictures of <COMPANY> (<TICKER>). Your packet: `raw/pictures/<packet>.md`. The file format stands at the
> top of `scripts/pictures.py`.
> 1. Open every picture of the packet with your file viewer (a PDF page: open that page). Write one line for each, also
>    when it holds no number ("no_numbers", with what it shows).
> 2. Copy every number that has a printed label: slices of a pie, bars, points of a line, a map's state figures, tables,
>    counts in an infographic. `text` is the number as printed, with its sign and % ("26%", "<1%", "$1,205"). `label` is
>    the slice or row name, `section` the group it belongs to (segment, chart part), `scale` million or thousand when the chart
>    says so. `title` is the chart's own title without the year of the slide.
> 3. `period`: the period the chart names (FY2025, 3Q26, 9M26). A chart "as of December 31, 2025" is FY2025. A chart with
>    two years gives two cells per row. An average over several years ("2015-2019", "ten-year average") is its own row: `label`
>    ends with "5-year average" and `period` is the LAST year of the span. Skip targets and outlooks and say so in `shows`.
> 4. Never estimate a number from the height of a bar or the size of a slice. A chart without printed numbers is
>    "no_numbers". Digits you cannot read even in the full-size file: "unreadable".
> 5. Reader B: never open `raw/pictures/read/`. Reader C: the packet shows both readings; look at the picture and decide.
> Output: `raw/pictures/read/<reader>-<NN>.jsonl` with one line per picture of the packet.

The sorter of the contact sheets needs no template: its brief is "Do what `raw/pictures/sheets/sheets.md` says."

`pictures.py fetch` stops at a site that refuses and records it. Then use another copy of the same document (the SEC exhibit, the browser
route of data-routes.md; the file goes under `raw/cache/pictures/<doc id>/`), or tell the analyst which pictures nobody can see; that
delivery is `limited`. FocusAlpha's kept decks are text only: cache the original deck when any route gives it.

### 0S. Schedules — decide what the model holds, one decision per schedule

> Decide for every schedule in `raw/schedule_list.md` whether it is in the model of <COMPANY> (<TICKER>) and on which sheet.
> `python3 scripts/schedules.py show WORKSPACE KEY` shows one in full; `table_store.py show` prints a table. The rules and
> the file format stand at the top of `scripts/schedules.py`.
> 1. IN is the default. You do not judge whether a schedule is important. You judge where it stands: `tier` "main" for the
>    statements, notes to the balance sheet, segments, revenue breakdowns, non-GAAP reconciliations, volumes, prices, costs, capacity and
>    other figures that describe or explain the business; `tier` "supplement" for the rest (reserves by state, pension detail, tax
>    reconciliation, fair values, commitments). Supplements share a sheet when they are small. Mark a doubtful one `"close_call": true`.
> 2. OUT only for: one_off, guidance, market_statistic, held (name the rows; it is checked by value), no_data. If you want to write
>    "not needed", "too detailed" or "not core", put it in as a supplement and a close call.
> 3. Two schedules that are the same table (a renamed title, a release and a filing): give both the same sheet.
> 4. A name such as "Page 30" is a running head: read the row names, not the title.
> 5. Look through "Printed for one period only": a new table in the newest document can be the start of a series; add a
>    decision when it is.
> Output: `raw/schedule_decisions.json`; then run `schedules.py check WORKSPACE --stage plan` until it passes. Your note
> `raw/<ID>.md`: the sheets, the schedules on each, every schedule left out with its reason, the close calls.

### 0A. Row choice — name each printed row once

> Choose the rows of <COMPANY>'s (<TICKER>) statements, notes, segment tables and KPI tables, so that a script
> can fill the other periods. Your documents: the newest annual report, the newest quarterly report, the newest
> earnings release, and one older annual report from the middle of the window.
> 1. List the tables: `python3 scripts/table_store.py list WORKSPACE --doc <id> --grep <words>`; look at one with
>    `show`. For each group (income statement, balance sheet, cash flow, segment note, each balance-sheet
>    note, revenue disaggregation, non-GAAP reconciliation, KPI table) find its table in the annual and in the
>    quarterly report, or in the release when only the release prints it.
> 2. `python3 scripts/row_fill.py choose WORKSPACE --id <group> --schedule <KEY> [--schedule <KEY>]` for each schedule that is in
>    (raw/schedule_decisions.json), or `--doc <annual> --table N --doc <quarterly> --table M` for single tables.
>    One choice file per group. Never type a number. Every schedule that is in needs a choice file.
> 3. Edit `raw/row_choices/<group>.json`: delete lines that are not disclosures (a page reference, a
>    heading read as a row). Never delete a line because it seems unimportant: the schedule was decided, its rows follow. When two lines are one line whose wording changed, give both the same `line` name.
>    When the older report prints a line under another name, add that row to its `from` list
>    ({"doc", "t", "r"}). Lines with a `column` come from tables whose columns are segments or products: keep the ones
>    the model needs.
> 4. Two rows with the same label in one table (for example "Contract liabilities", current and noncurrent): check
>    that each line's `from` names the right one, and add the older report's row for each. The script cannot
>    tell them apart by label.
> 5. Rows the command reports as having columns without a name, and tables that exist only as pictures, go into your note
>    `raw/<ID>.md` with document and table, for the reader who transcribes them.
> Output: the choice files and your note with one line per group: tables used, lines kept, rows left out and why.

### 0B. Review page — decide the numbers the script did not accept

> Read `raw/row_fill/review-<group>.md` for <COMPANY> (<TICKER>). It lists numbers a script found but could not
> confirm. For each one decide whether it is the right row, the right period and the right version.
> 1. Look at the cited table (`python3 scripts/table_store.py show WORKSPACE --doc <id> --table N`) and, when two documents
>    differ, at both. The later restated figure on the same definition is the model's number; name the reason for the
>    difference in your note (restatement, new definition, other perimeter).
> 2. "Printed as zero or a dash": accept it when the row is the chosen line; a dash in a comparative column is a
>    disclosed zero.
> 3. Write `raw/row_fill/decisions-<group>.json`: {"reviewer": "<your ID>", "accept": ["is-004|FY2015", "is-009|*"],
>    "reject": ["is-011|4Q24"], "take": [{"cell": "is-004|FY2016", "doc": "10k-fy2018", "t": 330, "r": 9, "c": 2}]}.
>    `take` cites another printed cell (c counts the numbers of the row from 1; add "sign": -1 when that document
>    prints the line with the opposite sign). Never type a number. Every
>    number on the page needs a decision. "|*" accepts all open periods of a line: use it only after you looked at each.
> 4. Run `python3 scripts/row_fill.py apply WORKSPACE --id <group>` and `row_fill.py status WORKSPACE`; report the counts.
> A number you cannot settle: reject it and list it in your note `raw/<ID>.md` with the reason; the research
> agent for that line gets it.

## 1. Segment & KPI research — capture, identity admission, unresolved fill

At the assembly handoff, keep accepted segment financial measures together:
revenue, disclosed expenses, company-disclosed segment profit measures and
matching margins belong in the segment's first financial section; operating
KPIs follow it. Revenue components
found during KPI research still belong with revenue. Map every summary segment
profit-measure series to its corresponding detail-page source home; a
revenue or profit line whose definition changes stays on its row with the
change marked (data-schema.md L1). Use
data-schema.md L7; this is placement of accepted evidence, not a new request
to enumerate disclosures or collect them again. Capture the actual measure's
name, definition, disclosed adjustments, perimeter and effective periods under
L7 when reading the relevant source. Do not map an ambiguous "segment profit"
or vendor EBIT/EBITDA field to a standardized definition by name alone.

Build a bounded source-led inventory of repeatedly disclosed core operating
actuals under sourcing.md §2–§3. The vendor dataset and every number encountered
must not define the research boundary. The schedules (§0S) already decide everything that stands in a table or a chart;
§1A adds what stands only in sentences, on calls and in documents without tables. In §1A review the planned metric sections,
definitions, and tables once, saving plausible recurring candidate identities and
their exact observations. The host reviews eligibility and canonical identity
before admission. Then §1B resolves only accepted metric-period values still
missing; verification tests the accepted list, evidence, and workbook. New
evidence of an omitted recurring metric can amend the list with a recorded reason;
an isolated event fact does not restart discovery or create a coverage obligation.

### 1A. KPI inventory agents — one per bounded document set

Use the bounded discovery set in sourcing.md §3. The principal source categories
are categories of work, not mandatory archive sweeps or one agent each. Give each
agent at most ~6 selected documents with source categories, relevant sections,
and the discovery question recorded (shared-rules §1). Further sets must serve a specific
unresolved recurring metric or historical transition. Prompt template:

> Identify the core operating actuals that <COMPANY> (<TICKER>)
> REPEATEDLY OR ROUTINELY DISCLOSES across reporting periods, using this
> bounded discovery set: <document list with source categories, sections,
> and URLs for this agent's bounded set>.
> Review the metric sections, definitions, tables, labeled charts, and the
> sentences that state numbers (MD&A results discussion, release highlight
> bullets, call prepared remarks, 10-K Items 1 and 2) in every assigned document;
> do not sweep additional archives. A number in a sentence counts as much as a
> number in a table. Record plausible recurring candidate NAMES, definitions, and locators,
> and simultaneously save the exact observed values with raw units,
> period/interval, source date/hash,
> value kind, and disclosed wording. Use shared-rules §9 and the ingestion
> contract in execution.md; unreviewed candidates are not accepted values.
> Require recurring disclosure across distinct reporting periods; you do not judge
> whether a repeated operating figure is core. Annual metrics and formerly recurring metrics that were
> later discontinued qualify. The same period's number copied into multiple
> venues supplies only one period of evidence, not recurrence. No fixed minimum count
> applies: a newly introduced measure may qualify if the company explicitly
> establishes its definition and ongoing reporting role; cite that evidence.
> An isolated number called important is insufficient. Candidate families, only
> when they pass this test, include sub-segment/product-line revenue; volumes,
> units, deliveries, orders, backlog, RPO/ARR, book-to-bill;
> customers, members, subscribers, stores, locations, seats, aircraft,
> capacity, utilization, load factor; pricing, ARPU, yield, mix,
> same-store sales; headcount; company-disclosed operating ratios;
> organic or core growth and its parts (volume, price, FX, acquisitions,
> divestitures), company and by segment; profit and cost bridges (net price,
> productivity, inflation, tariffs, mix, volume, cost savings, synergies), in
> currency or percent, usually in MD&A sentences; order and backlog growth
> rates (core, FX-neutral) and backlog by segment or end market; OE versus
> aftermarket and commercial versus military splits and their growth rates;
> programme, production, build or delivery rates; end-market, application and
> channel mix, including mix repeated at each investor day; segment adjusted
> margins given on calls; legacy versus acquired growth; share of sales from
> sole-sourced positions or from orders booked and shipped in the period;
> sites, floor space and facility counts (10-K Item 2); and R&D cost.
> Statutory segment revenue/profit, geographic revenue, segment capex/D&A, and
> other required financial disclosures remain in their financial schedules
> regardless of KPI eligibility; avoid duplicate KPI rows.
> Exclude one-off event numbers, facts given for one period only, promotional
> figures, market-size statistics, and qualitative milestones from the recurring
> register. Before calling an investor-day, presentation or call fact
> isolated, check the previous investor day, presentation and calls in the plan.
> Save a useful fact in source notes or a necessary event
> bridge without adding expected periods, N/D work, or a completion blocker.
> A measure in the company's own KPI or key-metrics table (annual-report KPI
> table, MD&A key metrics, release highlights) is never excluded by default:
> list it, as "borderline" if unsure. When you list one quantity from a
> sentence, bullet, chart or table, list the other quantities in it too
> (sibling rule, sourcing.md §2). You do not need to list rejected numbers:
> `scripts/disclosure_inventory.py` lists every recurring quantity in the
> planned documents, and the host records a decision for each (§1C).
> Plausible recurring candidates needing a bounded eligibility decision use
> inclusion basis "borderline"; they are admitted and listed as close calls. Keep any relevant guidance, targets, and
> illustrative context in labeled research notes. Incidental facts and optional
> nonactual context do not enter `raw/observations/*.jsonl`, accepted registers,
> or coverage files; do not create pending guidance records. Required financial
> bridge records retain their statement/note scope.
> Return ONE markdown table, one row per plausible recurring actual metric:
> exact name as disclosed | segment or "company-level" | unit | kind (actual)
> | one-line definition as the
> company gives it | inclusion basis (core relevance and recurring periods,
> or explicit ongoing-reporting evidence; "borderline" if unresolved) | document(s) and URL
> | first period seen | last period seen | frequency (quarterly /
> annual / monthly / other evidenced cadence) | basis note (GAAP, non-GAAP, rounded,
> indexed). Keep any useful nonactual context outside this recurring-actual table.
> Then a list of documents and relevant sections you reviewed, with the
> ones you could not retrieve marked. Append machine-readable observed
> facts after every document as well as the candidate table. If the set supplies
> no qualifying recurring metrics, record that scoped no-disclosure receipt.

Review recurring eligibility, identity, value kind, unit, perimeter, and
cadence, then admit the accepted decisions into the register using the
execution.md pipeline contract (KPI subset `raw/kpi_register.json`) and
shared-rules §5: assign each identity a
stable `metric_id` (segment + slug + unit + kind + definition
version), wording variants as `aliases`, one identity for a pure
rename, a NEW identity for a redefinition (placed on the same row through
`metric_ids` — data-schema.md L1), union of venues,
earliest/latest disclosed periods, position in the company's own
grouping (fleet, orders/backlog, capacity, pricing — the business
categories the company's disclosures use; agent set numbers and
"Part 1/2/3" batching are workflow artifacts and never become
workbook group names or block titles), and each actual metric's
`applicable_periods` with its
`scope_basis` (model window ∩ evidenced disclosure range ∩ cadence — annual-only,
monthly, and discontinued metrics list only their justified periods). Preserve
brief eligibility decisions for plausible vendor-only/borderline candidates in
the candidate artifact. Candidates outside the accepted recurring scope do not
create coverage cells or block completion. Evidence of a known omitted recurring
metric requires a targeted correction. Vendor presence is not evidence of
eligibility. Pure currency scale changes use documented conversion where
basis and precision are compatible, not automatic duplicate identities. The script prints register and
per-agent row counts; totals go to STATE.md. Stable statement identities need
not wait for this KPI review; publish eligible KPI chunks incrementally and
update durable progress after each completed chunk (shared-rules §4).

### 1B. KPI value agents — one per segment plus one company-level

Each agent gets only its register slice — each metric's `metric_id`,
`name`, `aliases`, `kind`, `unit`, `definition`, `segment`, and
assigned unresolved `applicable_periods`, cached observations, and accepted
receipt references (shared-rules §2). Batch by common source/basis with around
25 identities as a sizing guide (§1). Reuse accepted captured observations;
do not reopen their documents without a new unresolved issue. Value agents
fill ACTUAL metrics; a guidance/target series is a separate record
under its own metric_id and never fills an actual. Output: the
machine-readable records file of shared-rules §9
(`raw/observations/<agent>-<completed-chunk>.jsonl`, atomically landed after
review, each source observation has its own ID;
selection ultimately resolves one accepted metric-period cell)
plus the notes file. Prompt template:

> Start from the lines row_fill.py already filled (`raw/candidates/rowfill-*.jsonl`): fill only the metric-periods
> your slice lists as open.
> Fill per-period values for these disclosed metrics of <COMPANY>
> (<TICKER>), segment <SEGMENT or company-level>: <paste the register
> rows: metric_id, name, aliases, kind, unit, definition, first/last
> period, frequency, applicable_periods>.
> Periods to fill: the assigned unresolved subset of each metric's
> applicable_periods, exactly; preserve already accepted observations.
> Do not add new metric identities while filling; values these metrics show
> for periods outside your list go to the candidate output for the host to
> admit (rule 2). Save a specific
> suspected omitted recurring metric for host review; incidental or one-off
> figures create no new assignment. Use cached evidence and search the relevant
> sections for the assigned metrics, not an open-ended scan for other numbers.
> Rules: (1) Every assigned accepted metric-period cell has a sourced value
> (document + URL + page/slide), a supported non-disclosure finding with
> checked documents, or an explicit inaccessible/pending status under
> shared-rules §7; an unexplained blank is not an answer. (2) Start
> from the first period the register says the metric was disclosed, not
> from the most recent quarter; read that report's comparative column for the
> year before, and record any period a document prints for these metrics even
> when it is outside your list (the 4Q or full-year column, a quarterly table
> in an annual deck). (3) For a period inside the disclosed
> range, check at least two relevant documents AVAILABLE AT THE
> RESEARCH CUTOFF before writing n/d — the period's own release or
> deck, and the most recent later comparative disclosure IF one has
> been published (the next fiscal year's 10-K or Q4 release often
> restates the prior-year comparative; prefer it where it exists). For
> the latest period, when no later comparative exists yet, use another
> available contemporaneous venue (the 10-Q, a supplement, the
> transcript) as the second check and note the future comparative as
> not_yet_published — a document that does not exist yet is never
> "inaccessible", never invented, and never implied reviewed. If the
> available evidence cannot support a confident non-disclosure, record
> the limitation honestly instead of claiming certainty. (4) When the
> same period
> appears in more than one venue, choose the authoritative source WITHIN
> the same period/perimeter/definition/basis and record why. A newer rounded,
> pro forma, or differently aggregated disclosure does not automatically
> replace an older compatible exact one (sourcing.md §1). (5) Record the figure exactly as disclosed in
> the document's own unit; never derive, annualize, or estimate. (6) If
> a metric was renamed or redefined during the window, report both
> wordings and say where the break is, which periods the company
> restated, and the first-reported values of those restated periods; the
> assembler keeps ONE row either way (one identity for a pure rename, one
> identity per definition through `metric_ids` for a redefinition).
> (7) A metric's aliases are its other disclosed wordings: search the assigned
> relevant documents/sections under the reviewed aliases and current name.
> A value disclosed under an alias belongs to the same metric_id; record it
> under the register name and note the wording that document used.
> (8) Write every source observation as one JSON line with its unique
> observation_id and reviewed metric_id, per the supplied schema; keep the notes
> file for context — the pipeline consumes the records file.

After reviewed receipts land, merge accepted records under execution.md into
`raw/kpi_coverage.json` per shared-rules §7: one status per metric-period cell (sourced /
ndisclosed / inaccessible / pending). Every n/d inside a disclosed
range needs a SECOND independent review before it stands as `ndisclosed`;
run it as part of the §5A period sweep, which reads each document once for
all of that period's blank cells, rather than as a separate metric-by-metric
batch. Reuse its receipt by unchanged document hash and scope, expanding the
required checks into each coverage cell; do not dispatch one re-read per
missing cell. A one-reader N/D is pending. Keep the sweep off the core
statement delivery path; release that phase with unresolved supporting work
visible. Run
`python3 scripts/coverage_check.py raw/ --policy evidence_complete` on the
changed coverage. Verified N/D resolves evidence work but remains in the
numeric denominator; range/bound observations do not acquire point values.

### 1C. Disclosure inventory — every recurring quantity gets a decision

The agents in §1A find what they notice. The inventory lists what the documents
contain, so a recurring metric cannot be left out without a recorded reason. It
needs the parsed text of each planned document (`model_pipeline.py cache
--parsed`). Run it after discovery documents are cached and again after each
fill round; `model_pipeline.py build` runs it on the saved workbook:

```
python3 scripts/disclosure_inventory.py WORKSPACE --workbook outputs/RUN/model.xlsx \
  --values outputs/RUN/model_values.json \
  --keywords "<segment, product-line, technology and end-market names>"
python3 scripts/required_items.py WORKSPACE --values outputs/RUN/model_values.json
```

Run both at the supporting checkpoint, before the blank-cell sweep. `--values` (or `--model
outputs/RUN/model.json`) turns on the comparison by value; without it the script can only
compare names, and says so.

The script reads only documents whose plan status is `reviewed`. Mark each
document reviewed when its research is done; otherwise the inventory reads
nothing and reports nothing (ASML, Dec 2026: a preliminary run read 0
documents).

Put the company keywords in `raw/inventory_keywords.json`
(`{"keywords": ["Aerospace", "Marine", "EUV", ...]}`) so every run uses them:
segment names, product lines, technologies, end markets and channels from the
segment note, the revenue disaggregation note and the decks. The register's
segment names are added automatically.

The script reads every reviewed planned document (transcripts: prepared remarks
only) and lists four things. (1) Table rows: every row of the table store whose numbers no
ONE model row holds in the same periods. A row with the right name and other values is
listed. Rows are grouped by table, with a `T` key for the whole table and an `R` key per row.
(2) Columns the model does not hold of a row it does hold (`P` keys): a ratio printed for
trailing twelve months, a second measure beside the total. A trailing-twelve-month ratio
cannot be derived from the quarters, so it needs its own row. (3) Sentences printed in three
or more periods with new numbers, whatever they are about (`S` keys): "at year-end the Company
had 10.7 million shares left under its authorization". (4) Every number in a sentence
whose nearby words contain a driver word (price, volume, mix, productivity,
inflation, tariff, orders, backlog, organic, core, FX, acquisition, units,
shipments, deliveries, rate, aftermarket, OE, commercial, military, margin,
leverage, conversion, employees, R&D, ...) or a company keyword. It groups the
same wording across documents. An item is recurring when it appears for two or
more periods, or as a table row with comparative columns. A recurring item whose
numbers a model row holds is `matched`. Every other recurring item is listed in
`raw/candidate_worklist.md`: tables first, then sentences, then single quantities by family.
The same list shows blank model cells for which a document prints a number (fill them), model
values no document prints for that row and period (check each once), and earlier decisions
that name a row which does not hold the number (correct them). Forward-looking items are
listed as guidance and do not block.

Give the worklist to one or two agents that judge it (about 200 KB for a large company),
split by its headings; they read the rows with `table_store.py show`, not the documents. Decide
whole tables with their T key where one answer fits. For each item record one decision in
`raw/candidate_decisions.json` (one decision may list many keys):
- `in_model` with `row: "<Sheet>:<row label or row_id>"` when an existing row
  already holds it (a sentence that restates the segment note, a growth rate of
  a modelled row);
- `admitted` with the new `metric_id` after the metric passes sourcing.md §2 and
  is added to the register, observations and layout;
- `excluded` with `reason_code` (`one_off`, `guidance`, `market_statistic`, `out_of_perimeter`, `duplicate`,
  `boilerplate`, `statement_line`, `other_schedule`) and a `note` that gives the evidence: which documents, why
  it is not a recurring figure of this company. `one_off` is refused for a table row or repeated sentence that shows new
  numbers in three or more periods. "It is held elsewhere" (`duplicate`, `statement_line`,
  `other_schedule`) needs `home`: the row or rows that hold it (`"home": ["Cash Flow:supp_interest"]`).
  A home that is missing or not in the workbook leaves the item open. The same holds for
  `raw/kpi_admission.json`: an entry excluded as a financial schedule or a duplicate names its rows
  in `homes`. (Vulcan, Dec 2026: dividends per share, share repurchase counts and cash interest were
  excluded as "belongs to another schedule" and no schedule held them.) "Not needed" is not evidence. A full-year
  guide decided as `guidance` names where it went: "recorded in
  raw/guidance/<file>: <guide_id>" (§1D, shared-rules §9A).
Every decision names its reviewer in `by`. `not_core` and `not_operating` are the analyst's decision: they count only with
`"by": "analyst"` and `"answer": "<his words>"` that stand in `raw/decisions.md`; an agent's "not core" leaves the item open.
Do not stop to ask: put the item in (a supplementary sheet when it is not central). The rows of a schedule left out in
`raw/schedule_decisions.json` need no decision here. Everything left out that the company prints in three or more periods, the
schedules left out and the close calls that are in are written to `raw/exclusions_for_analyst.md`: one list the analyst
reads in two minutes and hands back. When a question to the analyst concerns a schedule, give its size and three row
names. (Nov 2026: the analyst agreed to leave out "reserve narrative"; nobody told him that the same section held tables of
several hundred rows.) Items marked `ytd` are year-to-date figures: admit them
as a YTD-as-filed row and derive the quarters (§6). The section "First seen in
the latest period" does not block; check it for a new series the company has
started. `finalize` refuses the workbook in both modes while any recurring item is
unresolved, a decision is invalid, a reviewed document has no readable text, or
no document text was read at all. A document is exempt from text only with a
recorded `no_text_reason` (15+ characters, only when it truly has no text
layer); data workbooks (IR data files, XLSX supplements) are converted to text
(tables to CSV/TXT) and cached with `--parsed`, never exempted by category. For
call transcripts the script reads the prepared remarks: it cuts the text where
the first question is taken, not at the operator's opening mention of a Q&A
session. A figure counts as guidance only when a forward verb governs it in the
same sentence ("expects", "will reach", "target of"); nouns and comparisons
("projects", "than expected") do not make a historical figure guidance.

### 1D. Guide history workers — one per bounded document set

Use this template for the Guide History sheet (in scope by default since
v1.2; it runs on spare capacity after the first usable workbook and never
delays the statements). It collects every full-year guide the company gave, every later update,
and the company-stated actuals the guides are compared with. Guidance is a
nonactual series (shared-rules §5 `kind`): it never fills a model row, never
enters `raw/observations/`, the metric register or `raw/kpi_coverage.json`,
and creates no grid cells. Its records go to `raw/guidance/*.jsonl` and are
checked by `scripts/guide_history.py validate raw/`.

**Document sets.** Guidance moves at each earnings event, so assign documents
by event, newest first: at most ~6 documents per worker (shared-rules §1),
normally three consecutive events with the earnings release (8-K exhibit 99.1)
and the call transcript of each. Add a preliminary-results release, an
investor day or a guidance-only 8-K (for example a withdrawal) to the set for
the event it belongs to. Each document is read once; the worker records every
full-year guide in it, for any fiscal year, so a guide given for next year at
the Q4 event is captured by the same read. The host joins the records into
series afterwards.

**How far back.** Plan event sets from the latest event backwards until one of
these is true, and record which one in `raw/STATE.md` and in
`raw/analysis_spec.json` `guide_coverage`:
- `began_guiding`: two consecutive fiscal years show no full-year guide in
  their Q4 release, Q4 call prepared remarks and Q1 call prepared remarks,
  while the year after them does. The first guided year is the start.
- `archive_start`: the earliest release or transcript reachable by the routes
  in data-routes.md is reached. The company may have guided earlier.
- `not_researched`: the analyst limited the years.
A single year with no guide inside the history (guidance suspended) does not
stop the sweep; record it with a scoped no-disclosure receipt.

**Where guidance sits.** Look in the release's outlook section first, then the
call's prepared remarks (usually the CFO or investor relations), then the Q&A,
but only for passages where management states or changes a full-year figure.
Some companies put the outlook only on the call. Example from the feasibility
check: Intuitive Surgical's Q4 releases scanned for 2008 and 2015–2024 had no
outlook section, while its January 2025 and later releases do; the Q4 2024
call refers to "our spend guidance" for 2024, so earlier guides must be read
from the calls.

Prompt template:

> Record every FULL-YEAR guide that <COMPANY> (<TICKER>) gives in this bounded
> document set, and the actuals the company states for guided metrics:
> <document list with event, date, type, URL and the sections to read>.
> Read each release's outlook section, each call's prepared remarks in full,
> and in the Q&A only the passages where management states or changes a
> full-year figure. Do not sweep other archives.
> Write one JSON line per guide statement to
> `raw/guidance/<agent>-<event>.jsonl`, using the record schema in
> data-schema.md (Guide History). Write to a temporary path first and rename
> the completed file into `raw/guidance/` (shared-rules §9). Rules:
> (1) **Scope.** Full-year guidance for a fiscal year, company level or
> segment level (`segment`). Out of scope, kept in your notes file only:
> quarterly guidance, multi-year targets ("by 2028"), long-term models,
> industry or market forecasts, and analysts' numbers.
> (2) **One record per metric, basis, year and document date.** When the call
> repeats the release's guide on the same day, write one record from the
> release (the filed text) and list the call under `also_in`. When the call
> changes or adds a figure the same day, give the release `seq: 1` and the call
> `seq: 2`.
> (3) **Metric keys.** Use the normalized key (revenue, revenue_growth,
> eps_gaap, eps_adjusted, gross_margin, operating_margin, opex, opex_growth,
> tax_rate, capex, fcf, or a KPI key such as procedure_growth) and the
> company's words in `metric_label`. A level and a growth rate are different
> keys. Organic, constant-currency and reported growth are different keys. A
> GAAP and an adjusted measure are different series (`basis`: GAAP, non-GAAP
> or company-defined; "pro forma" and "adjusted" are non-GAAP).
> (4) **Numbers exactly as stated.** Percentages as written (67 for 67%).
> Currency in the stated scale: "$8.0 to $8.2 billion" is low 8.0, high 8.2,
> unit "USD bn"; the script converts billions to millions. "Approximately 13%
> to 16%" is a range 13 to 16, with "approximately" kept in the quote. "About
> 22%" is a point. "At least" is a floor; "up to" or "no more than" is a
> ceiling. A range stated as a centre plus or minus a width ("22% plus or
> minus 50 basis points") is a range: write its two ends and keep the words in
> the quote. Words without a figure ("mid-single digits", "toward the high end
> of the range", "closer to the midpoint") are `qualitative`: never turn words
> into numbers. Never compute a figure the company did not state.
> (5) **status_as_filed** is what the document says: `initial` for the first
> outlook for that year ("introduces", "initial", the outlook in the Q4
> release), `reaffirmed` when it says reaffirm, reiterate, maintain or
> confirm, `withdrawn` when it withdraws or suspends the guide (kind
> `qualitative`, no numbers), otherwise `update`. Do not judge raise or cut;
> the script does that from the numbers.
> (6) **Quote and locator.** `quote` holds the company's exact words that
> state the guide, at most 25 words. `source.locator` names the section and
> page or paragraph; for a call, the speaker and the part ("prepared remarks,
> CFO" or "Q&A, answer to <analyst>"). `date` is the document's own date (the
> release date or the call date), not a data vendor's event date.
> (7) **Actuals.** Write a `kind: "actual"` record only when the company
> states the full-year actual of a guided metric on the guide's basis ("compared
> to 18% in 2025", "pro forma gross margin of 69.1%"), with its own quote and
> locator. Skip statement figures the model already carries for that year
> (revenue, GAAP EPS): the host links them through `guide_actuals`. For years
> before the model window, do record them from the Q4 release.
> (8) **No guide found.** For a document with no full-year guide, write the
> `completed_no_disclosure` marker with `reviewed:` and `Conclusion:` lines in
> your notes file (shared-rules §3). A document you could not open is
> inaccessible, never "no guide".
> (9) **Vendors.** A vendor guidance table (FocusAlpha `get_guidance`) may
> point you to a statement or serve as a second check, but every record cites
> the company document (its URL is in the vendor row) and its own date.
> Return the JSONL file and a notes file `raw/<agent>.md` listing the
> documents and sections you read, out-of-scope statements you saw, and any
> document you could not open. Final message: the research receipt only,
> `file: <path> | rows: <records written> | opened: <docs> | failed: <docs or
> none> | caveats: <one line>`.

**Host review.** After each landed file run:

```
python3 scripts/guide_history.py validate raw/
```

It refuses malformed records with the file, line and guide_id: a missing
source or locator, low above high, a range written as text, a unit that
differs within one metric, a duplicate guide_id, two guides on one date
without distinct `seq`, a guide dated after its year's actual, and similar.
Fix the record from the source; never edit a number to pass. Its flags do not
block but need a look: "filed as update/reaffirmed, but it is the first guide
recorded for this year" usually means the previous event's documents are
missing from the plan; "filed as reaffirmed, but computed raise" means the
document's word and its numbers disagree, which is kept and shown, not
corrected. A second reader checks a sample against the documents: every
record of the two latest fiscal years and at least one record per earlier
year. Then fill `guide_actuals` and `guide_coverage` in
`raw/analysis_spec.json` and build the sheet (data-schema.md, Guide History).

### 1E. Assembler — research records into register, observations and layout parts

Run the statement assemblers as soon as the statement transcription chunks
(§6 statement transcriptions and FocusAlpha checks) and the comparability decisions (§4) are admitted,
for the core checkpoint; do not wait for note, KPI or inventory work. Rerun the
assembler of a sheet group when §1A–§1C, §2 or §3 work for its sheets lands.
Guide History (§1D) is its own table and needs no assembler. One assembler per
group of sheets (for example IS and CF; BS and BS detail; segments and KPI);
each assembler owns whole sheets, so no sheet is built by two agents. Brief each one with
`tools/make_brief.py write ... --template 1E`; the assignment (slice) names its
sheets, the sheet shorts to use, the period window, the candidate files and the
host's company decisions (basis, source vintage per period, how to place lines
the company printed net in some years and gross in others).

> You turn reviewed research records into three pipeline inputs for your sheets.
> Your inputs, as your assignment lists them: the research agents' captured
> records (`raw/candidates/<agent>.jsonl`, shared-rules §9; a second reader's
> `raw/<agent>-candidates.jsonl`, §5A), the row_fill.py records
> (`raw/candidates/rowfill-*.jsonl`), the §6 transcription outputs, and the agents' notes
> `raw/<agent>.md`. All row_fill.py records of one line share a `candidate_key`: decide the metric and the
> unit once per line, not per number. Multiply `value` by `line_sign`: -1 means that this document prints the
> line with the opposite sign of the newest one. Keep `candidate_ref` ("rowfill-is.jsonl#L12"): the audit draws
> its sample from it. Observations already
> landed in `raw/observations/` (§1B, earlier assemblies) are not written again:
> your register part and layout reference their metric_ids. You research
> no new numbers, except to settle a mapping question in a cached document, and
> you never retype a number: build everything WITH A PYTHON SCRIPT that reads the
> candidate files, saved as raw/assembler_scripts/<ID>.py so the host can rerun it.
>
> Read first: data-schema.md (Top level, Statement sheets, Row types,
> Expressions, L1, L3 and the sections your sheets need); execution.md
> "Accepted metric register", "Capture once, admit explicitly" and "Assemble
> into the house layout"; shared-rules.md §5 and §9; the comparability
> decisions and the host decisions in your assignment. Both are binding.
>
> Outputs:
> 1. `raw/register_parts/<ID>.json` — `{"metrics": [...]}`, one record per metric
>    as execution.md "Accepted metric register" defines it: metric_id, name,
>    aliases, scope (statement|note|kpi), segment, kind "actual",
>    measurement_type (flow|stock|rate), unit (display unit), basis_id,
>    definition (one line, the company's own words where possible),
>    definition_version, scope_basis, applicable_periods (window labels only),
>    inclusion_basis for KPIs, and for note detail face_row_ref
>    ("BS:<row id>"), schedule_id and reconciliation_kind.
> 2. `raw/observations/<ID>-<chunk>.jsonl` — one accepted observation per
>    metric and period (shared-rules §9): observation_id (unique, prefix
>    `<ID>-`), metric_id, period, basis_id, kind, measurement_type, unit (the
>    register unit), status "sourced", value_kind (exact|approx|range|bound),
>    the payload that value_kind needs (execution.md, "Statuses and value
>    shapes": exact → value; approx → value and reported_text; range → range
>    {lower, upper} and reported_text, no value; bound → bound {operator,
>    value} and reported_text, no value), converted to the register unit,
>    source {doc_id, locator} copied from the candidate
>    record (a plan document; the locator names the table or note and the
>    column), disclosed_as (the number and unit as printed), candidate_ref and
>    limitations. Write each chunk to a temporary path and rename it into
>    raw/observations/ when complete. Only periods inside the window.
> 3. `raw/layout_parts/<ID>.json` — `{"sheets": [...]}`, whole statement-sheet
>    objects as data-schema.md defines them. Input rows carry metric_id (or
>    metric_ids) and NO values; formula rows (subtotal, calc, growth_yoy,
>    check, link) carry no metric_id. Every row, label rows included, has a
>    stable id. Every block has a short `title` in normal case and a `basis` (unit and
>    source); mark at most six key totals per section with `"key": true`; no colours,
>    no numbers in titles. Filed per-share lines and share counts stay inside the face
>    statement block.
> 4. `raw/<ID>.md` — your decision log (notes and comments in the layout are read by the
>    analyst: no remarks about agents or files there; put them here): per row the captions mapped (by
>    vintage), the vintage used per period, unit conversions, definition changes
>    with their earlier-definition periods and source, rows left without
>    observations and why, admitted candidates you did not place and why, series
>    printed only for trailing twelve months or year to date and the row each one
>    went to, and open questions for the host under a heading "Open questions"
>    (the host moves them to raw/open_questions.json and must answer each).
>    Before you write that a line "belongs to another schedule", name the sheet
>    and row that holds it; if none does, it is an open question.
>
> Rules:
> - row_fill.py records with periods 6M26, 9M26 and so on are year to date: they fill the YTD-as-filed row
>   (2Q, 3Q columns), never a quarter.
> - A definition change gets a new metric_id (…v2) on the SAME row via
>   metric_ids [old, new] and a definition_changes entry (data-schema L1).
>   First-reported values of restated periods go on a collapsed memo row
>   (basis_memo_of) when growth across the change needs them.
> - Units: convert to the model's units (thousands ÷ 1000 to millions; shares
>   likewise); per-share values as printed; percentages as fractions with fmt
>   "pct"; counts as printed. Signs as the newest document prints
>   that line, on the whole row (row_fill.py records: `value` × `line_sign`).
> - A printed subtotal is a subtotal or calc row when its components are
>   complete and compatible in every period it is shown; otherwise it is an
>   input with its own metric_id and a subtotal or total style, with an inline
>   check directly under it (missing_policy strict).
> - Quarter columns hold actual three-month values only. Year-to-date records
>   are not quarter observations (§6 says when a quarter may be derived). A
>   line printed only in annual documents gets annual periods, plus each 4Q
>   label for a stock line (the year-end value is also the 4Q value).
> - One home per number: every other appearance is a link row ("SHEET:row_id").
> - Never invent a row the company does not disclose, and never move a value to
>   a period the company did not print it for (a row ends at its last
>   printed year).
> - Validate before you finish, with a script: unique row ids per sheet; unique
>   metric_ids; every input row's metric_id in your register part; every
>   observation inside its metric's applicable_periods; every doc_id in
>   raw/document_plan.json; no (metric_id, period) twice with different values;
>   every admitted candidate assigned to your sheets placed or listed in your
>   log. Report the counts in your note. Do not run merge or assemble.

The host's side of assembly (the skeleton, the merge, changes after a merge)
is in coordinator.md, "Assembly (host steps)".

## 2. Balance-sheet note-detail researcher

> (Rows filled by row_fill.py are in `raw/candidates/rowfill-*.jsonl`; map them, and transcribe only the notes and
> periods they do not cover.)
> Map and transcribe the note-level disaggregation behind <COMPANY>'s
> (<TICKER>) balance sheet, fiscal <FY range> annual (and quarterly
> where the 10-Qs repeat the note). For EVERY face line the notes break
> down — goodwill (by segment, plus the rollforward), intangible assets
> by class (gross / accumulated amortization / net), property and
> equipment by class, debt instrument by instrument (issue, coupon,
> maturity, carrying value), the component tables behind "prepaid and
> other" / "other assets" / "accrued and other liabilities" captions,
> deferred revenue, leases, investments/securities by type, deferred
> tax asset/liability components, inventory classes, AOCI components,
> and the equity rollforward:
> 1. Map EVERY requested annual/interim period to the note number/title
>    and exact source, not merely the latest annual note. Read the relevant
>    financial exhibits for pre-spin periods as well. Build the note register
>    and coverage files in shared-rules §7 with a status for each justified
>    face-line/note × period key. Annual-only disclosure stays annual-only in
>    the register; name the 10-Q / half-year reports you checked so the
>    quarterly cells can take a row-level cadence reason in the grid audit.
> 2. Return one markdown table per note: component rows × fiscal
>    periods, in the filing's units, matching the note's own labels and
>    order, with the source (filing + URL) for each period.
> 3. Classify the schedule as component, rollforward, or supplemental.
>    Component sums and rollforward endpoints reconcile to their compatible
>    disclosed control/face line. Keep a company-disclosed residual; never
>    fabricate one or force a supplemental maturity/expense table to add to
>    a carrying balance. Persist the intended reconciliation and basis.
> 4. Flag format breaks across the window (components appearing,
>    merging, or renamed).
> No-detail conclusions must be period-specific and independently reviewed;
> do not infer older gaps from the latest report. Separate verified no-detail,
> inaccessible evidence, and pending work. Company-disclosed figures only — no allocations of
> your own.

## 3. Non-GAAP bridge researcher

> (Rows filled by row_fill.py are in `raw/candidates/rowfill-*.jsonl`; use them, and transcribe only what they do
> not cover.)
> Document <COMPANY>'s (<TICKER>) GAAP-to-non-GAAP reconciliation as
> the company itself discloses it, fiscal <FY range> annual and
> <quarter range> quarterly. From earnings press releases / 8-K
> exhibits / 10-K:
> 1. Does the company publish adjusted (non-GAAP) EPS / net income /
>    operating income / EBITDA? Exact names it uses.
> 2. The line-by-line reconciliation items (SBC, intangible
>    amortization, restructuring, legal settlements, tax effects…) with
>    per-period values.
> 3. Every ratio and company-defined derived measure printed with, or next
>    to, the reconciliation or in the release highlights: adjusted gross,
>    operating and EBITDA margins, adjusted EPS growth, free cash flow, free
>    cash flow conversion, net debt and net debt leverage, with per-period
>    values and the company's definition. These are company-disclosed
>    measures; never label them analyst calculations.
> 4. Definition changes across the window (note the period where the
>    definition breaks).
> Return one markdown table per reconciliation (rows = bridge items,
> columns = periods), a "definitions" note, and a source list with
> URLs. If the company discloses NO non-GAAP measures, say exactly
> that: write the marker completed_no_disclosure, a "reviewed:" line
> NAMING every document checked, and a "Conclusion:" line stating the
> finding. Each field's content goes after the colon on the SAME
> line — a bare "reviewed:" or "Conclusion:" label fails the count
> check as an empty template. A supported no-disclosure finding is a
> completed result, not an unfinished task, and never a reason to
> fabricate a row. Do not build a non-GAAP measure of your own.

## 4. Comparability checker

> Audit <COMPANY> (<TICKER>) for anything that breaks comparison within the
> user's requested history, fiscal <FY range>: restatements/revisions (and
> which filings carry restated views), fiscal year-end changes and stub
> periods, re-segmentations/recasts (which years were recast in later
> filings), statement-presentation changes (line items added, dropped,
> renamed, or moved between blocks — record source-to-analytical mappings.
> Pure renames and definition changes stay on one stable row; for each
> definition change name the first filing on the new definition, which
> periods the company restated (the last annual and interim period left on
> the earlier definition), and the first-reported values of the restated
> periods; new business lines, measures of a different kind, and newly
> disclosed components use additional bounded rows),
> balance-sheet classification style by period (current/non-current vs
> liquidity order — feed the L2 mapping of data-schema.md), stock
> splits/dividends affecting per-share history, major
> M&A/divestitures/discontinued operations that moved lines, accounting
> standard adoptions (ASC 606/842 style) with modified vs full
> retrospective, reporting-currency or unit changes.
> For spin-offs explicitly separate parent segment, combined/carve-out,
> pro forma standalone, and actual post-spin standalone bases; examine actual
> financial exhibits of Form 10/10-A, S-1 and amendments plus parent segments.
> Extend supported history into the parent period. Keep compatible histories in
> the same continuous rows, marking the basis with `definition_changes`;
> a spin date or source-type change alone does not require another statement or
> tab, and never an era block; mark the basis on the row. Never synthesize missing pre-spin statements.
> Return a dated list: event → periods affected → reviewed source mapping
> and what the model should do (stable row / additional rows / restated view /
> definition change on the row / footnote a break / adjust share
> counts / flag UNRESOLVED classification) → source URL. If nothing
> found for a category, say "none found".

## 5A. Grid sweep — every blank cell, one read per document

**Before any agent, two scripts.** The table check comes first (§1C): rows it adds change the
grid. Then

```
python3 scripts/auto_blanks.py WORKSPACE outputs/RUN      # then build again
```

writes the reasons a script can prove, to `raw/blank_cells/auto.json`: the full-year and
first-quarter cells of year-to-date rows (the value sits in the row it belongs to), and rows
filled in one cadence, or only from or until some year, when the name printed beside the row's
own numbers appears in none of the other documents. Measured on two finished models it explained
21% and 27% of all blanks; of 463 of those models' blanks that were filled later, it had
explained one. It never writes `not_disclosed` and never explains a gap inside a series. Its second
output, `raw/blank_pointers.json`, lists places where a document prints the row's name in a
period the model leaves blank. Give those places to the sweep agents first: they are the
likeliest fillable cells.

The agents then work only on what is left.

Run the audit on the latest saved workbook and its model.json — a `build` output, or a
checkpoint workbook (checkpoints do not run it themselves) — after the first
supporting phase and after each fill round:

```
python3 scripts/grid_audit.py outputs/RUN/model.xlsx --model outputs/RUN/model.json \
  --reasons raw/blank_cells.json --reasons-dir raw/blank_cells \
  --cell-map raw/workbook_cell_map.json --selected raw/selected_observations.json \
  --plan raw/document_plan.json \
  --register raw/metric_register.json --out raw/grid_audit.json \
  --worklist raw/blank_worklist.json
```

`model_pipeline.py build` runs the same audit and puts the reasons on the
Blank Cell Audit sheet. The worklist groups every unresolved blank cell by
period, with its flags. Work it by PERIOD, not by metric: one agent gets one or
two periods and that period's planned documents (≤ ~6: the 10-K/10-Q or
annual/half-year report, the release, the deck, the supplement; for a 4Q cell
the Q4 release and deck and the 10-K; add the call prepared remarks for the
quarter when the plan has them), and the full list of blank rows for
those periods with each row's metric_id, label, aliases, unit and definition.
The agent reads each document once against the whole list. This is cheaper
than metric-by-metric checks, because one document answers many rows. Prompt
template (with the shared constraints block):

> For <COMPANY> (<TICKER>), periods <P1, P2>, check these documents
> once: <document list with plan IDs and URLs>. For every row in the attached
> list, find the value for each listed period. Start with the places in
> `raw/blank_pointers.json` for your periods, then search the table store
> (`table_store.py find --grep`) under the row's label, its aliases and the
> names the documents use, then the text sections that state numbers, then the
> documents' picture pages (`image_pages` in the plan). (1) A value found: write it as
> a candidate observation (shared-rules §9 schema) to
> `raw/<agent>-candidates.jsonl` with its locator, including the 4Q,
> full-year and comparative columns. Most grid blanks lie outside the row's
> `applicable_periods`, so the host extends those periods in the register
> (in the register part, then re-merges, when the register came from
> `tools/merge_parts.py`) and then moves the records into `raw/observations/` before `merge`. A rounded deck value for a period with no
> exact value is `value_kind:"approx"`. (2) Not found: write a blank-cell
> reason entry (shared-rules §7 table) naming the documents you checked and
> the sections searched. Cells flagged Q4_GAP, FY_GAP or INTERIOR_GAP need
> an entry that lists the period itself; an EDGE_* cell may instead use a
> row-level before/after entry whose `comparative_checked` names the boundary
> report you read. (3) For a flagged 4Q cell of an
> additive flow, report whether compatible FY and 9M values exist so assembly
> can derive Q4 = FY − 9M in a live formula row (§6); for a stock, the
> year-end value is the 4Q value. Never type a computed number as sourced.
> (4) List every table row, KPI-page line, chart label and sentence quantity
> in these documents that has no model row — name, table or sentence, locator,
> periods shown. Numbers in sentences count: MD&A results discussion (price,
> volume, mix, productivity and cost bridges), release highlight bullets, call
> prepared remarks, and segment margins told as "as a percentage of revenue ... x.xx%"
> in the MD&A of restated annual reports (Cencora: two were explained as before the first
> disclosure although a restated 10-K printed them). List the other quantities of a sentence or table the model
> already uses. The host applies the sourcing.md §2 test to each; this list is
> the omission check, so do not filter it yourself. Read the sections that carry
> these numbers (statements, segment note, revenue disaggregation, RPO/backlog,
> MD&A key metrics and results discussion, 10-K Items 1 and 2, release
> highlights and tables, deck tables and charts, call prepared remarks), not
> whole documents front to back. Write candidates as above, reasons to `raw/blank_cells/<agent>.json`
> (the file name is your reviewer name), and the missing-row list to
> `raw/<agent>.md`. Final message: receipt only.

`grid_audit.py` reads `raw/blank_cells/*.json` directly (`--reasons-dir`), so
the host does not hand-merge agent files; `raw/blank_cells.json` holds the
host's own entries (row-level cadence reasons from the §5 tests, split-row
acknowledgements). A `not_disclosed` cell needs two agent files that both
record it with at least two documents between them: give the same period's
documents and only those cells to a second agent that has not seen the first
agent's output. Once agent files exist, a reviewer named only in the host
file does not count. If the period's work is too large for one agent's
context, split it by sheet group (statements, segments, KPIs, notes), not by
document.
Row-level reasons (annual-only, years before a series started) need one
reader, but must name the documents of the other cadence or the boundary
report (shared-rules §5 tests). Split rows in the worklist are merged into
one row, or acknowledged with `distinct_from` when the definitions differ.
Stop when the audit shows no unresolved cell, or when every remaining cell is
`inaccessible` after the shared-rules §8 recovery routes. If a cell stays
`pending` after the sweep and those routes, stop and ask the user; `finalize`
refuses pending cells in both modes.

## 5R. The places the second search finds — one reader

Row-level reasons need one reader, and nobody reads those cells again. In the Cencora build
`before_first_disclosure` and `after_last_disclosure` explained about 9,900 of 16,212 blanks, and two
International margins stood empty although a recast 10-K the reader had listed prints them. Every build
therefore runs `blank_recheck.py`. It lists a cell when a table prints a number under the row's own name for that
period and no row about the same thing holds it, and when an empty "as printed" percentage has a calculated
twin whose value a document prints. On two finished models it took five seconds each and listed 17 places
(Vulcan, no real gap) and 35 (ASML: three cells were really missing, net bookings in units for FY2021 and FY2022 and
the attrition rate for FY2015). Give all open places to one agent:

> For <COMPANY> (<TICKER>), read the open places of `outputs/RUN/blank_recheck.json`. Each names a cell the model
> leaves empty and a place where a document prints a number that may belong there. Open the place
> (`table_store.py show`, or the sentence in the document's text) with its table title, sub-heading, column and unit.
> (1) The number is this row's, for this period and definition: write a candidate observation (shared-rules §9) to
> `raw/<agent>-candidates.jsonl`, with the comparative columns the same table prints for this row's other blanks. (2) It
> is another segment, definition, unit, period or a note of the same name: add an entry to `raw/<agent>-settled.json`,
> `{"settled": [{"sheet", "row_id", "period", "doc_id", "by": "<agent>", "why"}]}`; `why` says what the number is, in
> one sentence. A restated column counts as printed: when the model keeps the older basis on purpose, `why` says so.
> Never settle a place you did not open. Final message: receipt only.

The host copies the settled entries into `raw/blank_recheck.json` and places the observations through `merge`.

## 5. Verification gates — independent, targeted, reusable

Verification agents follow shared-rules §3: detailed receipts in raw/, final
messages with verdict/count/failing items only. Fresh reviewers are independent
of the collection or mapping they test. A saved review names source hashes,
exact scope, tested row/metric IDs, and findings. Reuse unchanged accepted
receipts; changed sources, identities, values, formulas, mappings, or unresolved
findings trigger re-review of the affected scope. Never interpret hash matching
as proof that a source was semantically reviewed. These are final-completion
gates; they do not prevent `checkpoint` delivery of a mechanically tested
phase whose unfinished reviews are explicitly pending. Retain full-scope
coverage and error reporting for finalization.

**Completeness.** Compare the latest full annual and interim statements and
historical unique/recast/spin-off sources to the evidence-to-workbook mapping.
Check every disclosed line, assigned period, and note coverage schedule. A pure
rename may map to the same analytical row across periods; multiple disclosed
rows within one period may not be collapsed. Missing-but-disclosed means
unfinished work. Review historical unavailable periods against actual financial
exhibits and parent disclosures before accepting no-history conclusions.

**Presentation.** Default to the reviewed continuous analytical mapping of
data-schema.md L1. Independently transcribe source captions/order, then compare
them with stable row IDs, visible labels, and cells from the SAVED workbook:

```
python3 scripts/workbook_check.py model.json "Ticker model.xlsx" \
  --dump-rows "Income Statement" FY2025 --mapped --out raw/actual.json
python3 scripts/presentation_check.py --actual raw/actual.json \
  --expected raw/presentation_expected_FY2025.json
```

The expected manifest's mode is `mapped_continuous`; its reviewed source
occurrence → row ID mapping follows data-schema.md. Check the latest annual,
latest quarter, each distinct material accounting boundary, and changed
historical mappings. Equivalent unchanged periods can share an explicitly
scoped receipt rather than repeated full source transcription. Multiple source
rows mapping to one row within a period, omissions, duplicate targets, or an
unsupported rename fail. Source values, accounting relationships, and growth
comparability have their own checks; a label mapping alone proves none of them.

As part of this same presentation review, inspect every segment's saved row
map against data-schema.md L7. Confirm that all summary segment profit series
also appear on the corresponding detail page with matching applicable periods,
units, definitions and values; summary links reference the canonical homes.
Check that the first financial section reads revenue → disclosed expenses →
company-disclosed segment profit measures → matching margins, followed by other
financial schedules and then operating KPIs. Verify that lines whose definition changed stay on one
row with correct `definition_changes` periods and recast sources, that new
breakdown rows sit next to related revenue rows, and that no components are
double counted and no growth or margin mixes two definitions. These
are layout/mapping checks over accepted data: the generic assembly-order
script alone does not establish segment financial completeness. The existing
source/identity review must verify actual names and definitions, disclosed
adjustments and the margin denominator, including same-name definition changes
and any claimed equivalence between renamed measures. Multiple disclosed
measures, or a measure that changes kind, need distinct rows; no EBITDA default, forced equivalence or mixed-basis
profit aggregation is permitted. Scripts check the supplied identities, units
and periods; they do not establish that the company's definition was understood
correctly. Reuse source reviews for unchanged evidence; fix placement and affected formulas without
restarting discovery or adding a separate review workflow.

Where the user explicitly wants an as-filed view, use the existing
`filed_order_required` mode; classified IFRS source-view BS transformations
use `us_bs_order_required`. Do not invent undisclosed current/non-current
classifications. Preserve the disclosed layout and record the unresolved
transformation, continuing all unaffected work.

**KPI parity.** A fresh reviewer checks the accepted recurring-metric list and
independently tests for omitted qualifying metrics in a bounded set of the latest
release, deck, supplemental package/IR workbook, the latest call prepared
remarks, the current standing investor presentation, the latest investor day,
and annual MD&A, Items 1 and 2 plus segment note. Inspect the relevant sections
and reuse evidence of category absence. The reviewer also reads the disclosure
inventory (`raw/disclosure_inventory.json`) and `raw/candidate_decisions.json`:
every `excluded` decision needs evidence in its note, and an exclusion of a
KPI-table item, a sibling of an admitted quantity, or a quantity the prepared
remarks give each quarter needs a strong reason or the user's agreement. A weak
exclusion fails parity; sample `matched` items to confirm the match is the same
measure. Apply sourcing.md §2, including distinct-period
recurrence, annual/discontinued series, and an evidenced new regular measure.
Match the in-scope observations to canonical IDs and aliases; review identities,
cadence, kind, units, active periods, and missing observations as well as missing
rows. Check relevant event/definition bridges and nonactual context in their
separate homes without turning them into recurring KPI obligations. The
latest-document pass is a sample, not full historical certification. Test
historical recurrence and discontinued-series coverage through existing source
receipts and targeted independent review, including a specific transcript-only
or investor-day disclosure where relevant. A known omitted recurring metric
requires correction; a newly encountered one-off number does not fail parity or
restart discovery. No unconditional historical-document re-read is required when
accepted hashes, scopes, and mappings are unchanged.

**Coverage.** Run `coverage_check.py raw/ --policy evidence_complete` for accepted KPIs
and the separate note register/coverage described in shared-rules §7. Report
numeric fill and evidence resolution separately with the accepted denominator.
The KPI denominator contains only accepted recurring actual identities and their
justified periods; one-off context, unaccepted candidates, and unplanned archive
documents do not enter it. Change the accepted key set only for an evidenced
scope correction, not to remove difficult missing cells.
Validated source-labeled ranges/bounds use text homes and no midpoint.
Confirmed N/D counts as resolved evidence; inaccessible sources remain limited;
pending, unknown source keys, or missing known disclosures prevent completion.
This gate measures the register against itself. It cannot show a cell the
build never planned; the grid audit below does.

**Grid audit.** Run `grid_audit.py` (§5A) on the final saved workbook. Report
grid cells, populated, blanks explained by reason, and unresolved. Complete
delivery needs status `pass`; limited delivery accepts `limited` (inaccessible
evidence only). The KPI parity reviewer also reads the Blank Cell Audit sheet.
It opens one named document for every `in_other_row`, `distinct_from`,
`user_excluded`, `not_applicable` and `no_item_this_period` entry (the reasons
that need the least evidence) and for a sample of at least five row-level
cadence and before/after reasons across sheets, and confirms each holds. One
wrong reason fails parity and sends that reason type back to the sweep for
every row that uses it.

**Accepted cell mapping.** Check every registered actual applicable cell,
including N/D/inaccessible/pending, against the saved workbook's headers,
stable row ID, label, and value/text. Non-core context kept in research notes is
outside the accepted register and creates no missing-cell obligation. If the
user's scope calls for a nonactual series accepted into the register, its applicable
periods must map, including pending guidance as blank and blocked;
legacy subset fallback checks actuals plus sourced nonactual observations.
Keep nonactual homes visibly separate. Use:

```
python3 scripts/cell_mapping_check.py raw/ "Ticker model.xlsx" \
  --model model.json --require-notes
```

When a mapped cell is a formula and its cached result is unavailable, pass
`--evaluated recalculated.xlsx` for the disposable real-engine copy; the
formula and saved inputs across worksheets must still match; an unrelated
or stale recalculated copy cannot supply the cache.
`raw/workbook_cell_map.json` entries contain
`metric_id`, `period`, `sheet`, `row_id`, `expected_value`, `status`, and
optional `value_kind`. Exact/approximate expectations are numeric; range/bound
expectations are the original `reported_text`; missing-status cells remain
blank. Approximate qualifiers must be visible in the saved row note or cell
comment. This gate cannot certify source completeness by itself.

**Financial and saved-file verification.** Run:

```
python3 scripts/verify_model.py model.json "Ticker model.xlsx"
python3 scripts/workbook_check.py model.json "Ticker model.xlsx" \
  --record raw/verification_record.json --recalc-scan
```

Inspect the populated reconciliation rows in the real-engine recalculated
copy and scan all ordinary formula results for errors. A missing engine is a
reported limitation, never claimed verification. Deliver the original whose
hash was tested, not the disposable recalculated copy. Different source
vintages are not sufficient to waive a failed financial identity. Fix a
wrong reference, missing operand, aggregation overlap, sign, or unit first.

**Source spot-check.** Independently review stable source values and identity
before or in parallel with assembly when that saves time; bind the findings to
the final saved cells after structural/financial checks pass. Verify the six largest IS lines and all five per-share rows in the latest FY
and quarter; five BS and five CF lines for those periods; revenue and net
income in each restated/stub period; revenue, net income, and assets in two
mid-window years; each segment's latest annual/interim revenue; three BS note
components; up to five latest-quarter KPIs and three earliest-disclosed KPI
values from the accepted recurring list. If fewer are applicable, check all
available qualifying cells and state the smaller sample; do not admit new metrics
or invent quarterly expectations to meet the sample count.
Use source documents distinct from the transcription source when available;
companyfacts sourced from the same filing is corroboration, not a distinct
company document. Clearly label same-document witnesses. Reuse an independent
latest-deck parity receipt rather than repeating the same deck scan. A source
range/approximation must match its disclosed representation, not a fabricated
point. Record sheet, row ID, period, source value/text, workbook value/text,
source/locator, witness relationship, and MATCH/MISMATCH/N/D. Investigate and
resolve mismatches; preserve original findings and an explicit correction trail.

**Final binding and visuals.** Rebind unchanged source-value reviews to the
final saved row IDs only after verifying economic content and source mappings
are unchanged. Metadata or row-location changes require mapping/layout checks,
not full recollection. Changed formulas require dependency and real-engine
checks. Inspect limited meaningful ranges of financial faces, notes, segments,
units, gaps, and Cover/Sources. Confirm a clean sell-side model presentation:
stable statement/segment rows across years, clear subtotal hierarchy, consistent
annual/quarter columns and number formats, readable units and basis notes, and
no clipped labels or oversized provenance text in the analytical grid. Segment
financial lines must read continuously before operating KPIs; visually
spot-check a detailed segment's actual profit measures and any changed revenue basis
inside the same financial section after the full segment row-map review.
Definition changes stay on one row with the earlier-definition periods shaded and
explained (data-schema.md L1); new rows only for new business lines, measures of a
different kind, and newly disclosed components. Do not render an entire enormous hidden-note
column; a preview adapter must not modify the delivered workbook. Freeze the
final file and execute the finalization contract in execution.md.

## 6. Statement transcription from filings with FocusAlpha checks

Use this template for the statement lines and periods that row_fill.py (§0)
left open. The slice names them; the agent does not transcribe a statement
again that the script has filled. Without any data feed the script still finds
the rows, and every number goes through a reader (template 0B). The sourcing
rules below are the same either way.

FIRST build the document plan (shared-rules §6): every 10-K/10-Q needed
so that each requested period of each statement has an assigned source,
plus the releases that supply Q4 cross-checks and non-GAAP/KPI tables.
Statements are transcribed only from the FULL statement presentations
the document plan assigns under sourcing.md §1 — 10-K/10-Q and
20-F/6-K, full-presentation recast 8-K exhibits, registration
documents (S-1, Form 10, S-4, debt prospectuses), and home-market
statutory reports for non-SEC issuers. Condensed releases do not replace
available full statements. The sole current-period exception is sourcing.md §1's
just-announced period whose full filing is not yet available; label that period
as preliminary/condensed with its missing detail and do not call it a complete
full-statement spread. This transcription inherits the canonical sourcing policy and
the accepted document plan; it never narrows required financial scope. Then
prioritize transcription over the six statement × period-block slices, split
into bounded ≤~6-filing sets per shared-rules §1, alongside required §4
perimeter decisions. Other research uses spare capacity or follows a first
saved workbook. Land reviewed document/table chunks and run a `core`
checkpoint as soon as usable; do not wait for all six slices, inventory agents
or note-detail work to finish. Transcriber template, filled once per document set:

> Transcribe <COMPANY>'s (<TICKER>) as-reported <statement>, fiscal
> <periods>, from the full-presentation source documents the plan
> assigns for these periods (sourcing.md §1). For SEC filers the usual
> entry point is the filing index:
> https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&ticker=<TICKER>
> — for others, the home regulator or the company's IR archive.
> Rules: every line item exactly as filed, filed order, filed labels;
> note the units used in each filing; for years restated in later
> filings use the authoritative compatible filed view and flag it; earlier years
> come from older 10-Ks (a 10-K carries 2 BS years and 3 IS/CF years).
> Return CSV: line_item, then one column per period, then a source
> column (filing + URL). No derived rows, no omissions.

**Research vs assembly — two stages, two rules.** RESEARCHERS only
transcribe: exact disclosed values, period lengths (3M / 6M / 9M /
FY / cumulative), units, source references, and each figure's FILING
VINTAGE — never a derived number. ASSEMBLY may then derive
standalone quarters for ADDITIVE FLOW measures (income-statement and
cash-flow lines) when the inputs share accounting scope, definition,
period structure, and presentation/restatement basis:
Q2 = 6M − 3M; Q3 = 9M − 6M; Q4 = FY − 9M. Every derived cell records
its inputs, each input's exact period, source locator and filing vintage,
and a derived flag in
the row `note` (e.g. "derived: FY2024 10-K − 9M 3Q24 10-Q, same
restated basis"). NEVER apply period subtraction to balance-sheet
balances, EPS, weighted-average shares, or ratios — balances are
point-in-time, and per-share/ratio figures do not difference. Where
compatible inputs do not exist, retain the missing operand and its reason
rather than estimating. Quarter assembly must consider the UNION of current
and prior source row identities, including rows disclosed only in the prior
cumulative period. Omission is not zero. Never mix a newly aggregated "other"
line with components already included in it. Use a directly disclosed full
quarter presentation when eligible before constructing a difference.
Attempt the derivation for every additive flow row on the IS, CF, segment and
KPI sheets that shows 1Q–3Q values, including segment note lines and revenue
disaggregation lines; there is no Q4 10-Q, so the 4Q column is otherwise left
blank. The same pattern applies in every source mode, not only this section,
and to year-to-date figures in any venue: a deck or call that gives a measure
"through Q3" or for the first nine months gives a YTD series, which goes on a
YTD-as-filed row with the quarters derived from it. Keep one YTD-as-filed source row with its own metric_id: 3M, 6M and
9M from the 10-Qs and the 10-K's 12M in the 1Q–4Q columns (offsets work
inside the quarterly sequence, while a reference to the FY row would read the
blank 4Q cell of that row). Keep that YTD row in a supporting section of the
sheet (mark it `"period_basis": "ytd"`, and group or collapse it). The
standalone 4Q goes INTO the face row itself, so the face statement, its
subtotals and its growth rows have a 4Q value: give the 3M face row an input
`period_expr` for the 4Q columns, e.g. `"period_expr": {"4Q24":
"{rev_ytd}-{rev_ytd@-1}", "4Q25": "{rev_ytd}-{rev_ytd@-1}"}` (strict: every
operand present; black font with a "Derived" comment; allowed only on
`measurement_type: "flow"`). For a cash-flow line printed only as YTD, the
face row derives every quarter: `{cf_ytd}` at 1Q, `{cf_ytd}-{cf_ytd@-1}` at
2Q–4Q. A derived cell is filled, so it needs no blank-cell reason. If the YTD
row changed definition between the two periods, the derived cell shows
"n.m." (data-schema.md L1). Never type the difference as a sourced number. A
4Q cell that cannot be derived or sourced from the Q4 release needs a
cell-level grid-audit reason.

**Vintage selection and reconciliation.** Restated views and
original filings can legitimately disagree; the model is never
required to match both. Select ONE authoritative vintage per period:
the authoritative compatible view disclosed by the research cutoff,
preferably the latest explicit restatement within that SAME basis. Newer
publication alone cannot override a different perimeter or aggregation.
Reconcile the model to THAT vintage; where an older filing (the
original year-N 10-K) differs, footnote the restatement on the Cover
(what changed, which filing restated it) rather than failing the
tie. verify_model enforces this on rows marked `measurement_type: "flow"`
(assemble copies it from the register; YTD rows carry `period_basis: "ytd"`):
the quarters must sum to the year within rounding, or the row carries
`q_to_fy_exempt` with the reason (data-schema.md row options). Require
quarterly-to-annual reconciliation whenever the figures
have compatible reporting scope, periods, definitions, and
presentation/restatement basis, even if sourced from different
filings — different filing vintages ALONE do not waive the check,
and do not by themselves prove a restatement. Investigate every
discrepancy; treat it as a restatement difference only when the
disclosures support that explanation, and record the affected
figures, their sources, and either the reconciliation bridge or the
unresolved limitation. On the filings-only path, budget more time and
say so to the user.

## 7. Data hygiene between steps

- Save each completed source chunk under `raw/` before its assembly. Accept
  immutable subreceipts and atomically landed reviewed JSONL without waiting
  for the parent assignment; the assembler reads files and never retypes
  numbers. Run `model_pipeline.py progress` after each completed chunk.
- Run `count_check.py` on each new/changed research receipt. Persist its
  hash and result; do not recursively re-check every historical receipt after
  every small update.
- `python3 scripts/coverage_check.py raw/ --policy evidence_complete` —
  computes the separated progress measures of shared-rules §7 from
  `document_plan.json`, `kpi_register.json`, and `kpi_coverage.json`;
  blocks final completion on any pending cell. Full-scope coverage remains
  visible while `checkpoint --phase core|supporting` tests and saves its
  isolated phase; pending supporting work does not suppress the first file.
- Assemble model.json WITH A SCRIPT that maps raw JSON → schema (id
  generation, unit normalization, label pass-through, document order
  preserved). Hand-typing 30 rows × 23 periods is how transcription
  errors happen.
- Keep `raw/provenance.json` mapping row id → source URL; it feeds the
  Sources tab.
