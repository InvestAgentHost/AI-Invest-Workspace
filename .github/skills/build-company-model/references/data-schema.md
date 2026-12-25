# model.json schema and statement-layout rules

One JSON file describes the whole workbook; `scripts/build_workbook.py`
renders it deterministically (layout, colors, formulas, checks, row
heights), and `scripts/verify_model.py` re-computes every formula from
the raw values to prove the tie-outs before anyone opens Excel. Your job
is to assemble a correct model.json — the scripts handle presentation
mechanics. This file is the single authority for how statements are
laid out: one continuous row per line item with reviewed source mappings,
definition changes marked on that row (L1), classified IFRS block order,
and workbook conventions.

## Top level

```json
{
  "company": {
    "name": "Microsoft Corporation",
    "ticker": "MSFT",
    "companyKey": "NASDAQ_MSFT",
    "currency": "USD",
    "units": "$ in millions except per-share data",
    "fye": "June 30",
    "model_date": "2026-08-03",
    "latest_reported": "4Q26 (quarter ended Jun-30-2026)"
  },
  "periods": {
    "annual":    [{"label": "FY2016", "end": "Jun-16"}, "... 11 entries, oldest → newest"],
    "scrap_cols": 5,
    "quarterly": [{"label": "1Q24", "end": "Sep-23"}, "... fiscal 1Q24 → latest reported"],
    "interim_per_year": 4
  },
  "sheets": ["... see below, in tab order"]
}
```

- **Currency amounts** are millions of the reporting currency, converted
  once at assembly with the raw unit and factor retained. Operating counts,
  volumes, hours, capacity, percentages, ratios, and per-share measures retain
  appropriate disclosed units; do not apply a monetary scale rule to all KPIs.
  The EPS share-count block explicitly uses millions of shares. Approximate
  source figures retain their qualification; disclosed ranges/bounds use a
  text/table home and never a fabricated scalar midpoint.
- Period labels are the company's own fiscal labels (`FY2019`, `3Q25`).
  They are the keys of every `values` map — a typo orphans the whole
  column, so generate labels and values from the same list in code.
- Layout is fixed: labels in column A, annual block starts at column C,
  then `scrap_cols` blank scratch columns, then the quarterly block. Rows
  1–4 are title/units/period headers; panes freeze at C6. The default
  window (11 annual fiscal years; quarterly fiscal 1Q24 → latest
  reported; 5 scrap columns) and the annual-left / quarterly-right
  arrangement are fixed unless the user asks for different ones.
- The look belongs to the scripts: `scripts/look.py` holds colours, fonts,
  widths and title rules, `build_workbook.py` draws with them. 15 pt rows, 10 pt
  gaps, one label column width (55) on every period sheet. Labels never wrap. The
  builder shortens a long one by rule: a bracket that three quarters of a section share
  moves to the section band, and a label too long for its column loses its
  bracket to the hover note (never a unit). So write the FULL label; the full text stays in model.json and on
  the hidden sheet `_Model Labels`, which every checker reads. Never hand-format the output — fix the JSON and
  rebuild; `workbook_check.py` verifies the saved file.

## Statement sheets

```json
{
  "name": "Income Statement", "short": "IS", "kind": "statement",
  "blocks": [
    {"title": "Income statement", "basis": "As reported, consolidated", "rows": [
      {"id": "rev_prod",  "label": "Product",           "type": "input", "indent": 1,
       "values": {"FY2016": 61502, "FY2017": 63811, "1Q24": 15535}},
      {"id": "rev_svc",   "label": "Service and other", "type": "input", "indent": 1,
       "values": {"FY2016": 29858}},
      {"id": "total_rev", "label": "Total revenue",     "type": "subtotal",
       "children": ["rev_prod", "rev_svc"], "key": true},
      {"label": "% growth y/y", "type": "growth_yoy", "of": "total_rev",
       "id": "rev_yoy", "fmt": "pct", "memo": true, "indent": 2},
      {"type": "spacer"}
    ]}
  ]
}
```

Block-level fields: `title` — short, in normal case, no number and no sheet name
("Profit per ton"); `basis` — its unit and source ("US$ per ton, 10-K Note 15"), shown small
beside the title (give `""` when there is nothing to say; a title without
`basis` is split by rule, for older layouts); optional `role` — `"filed"` (default: the
rows are the filed statement, i.e. the face statement)
or `"analysis"` (per-share block, non-GAAP bridge, margins,
working-capital days, and any other supplementary analysis — never
part of the filed manifest); optional `display` (below); and optional
`periods`
(`{min_label, max_label, min_q, max_q}`) — the period columns a FILED
block is the filed statement for. When a sheet carries more than one
filed block (only legacy models carry era blocks — new builds do not,
see L1), every filed block needs an explicit `periods` span so each reporting period maps to exactly ONE filed
block — that mapping is what `workbook_check.py --dump-rows` and the
presentation gate use. Spans have SEPARATE annual and interim sides
(see the span rules under sheet options below), because worksheet
column position is not reporting-period order: an era that ends at
FY2024 usually also filed the 2024 quarters, so its block takes
`{"max_label": "FY2024", "max_q": "2Q24"}` and the face block takes
`{"min_label": "FY2025", "min_q": "3Q24"}` (or the source-established
boundary). This describes legacy era blocks only: new builds keep one
continuous face and mark definition changes on the row (L1).
Individual rows inside a filed block may carry
`"role": "analysis"` for interleaved analytical rows (a "% of
consolidated revenue" memo, say) so they never rely on memo formatting
alone to stay out of the filed comparison. Analytical content is kept,
never deleted to make a gate pass, and never added to the filed
manifest.

**Sections and display roles — how blocks render.** Every top-level
block is ONE numbered section: a single title band, then its rows;
`"contents": true` adds a compact clickable index of the sections at
the top. Sections are for GENUINELY DIFFERENT schedules — the
complete face statement (one section), per-share data, each non-GAAP bridge, ratios, each KPI group. "One
section" means one complete face statement, never one section per
accounting stage: within the face, revenue, costs, operating profit,
non-operating items, taxes, and net income run as one continuous
sequence, distinguished by `label` caption rows (subordinate headings
such as "Operating activities" or "Current assets" belong INSIDE the
statement), indentation, bold key totals, and horizontal rules —
never as separately numbered Revenue / Expenses / Other-Income /
Profit sections. Classification follows the block's PURPOSE and is
POSITION-INDEPENDENT — where a block currently sits never changes
what it is, so the assembly-order check can honestly validate where
it sits. A sheet that carries only supporting note schedules sets
`"notes": true` (sheet-level; the documented BS-Detail short `BSD`
identifies the notes sheet on its own — see L5) and every block on
it classifies `"schedule"`, whether the note is annual-only,
quarterly, or mixed-frequency, open-ended or capped; that declared
purpose — never block order — is the only thing that switches the
era/statement inference off. Monthly blocks (below) are always
schedules. On ordinary statement sheets (IS, BS, CF, segment P&L)
the renderer derives each block's role (explicit `"display"`
overrides): `"statement"` = a filed block with an open span — the
face; `"era"` (legacy models only — L1) = a closed filed block on a
sheet that also carries a face — its own dated section with rows outline-grouped
(collapsible); `"schedule"` = everything else. verify_model's
assembly-order check then enforces the REQUIRED order — statement,
then eras, then supporting schedules — and FAILS an era placed
before its face or a schedule interrupting the statement. Revenue
disaggregation, supplementary analysis, and non-GAAP reconciliations
stay OUTSIDE the main statement so they never interrupt its flow.

`interim_per_year` (default 4) declares the interim cadence of the
quarterly block: 4 for quarters, 2 for semiannual halves. Both the
builder's `growth_yoy` and verify_model compare each interim period to
the SAME period one fiscal year back (4 columns back for quarters, 2
for halves); the first fiscal year of the block shows no y/y value
because no comparable period exists.

When the company prints the growth rate for those first periods (a release
headline "sales up 12%", a 10-K sentence on segment or channel growth), keep it:
add an `input` row "<metric> % change y/y (as printed)" with its own
`metric_id`, `unit: "percent"` and `applicable_periods` limited to the periods
where the calculated row has no prior-year base, placed directly under the
`growth_yoy` row, with `"printed_growth_of": "<growth row id>"` (the grid
audit skips this partial-by-design row). The calculated row keeps its formula
everywhere else. Never type a printed rate into the `growth_yoy` row.

`short` must be unique per statement sheet — it is the cross-sheet
reference prefix. Suggested shorts: `IS`, `BS`, `BSD` (balance-sheet
note detail), `CF`, `SEG` (summary), `S1`, `S2`, … (per-segment sheets).

### Row types

| type | required fields | renders as |
|---|---|---|
| `input` | `values` {label: number} | blue hardcode (as filed) |
| `subtotal` | `children` [row ids, same sheet] | `=id1+id2+…`, black, bold, accounting rule |
| `calc` | `expr` (opt. `expr_q` for quarterly cols) | black formula |
| `growth_yoy` | `of` (row id); optional `"mode": "log"` (+ `"negate": true`) | `=cur/prior−1`, or with mode log `=LN(cur/prior)` ("n.m." when either value is zero or negative; negate flips the sign, e.g. share count in the EPS bridge); prior = 1 annual col / `interim_per_year` interim cols back; first cols blank (a printed first-year rate goes on a separate "% change y/y (as printed)" input row); "n.m." when the prior is zero or the sign changes; a comparison across a definition change uses the first-reported value or shows "n.m." (L1) |
| `link` | `ref` `"SHEET:row_id"` | green cross-sheet formula |
| `check` | `expr` that should equal ~0 | grouped and collapsed; small and grey when passing, red bold when \|value\| > its tolerance (default by `fmt`, L3); counted in the row-5 summary |
| `label` | `label` only — never `values` | filed caption line (e.g. "Revenues:"), column A only; part of the filed manifest |
| `monthly_rollup` | `of` (monthly-block row id, same sheet), `agg` (`"sum"`/`"eom"`), `map` {grid label: [month labels]} | live formulas into a monthly block's cells (rules below) |
| `spacer` | — | blank row |

**Monthly blocks — the supported path for monthly KPIs.** A block
with `"months": ["2025-01M", "2025-02M", …]` (the company's monthly
disclosure labels, in order) renders on its OWN month-column grid: a
header row of the month labels directly under the section band, so
the columns can never be misread against the fiscal-year grid, and
its rows' `values` key on those month labels. Disclosed monthly
values are PRESERVED exactly in the saved workbook (workbook_check
compares every month cell). Monthly blocks hold `input` rows (plus
`label`/`spacer`) only and are always supporting schedules — never a
face, an era, or a `--dump-rows` candidate. A monthly row's id can
only be read through a `monthly_rollup` row; a `{token}` reference
to it is an INPUT ERROR (its columns are months, not periods).
Quarterly roll-ups are TRACEABLE live formulas on the fiscal grid:
`{"type": "monthly_rollup", "of": "<monthly row id>", "agg": "sum",
"map": {"1Q25": ["2025-01M", "2025-02M", "2025-03M"], …}}` — `sum`
for additive flow measures; `eom` takes the LAST mapped month's cell
(the period-end observation for stock measures such as fleet counts
or backlog); ratios are never rolled up directly — recompute them as
`calc` rows over rolled-up components. A monthly observation is
never presented as a quarterly observation. Off-grid period keys on
ORDINARY rows (a month label, an out-of-window year) are INPUT
ERRORS in the builder and FAILs in the verifier — disclosed values
are never silently discarded; route them through a monthly block, a
table sheet, or a corrected label.

**Display style (`style`) — presentation semantics, SEPARATE from the
calculation type.** A reported total transcribed as an `input` must
still LOOK like a total, and hierarchy never depends on the bold label
alone — the numeric cells across annual and interim columns carry the
same treatment. Values: `detail` (regular weight, indented per
`indent` — the default), `category` (restrained bold caption inside
the statement — the default for `label` rows), `subtotal` (bold, thin
top accounting rule — the default for `subtotal` rows; use it on
disclosed intermediate profit lines whatever their calc type), `total`
(bold, thin top + double bottom rule — major totals and final
profit/cash/balance lines: net income, total assets, ending cash),
`memo` (smaller and grey — ratios and growth memos). Calc-type
colors are unchanged underneath: blue hardcodes, black formulas, green
links; growth below zero is dark red (not on Cost Structure, `"plain_growth": true` on a sheet).

**Key totals (`"key": true`)** get a light fill across the row, so the eye finds them first. Mark the
rows an analyst looks for, at most six per section: total revenue, gross
profit, operating income, net income, EPS, adjusted EBITDA; total assets, total liabilities, total equity; cash from
operations, free cash flow; segment revenue, segment profit, volume, price and profit per unit. A sheet
without any mark gets rows with style `total` and the rows named in the analysis and cover specs. Emphasize the company's ACTUAL accounting relationships — never
invent gross profit, operating profit, EBITDA, or segment-cost
subtotals the company does not disclose just to complete a
familiar-looking template.

Optional on any row: `fmt` (`num` default, `num1`, `ps`, `ps3` (three
decimals, e.g. per $1 of revenue), `ps4` (four), `pct`, `pct2` (two decimals, 1.16%, for a margin the company prints
that way), `x`, `txt`), `style` and `key` (above), `bold`, `memo`, `indent` (1 for
components, 2 for memos), `border_top`, `note` (source / basis text
written into column B, which renders collapsed and expandable),
`group: true` (collapsible detail row via Excel outline, left open),
`collapsed: true` (grouped AND collapsed — e.g. former line items),
`definition_changes`, `same_basis_as` and `basis_memo_of` (definition
changes on a continuous row — L1), `metric_ids` (pipeline layouts: one
source identity per definition on one row — L1), on `input` rows
`period_expr` {period: formula} for a DERIVED cell inside a source row
(e.g. the face row's Q4 = FY − 9M of an additive flow; black font with a
"Derived" comment; assemble allows it only on `measurement_type: "flow"`),
`measurement_type` (`flow` / `stock` / `rate`; assemble copies it from the
register) and `period_basis: "ytd"` (interim columns hold year-to-date
values) — together these drive verify_model's quarters-to-year check: on a
`flow` row that is not YTD, the quarters of a fiscal year must sum to the
year within rounding (4 × the row's check tolerance) whenever all are
present on the same definition; a real difference needs
`"q_to_fy_exempt": {FY label: reason}` (a filing vintage alone is no
reason); on `calc` rows `positive` (tokens the formula divides by: the cell
shows "n.m." when any is zero or negative, never a #DIV/0! or a ratio of two
negatives); on log-mode `growth_yoy` rows `gate` (tokens of the other factors
of a product: the cell is blank when a gate is blank and "n.m." when a gate
is not a positive number in both periods, so a bridge never shows some parts
and not others); on `check` rows `tolerance` (L3), `required_where` (a row token:
the check must be evaluated wherever that row has a value, or verification
fails — so a missing operand cannot hide behind "not checked") and
`expect_nonzero: true` (a reconciliation that legitimately carries a
value — styled amber and exempt from the red alarm and from
verify_model's tie enforcement), and the span options `min_label` /
`max_label` / `min_q` / `max_q` — period labels bounding the columns
this row is written to and evaluated in (rules below).

Sheet-level options: `"contents": true` inserts a compact clickable
index of the numbered sections at the top of the sheet — short with
a properly assembled sheet, since the whole face statement is one
entry. `"notes": true` marks a sheet that carries only supporting
note schedules (BS Detail): every block classifies "schedule"
regardless of period cutoffs (see the sections paragraph and L5).
Set it on EVERY sheet of supporting schedules (equity and debt notes, capital
returns, tax): the grid audit accepts `no_item_this_period` only on
statements and on sheets marked `notes`.
Both scripts account for the rows the contents consumes
(`sheet_plan` in build_workbook.py is the single placement
authority).

**Span rules (rows and block `periods` alike).** Spans have SEPARATE
annual and interim sides, because the worksheet lays annual columns on
the left and quarterly/half columns on the right — column position is
NOT reporting-period order, and a single min/max over combined column
order would wrongly put old quarters (1Q24) "after" every annual label.
`min_label`/`max_label` take ANNUAL labels only and bound only the
annual columns. `min_q`/`max_q` take interim labels only and bound only
the interim columns. Interim columns with no `min_q`/`max_q` are
included when the span has no `max_label` (an open-ended disclosure
runs to the present) and EXCLUDED when `max_label` is present with no
q-bounds (annual-only notes; an era whose quarters all belong to a
later window). So: an annual-only FLOW note carries `max_label` at the last
annual label and nothing else; an annual-only STOCK (balance) row instead
takes `applicable_periods` = its annual labels plus each 4Q label, because
the year-end value is also the 4Q observation (shared-rules §5 test 5); a KPI disclosed only from some year
carries `min_label` (and `min_q` if its quarters start mid-window); an
era block that filed FY2024 and the 2024 quarters carries
`{"max_label": "FY2024", "max_q": "2Q24"}` on the block and its rows.
The builder rejects an annual label given as `min_q`/`max_q` and an
interim label given as `min_label`/`max_label`. Out-of-span columns
stay truly blank, and formulas/checks over spanned rows evaluate only
in-span — so era checks stay live where they apply instead of failing
everywhere else.

**Setting the interim boundary is the MODELING AGENT'S job, from the
source disclosures — never the user's, and never inferred from the
annual bound.** For a change handled by additional rows, set those rows'
annual/interim bounds from the actual disclosures and keep the face continuous.
The same applies to `old_basis_through_q` in a definition change: the
interim filings show which quarters the company restated. Record which
filing established each boundary in STATE.md. Missing or ambiguous
boundaries can never silently assign
a period to the latest era: a transcribed value at a period outside
its row's span, or outside its filed block's `periods` span, is a
BUILD ERROR — build_workbook.py refuses to build (values are never
silently dropped), verify_model.py independently fails the same
contradiction, and workbook_check.py reports it as an input error.
Generation and verification share one span authority
(`Layout.spec_in_span`), so the era that holds a value in the built
file is always the era the checks test it against. Expression evaluation mirrors
Excel: blank cells count as 0 in arithmetic, and a column whose every
referenced token is blank counts as not populated.

Also set `company.requested_annual_years` (e.g. 11) so verify_model.py
can enforce the annual window.

### Expressions

`expr` strings reference rows by `{row_id}` (same sheet) or
`{SHORT:row_id}` (cross-sheet), with optional `@-n` for n periods back
**within the same annual or interim sequence** — an annual column's
`@-1` is the previous annual column, an interim column's `@-1` is the
previous interim column. Builder and verifier both enforce this: an
offset never crosses into the label/notes column, the scratch columns,
or the other period block. Where the sequence has no such predecessor
(the first annual column; the first `n` interim columns), the whole
cell is UNAVAILABLE and stays blank — in the saved workbook and in the
Python re-computation alike — rather than referencing across a
boundary. Examples:

```
"{gross_profit}/{total_rev}"                       gross margin
"{ta}-{tl}-{te}"                                   balance check
"{ar}/{IS:total_rev}*365"                          DSO on annual columns
  with "expr_q": "{ar}/{IS:total_rev}*91.25"       DSO on quarterly columns
"({cash_end})-({BS:cash_sti})"                     cash walk tie
"{nopat}/(({ic}+{ic@-1})/2)"                       return on average capital
```

Every `check` row needs an `id` (verify_model evaluates by id).

**Period-specific mapping and comparability.** `period_expr` overrides a
calc/check row's `expr`/`expr_q` by period; `period_ref` overrides a link's
`ref` by period. For example, `{"period_expr":{"FY2020":"{legacy_total}"}}`
or `{"period_ref":{"FY2020":"IS:legacy_total"}}` preserves the correct
historical source home. Explicit null means skip that period. Bounds still
apply; these hooks do not make an out-of-scope value comparable.

`comparable_prev:{"FY2025":false}` and
`comparability_reasons:{"FY2025":"new perimeter without recast"}` on the
source or growth row suppress that period's YoY comparison and explain the
break in the saved cell comment. Use source-supported flags at fiscal,
transaction, definition, or measurement boundaries; never show mechanically
computed growth across an unsupported comparison.

Calc/check rows can specify `missing_policy:"strict"` to require every
operand to be numeric, or `"zero"` for explicitly justified zero treatment.
Legacy default behavior remains for compatibility; defaulting a genuinely
missing source operand to zero is not permitted in new model assembly.
An all-missing calculation remains blank. For financial reconciliations and
quarter derivations, use strict semantics or compatible direct controls so a
missing component cannot masquerade as a valid partial total.

**Missing-value semantics (generated formulas ≡ Python evaluator).**
Four states are kept distinct: a disclosed numeric ZERO (a value —
it computes); MISSING information (blank cell); a period OUTSIDE a
row's span (structurally blank); and an UNAVAILABLE result, which
renders as the empty string `""` — the deliberate missing-data
marker. The guards: `growth_yoy` is unavailable when the current
value is missing (never a fabricated −100%) or the prior value is
missing or zero (never an invented percentage); a genuine current
zero over a valid prior still shows −100%. A `link` preserves source
unavailability (`""`, never a displayed 0); a genuine 0 passes
through. A `subtotal` with ALL components blank is unavailable; with
some components present the legacy subtotal mechanism computes their sum.
That behavior is safe only for structurally non-applicable components or
confirmed zeros, not unresolved disclosed components. New assembly must use
strict period-specific calculations or reported total controls where source
inputs are incomplete; retain the independent component check and gap note. A monthly `sum` roll-up requires EVERY mapped month (a
partial sum never masquerades as the quarter); `eom` requires only
the period-end observation. Plain `calc` rows rely on their SPANS
for applicability — no blanket IFERROR anywhere (it would hide real
failures); residual error values are caught by
`workbook_check.py --recalc-scan`, which recalculates a disposable
copy with a real engine and fails on any #REF!/#VALUE!/#DIV/0!/
#NAME?/#NUM!/#N/A in ordinary formula cells (the `""` marker is
deliberate and passes).

## Table sheets (Cover, Sources)

A cell is a scalar or `{text or value, fmt, bold, url, comment, wrap, span, align, indent, style}`. `style`: "subtotal", "total",
"check" (the row is folded), "memo", "small", "link", or "above" / "within" / "below" / "problem" for a coloured result. The first
cell gives the look of its row with `"row"`: `"band"` (numbered section, dark), `"group"` (sub-heading, light), `"head"` (column headers),
`"key"` (total). An empty row is a 10 pt gap. Typed numbers are blue without being told; `url` starts with http or `#'Sheet'!A1`. No fill
colours in the JSON. A table that marks nothing still gets its headers by rule.
Optional sheet keys: `units` (the line under the title), `freeze`, `filter_row`, `about` (its line on the Cover), and `check_summary`
{"cell": "A4"}: the cell whose formula reads "Checks: all 88 check cells pass"; the Cover then
counts this sheet and turns red when the text says anything else.

```json
{
  "name": "Sources", "kind": "table", "col_widths": [22, 12, 14, 95],
  "table": [
    [{"text": "Type", "row": "head"}, "Period", "Filed", "Link"],
    [{"text": "Annual reports (10-K)", "row": "group"}],
    ["Annual Report", "FY2026", "2026-07-30",
     {"text": "10-K (SEC)", "url": "https://www.sec.gov/..."}]
  ]
}
```

## Statement-layout rules

Tab order: `Cover → Charts → Income Statement → Balance Sheet → BS Detail → Cash
Flow → Segments → <one sheet per segment> → analysis sheets → Guide Scorecard → Guide History → Definition Changes → Blank Cell Audit → Sources`.
The Blank Cell Audit table sheet is generated from `raw/blank_cells.json` by
`grid_audit.py --emit-sheet` (the pipeline inserts it): a summary by sheet and reason ("least certain" = not
printed, searched twice, or a document nobody could read), then one line per row ×
reason × period range with the documents checked.

### L1. One continuous row per line item; definition changes are marked, not split

The model is built for analysis: the analyst reads one line across all
years and quarters. So a line item stays on ONE row for the whole window,
even when the company changes what the line contains. The change is
marked on the row (shading plus comments), never handled by starting a
new row or a separate era block. Preserve the exact filed labels, source
order, values, units, period lengths and filing versions in raw evidence;
the workbook shows the stable analytical rows.

**Which value goes in a period with two versions.** When a later filing
restates earlier periods on the new definition, use the restated value
(the one authoritative restated vintage; older-filing differences are
footnoted). Only the periods the company never restated stay on the
earlier definition, and only those are shaded.

**Same row, marked — the test.** Keep the same row when an analyst would
still call it the same line, even though its contents changed:

| Case | Treatment |
|---|---|
| Pure rename (same concept, unit, basis) | Same row ID, no marking; keep the old caption as an alias and a reviewed mapping |
| A cost or item moves into or out of a line (e.g. amortization now in cost of sales) | Same row, marked |
| A new accounting standard (revenue, leases) | Same row, marked; companies often adopt without restating, so the old years are shaded |
| A business moves from segment A to segment B | Same segment rows, marked where the company did not restate |
| A segment profit measure keeps its name but changes its adjustments (e.g. now excludes restructuring) | Same row, marked |
| A KPI definition changes (e.g. backlog now includes unfunded orders) | Same row, marked |
| Spin-off or divestiture restated as discontinued operations | Same rows; restated years need no marking |
| History before a spin-off for the spun company (carve-out or parent-segment basis) | Same rows, marked "carve-out basis" or "parent segment basis"; only the lines the source discloses are filled |
| Acquisition, or divestiture without restatement | No marking — a real change in the business, not a definition change; organic growth KPIs cover it |

**New row — only these cases.**

- A new business line, product line, segment or end market. Its row
  starts in the first period disclosed; never back-fill zeros.
- A segment profit measure that changes KIND (e.g. segment operating
  profit → segment adjusted EBITDA). EBIT and EBITDA are different
  measures and one margin series mixing them would show a false step.
  Where the company reports both in an overlap period, both rows carry it.
- The company starts splitting a line it used to report as one total.
  The total row continues; the components are new rows from the first
  period disclosed. Never allocate old totals into components, and never
  let two disclosed source rows in one period collapse into one model row.

**What happens to the other rows a change touches.** Mark every row
whose contents changed; leave rows whose value did not change unmarked.
Example — FY2025 10-K moves amortization into cost of sales and restates
FY2023–FY2024:

| Row | FY2022 and earlier | FY2023 onward |
|---|---|---|
| Cost of sales | filled, shaded (excludes amortization) | filled (includes amortization) |
| Amortization (old separate line) | filled | blank; note "moved into cost of sales from FY2023" |
| Gross profit | filled, shaded | filled |
| Operating income | filled, not shaded | filled |

Never adjust the old periods yourself (e.g. add old amortization into
old cost of sales): the company may have moved only part of it, so that
would invent a restatement. When the company still discloses the moved
amount after the change, carry it on a memo row ("of which: amortization
in cost of sales") so the series continues on one row.

**Growth across the change.** A y/y growth cell whose two periods sit on
different definitions is wrong for analysis. The overlap period solves
it: the restated period also has a first-reported value on the earlier
definition. Store those first-reported values on a memo row
(`basis_memo_of`, collapsed) and name it in the change's `old_basis_row`;
the builder then computes that growth cell as first-reported ÷ prior − 1
(both on the earlier definition), shades it and explains it in a comment.
When no first-reported value exists for that period, the cell shows
"n.m." with a comment. Margins need no special handling (numerator and
denominator are from the same period); they carry the same shading
through `same_basis_as`.

**Marking mechanics (`definition_changes`).** On the row that changed —
input, subtotal, calc or link — list each change, oldest first:

```json
"definition_changes": [{
  "old_basis_through": "FY2022",
  "old_basis_through_q": null,
  "old": "Excluded amortization of acquired intangibles (separate line)",
  "new": "Includes amortization of acquired intangibles",
  "source": "FY2025 10-K, Note 1 (FY2023-FY2024 restated)",
  "old_basis_row": "cogs_first_reported"
}]
```

- `old_basis_through` / `old_basis_through_q`: the LAST annual / interim
  label still on the earlier definition; `"all"` when every column on
  that side is; `null` when none is. Both keys are required. These come
  from the source disclosures (which periods the company restated).
- `old`, `new`, `source`: short plain text; they appear in the comments
  and in the Cover's definition-change table.
- `old_basis_row` (optional): an `input` row on the same sheet with
  `"basis_memo_of": "<this row id>"`, `"memo": true`, label "<line> — as
  first reported (earlier definition)", holding first-reported values
  ONLY for restated periods (the builder refuses a value in a period that
  is already on the earlier definition). It is grouped and collapsed and
  excluded from the grid audit. In pipeline builds it carries its own
  `metric_id` (a first-reported memo identity whose `applicable_periods`
  are the restated periods — shared-rules §5), so its values stay
  source-tracked. Use one memo row per change.
- Source identities on the row (pipeline builds): a line whose definition
  changed has one identity per definition; list them on the row as
  `"metric_ids": [earlier, ..., current]` instead of `metric_id`. Each
  identity covers only its own periods (assemble refuses overlap), and
  they share one `measurement_type`.
- Dependent rows: a margin or other calc that inherits a change takes
  `"same_basis_as": "<row id>"` (or `"SHEET:id"`), or a LIST of tokens when
  it reads several rows (a ratio is on an earlier definition whenever either
  row is: the changes of every listed row apply, and growth across any of
  them shows "n.m."); `growth_yoy` rows
  inherit from their source and single-`ref` links from their target
  automatically. A subtotal whose total changed gets its own
  `definition_changes` entry (its old/new text differs). Only the changed
  row itself (or a plain link to it) uses its first-reported memo for
  growth across the change; a dependent row's growth across the change
  shows "n.m.", because the memo holds a different quantity.
- Rendering: sand-coloured cells = periods on an earlier
  definition; the row label carries a comment listing every change; the
  first cell after each change carries a comment; the generated sheet
  Definition Changes lists every change (sheet, row, earlier
  definition with its periods, next definition, source).
- Use `growth_yoy` rows for growth so the break logic applies.
- Formulas that look back a period (`{row@-1}`: Q4 = FY − 9M, changes in a
  balance, roll-forward checks, averages) compare two periods. When the row
  they read changed definition between those two periods, the builder shows
  "n.m." in a calc cell and leaves a check cell blank (not tested), each
  with a comment. This applies to every look-back formula, including a
  `period_expr` and a derived cell inside an input row. Only when the
  company discloses that the comparison is valid on one basis may the row
  accept it explicitly: `"basis_override": {period: "reason, 15+ characters"}`.
- Growth also shows "n.m." when the prior value is zero or the sign
  changes (e.g. a loss turning into a profit). Two negative values give
  the change in size (a cost line stored as negative numbers).

**Full format changes (no era blocks).** When a company changes the whole
statement format (e.g. expenses by nature → by function), there is still
one statement. Old lines that match today's rows go on those rows
(revenue, operating profit, net income, EPS always match). Old lines with
no match (e.g. "staff costs") become their own rows bounded by
`max_label`/`max_q`, placed under a `label` row "Former line items" near
the end of the statement (give that caption `"role": "analysis"`, because
no filing carries it and the presentation check must not expect it), each
former line with `"collapsed": true`; new lines stay blank
before the change. The key subtotals stay continuous and the gap in the
middle is visible. A line the company stopped reporting for any reason
follows the same pattern when it would clutter the statement.

**Ordering.** Use an explicit, deterministic analytical row list anchored
in the latest relevant statement and its accounting hierarchy. Insert
additional rows near their related items, with clear labels. Do not
alphabetize or let hash/dict iteration define output. Raw source lists
retain their original order regardless of analytical placement.

**Totals and one home.** Live subtotals use only compatible complete
components. Where components are not disclosed, retain the reported
total as an input and use an independent check when appropriate. A
duplicated display links to the source input home.

**Era blocks are legacy.** New builds do not create era blocks or
earlier-presentation sections. The renderer still supports closed filed
blocks (`periods` spans) so that older models rebuild unchanged; when
updating such a model, move its era rows onto the continuous statement
under this rule.

**Spin-off history.** Include the pre-spin financial information found through
the registration financial exhibits/information statement and parent history
required by sourcing.md. Bring compatible recast or carve-out history into the
continuous statements on the same rows, marked with `definition_changes`
naming the basis ("carve-out basis", "parent segment basis"). Where the parent
only disclosed segment revenue, segment profit, assets, or selected KPIs, fill
those rows only, marked the same way, and leave the other rows blank with
reasons; do not fabricate pre-spin standalone income statements, balance
sheets, cash flows, corporate allocations, or missing periods. A continuous
analytical history may therefore contain visible basis boundaries and gaps.

**Mapped presentation contract.** A fresh expected manifest contains the full
source statement for one period plus a reviewed mapping for every source
occurrence. Example:

```json
{
  "statement": "Income Statement", "period": "FY2025",
  "mode": "mapped_continuous",
  "blocks": [{"name": "income", "captions": ["Net sales"]}],
  "mappings": [{
    "source_block": "income", "source_index": 0,
    "source_caption": "Net sales", "row_id": "revenue",
    "display_caption": "Revenue", "reviewed": true,
    "evidence": "FY2025 filing p. 5; same revenue concept, caption rename only"
  }],
  "display_order": ["revenue"]
}
```

`source_index` is zero-based within the source block. Every occurrence maps
exactly once to a distinct saved workbook row ID WITHIN that period. Separate
period manifests may map compatible renamed captions to the same row ID.
Optional `display_order` must be a complete, duplicate-free permutation of
mapped row IDs. A mapping does not authorize a missing row, numerical
aggregation, unsupported classification, or incompatible value substitution.

Extract actual rows from the saved workbook with
`workbook_check.py model.json file.xlsx --dump-rows "Income Statement" FY2025
--mapped --out actual.json`; compare using
`presentation_check.py --actual actual.json --expected expected.json`.
The saved hidden row map preserves stable IDs; actual visible captions and
cells are inspected from the saved file rather than regenerated as expected
labels. Source-value fidelity, accounting checks, and comparability tests are
separate from the caption/row mapping check.

For an explicitly requested as-filed source view, the existing
`filed_order_required` mode and exact per-period source blocks remain available.
Use `us_bs_order_required` for classified IFRS source-view transformation
under L2. Routine analytical presentation does not require every period to
be a verbatim replica of its original filing.

### L2. Authorized presentation transformation — IFRS balance sheets in US order

This is a USER-REQUIRED presentation transformation, not a conversion
of IFRS accounting to US GAAP. It also applies to the classified balance
sheet organization used by the continuous analytical view in L1. Two validation dimensions are kept separate:

1. **Source fidelity** — disclosed line items, labels, values, units,
   periods, classifications, and accounting relationships are preserved
   in the evidence layer. Reviewed analytical label/order mappings follow
   L1; never omit or collapse source occurrences, invent numerical splits,
   duplicate values, or reclassify an item without disclosed evidence.
2. **Authorized presentation** — the workbook is verified against the
   source statement AFTER applying the authorized block-order
   transformation, not against literal filed block order.

The transformation:

- Display balance-sheet blocks in this order: **Current assets →
  Non-current assets → Current liabilities → Non-current liabilities →
  Equity.**
- Preserve the original detail-row order WITHIN each block.
- Block subtotals keep their original composition and stay at the foot
  of their own block ("Total current assets" under the current-assets
  rows, and so on). Disclosed cross-block grand totals keep their
  original composition and reconciliation and sit at the natural point
  of the rearranged layout: "Total assets" directly after the
  non-current-assets block; "Total liabilities" directly after the
  non-current-liabilities block; "Total equity" at the foot of equity;
  a filed combined total such as "Total equity and liabilities" renders
  once, after the equity block, still computed from its original
  components. The balance check row is unchanged.
- Apply the mapping to each period's disclosed classifications on the
  continuous rows (L1); the transformation never creates era blocks.
  Never impose the latest classification on earlier periods.
- If the source does not disclose the current/non-current classification
  (a liquidity-order presentation, common for banks), DO NOT invent
  one: keep the affected period's filed order, flag the mapping `UNRESOLVED` in
  STATE.md and on the Cover. Continue in the disclosed classification and
  complete unaffected work; obtain direction only if an additional user
  decision is necessary to change that classification.
- Keep the Cover disclosure explaining the rearrangement, always.

The presentation gate runs `scripts/presentation_check.py` in mode
`us_bs_order_required` for classified IFRS balance-sheet columns — the
US block order is MANDATORY, derived from semantic block types; the
unchanged filed order passes only when it already satisfies the
policy; a supplied authorized list is validated as a complete,
duplicate-free, policy-conforming permutation; and an undisclosed
classification returns presentation=blocked for that requested transformation.
Use `filed_order_required` for other explicitly requested source views and
`mapped_continuous` for the default analytical mapping in L1. Actual rows come
from the saved workbook via `workbook_check.py --dump-rows`, never
from the plan.

### L3. Professional model presentation and visual acceptance

The delivered workbook should read like a sell-side equity research team's
historical model: clean, compact, consistent, and easy to analyze across time.
The following are observable delivery requirements, not optional polish:

- One continuous primary statement per tab, with supporting schedules below
  it. Use the same fiscal-period grid, annual/quarterly alignment, unit
  conventions, and restrained hierarchy across IS, BS, CF, and segment tabs.
- Keep labels concise and legible. Distinguish components, subtotals, and major
  totals through indentation, weights, and accounting rules consistently in
  both labels and numeric cells. Do not create repeated full statements or
  large empty row blocks for routine changes.
- Apply the defined formats consistently: currency in reporting-currency
  millions, appropriate precision for per-share and operating data, percentage
  formats for margins/growth, and consistent negative/zero display. Do not
  force ranges, approximations, missing data, or unsupported comparisons into
  numeric precision. Place useful comparable growth and margin memos near the
  relevant line or in a compact analysis block.
- The renderer gives every colour one meaning: blue hardcodes, black formulas, green links,
  grey memo rows, dark red growth below zero, light blue key totals, pale blue latest year and quarter,
  sand earlier definition. Do not add colours in the JSON (`tab_color` is ignored: tabs are coloured by kind of sheet).
- Keep short basis cues visible where a reader needs them; put long source
  descriptions, audit details, and research commentary in expandable notes,
  Sources, or supporting schedules. Retain required disclosed line detail and
  traceability; use outline groups for dense supporting detail.
- Visually inspect the final saved original workbook at a readable zoom: the
  main statements, segment summary, a detailed segment/KPI sheet, and any
  material basis boundary. Confirm labels and values are not clipped or
  overlapping, period blocks align, scratch columns stay white and empty, no more than six key totals
  per section are filled, section titles are short with unit or source beside them, detail rows are visibly indented,
  hierarchy/units/formats are consistent, and the main statements are easy to
  follow. Fix the model JSON and rebuild for content/layout choices; a shared
  renderer defect belongs in build_workbook.py, never manual workbook patches.

The statement first, supporting schedules after: note disaggregation,
historical presentation detail, non-GAAP reconciliations,
working-capital/FCF analytics, and KPI groups are genuine supporting
schedules with their own numbered sections BELOW the primary
statement, never inside it. `"contents": true` on dense sheets.
Each check row INLINE directly
under the subtotal it tests — never a separate checks block. The
builder groups and collapses every check row (an outline "+" opens
them) so the statement reads cleanly, and writes a visible summary in
row 5 of each sheet, inside the frozen header: "Checks: all N check cells
pass", or "Checks: X pass, Y FAIL, Z ERROR", turning red on any failure or
error value. The counts live on a veryHidden `_Model Checks` sheet (one
row per check row; never edit it), and the Cover repeats the result by
sheet. A check cell fails when |value| > its tolerance: by default 0.5 for
`num` ($m), 0.05 for `num1`, 0.005 for `ps` (per share), 0.0005 for `ps3`, 0.00005 for `ps4`, 0.0005 for `pct`
(0.05 points), 0.00005 for `pct2` and 0.05 for `x`; set `"tolerance": <number>` on a check row
when its unit needs another threshold. verify_model uses the same
tolerance. Never un-hide check rows to make a failure visible; fix the
failure.
`expect_nonzero: true` on reconciliations that legitimately carry a
value (also collapsed; counted separately in the summary, not tested). Source/basis for judgment calls in `note` (collapsed, expandable
column B). Fine-grained detail rows `group: true`. Anything not on the
fiscal-period grid goes on a table sheet or under its own explicit
header — never where it can be misread against the year columns.

### L4. Income statement extras

Immediately after net income: the per-share block — basic EPS, adjusted
EPS (the company's own definition; if the company discloses none, an
`input` row with no values plus a Cover note — never invent one),
diluted EPS, basic weighted shares, fully diluted weighted shares
(`fmt`: `ps`/`ps`/`ps`/`num1`/`num1`, shares in millions). Then the
non-GAAP bridge — **the COMPANY'S disclosed definitions, adjustment
items, and results only**: GAAP net income → each adjustment the
company itself discloses → the company's adjusted measure. Rebuilding
a disclosed bridge with live formulas is fine when every input and
the definition are sourced; presenting an analyst calculation as the
company's EBITDA or Adjusted EBITDA is not, and adjustment items are
never invented to fill a template. When the company discloses no such
measure, the supported `completed_no_disclosure` finding stands and
the bridge section carries the Cover-noted empty rows — never a
substitute of our own. If an analyst-calculated EBITDA is useful
(e.g. `{op_inc}+{CF:danda}` where the company discloses none), it
goes in its OWN section, titled to say so (e.g. "EBITDA — ANALYST
CALCULATION, NOT COMPANY-DISCLOSED"), with the definition and source
mapping in a `label`/`note` row. Then `% growth y/y` memos under
total revenue and each EPS row, and a
margins block (gross, operating, pre-tax, net margin, effective tax
rate) as `calc` rows.

### L5. Balance sheet and BS Detail

Balance check (`{ta}-{tle}` or assets − liabilities − equity) inline
under the total it tests; then the working-capital block: DSO, DIO, DPO
(365-day annual; via `expr_q`, 91.25 days for quarterly columns or
182.5 for semiannual halves — the day count matches the actual
reporting period), cash conversion cycle (`{dso}+{dio}-{dpo}`); skip
inventory rows for companies that carry none. The Balance Sheet tab carries the continuous analytical face. Note-detail blocks live on their own sheet, immediately
after: `{"name": "BS Detail", "short": "BSD", "kind": "statement",
"contents": true, "notes": true}` — **set `"notes": true` at
assembly** (the documented short `BSD` also identifies the notes
sheet on its own, as a safety net): it classifies every block on the
sheet as a supporting
schedule (display "schedule"), whatever its disclosure frequency or
period cutoffs, so an annual-only receivables note next to an
open-ended mixed-frequency inventory note is two independent
schedules — never mistaken for a face statement or a presentation
era, and never rejected by the assembly-order check. Note spans
(`max_label` etc.) keep governing which periods a row is written and
evaluated in; they play no part in classification. Never reorder
notes or invent period boundaries to satisfy a checker — the notes
stay in face-line order with their disclosed periods. One block per
disaggregated face line, in
the analytical face-line order: components as `input` rows with
`group: true`, and an inline `check` tying compatible complete component sums
CROSS-SHEET to the face line (`{components}-{BS:face_id}`). Use source-specific
component captions where needed; header context such as APIC or retained
earnings must remain visible above otherwise identical rollforward labels. Rollforward notes (goodwill, equity) are
presented as the company presents them — beginning balance, movements,
ending balance — with a check that ending equals `{BS:face_id}`. Debt
schedules go instrument by instrument with coupon and maturity in the
label or `note`; carrying values sit on the period grid. Annual-only
balance rows take `applicable_periods` = the annual labels plus each 4Q
label: the 4Q cell shows the year-end value (shared-rules §5 test 5), and
only the empty 1Q-3Q cells take one row-level `cadence_not_disclosed` reason
(scope `quarterly`) naming the 10-Qs (or half-year reports) checked.
Annual-only flow notes (e.g. a component of annual expense) carry
`max_label` at the last annual label. Future-dated
schedules (maturity ladders, expected amortization) get their own
clearly-headered table on a table sheet. The detail follows each
company's own disclosure — never a fixed template.

Before final delivery, the note register and coverage of shared-rules §7 must
account for every justified face-line/note × annual/interim period: sourced,
verified no-detail, inaccessible, or pending. No-detail cannot be inferred
for earlier periods from the latest report. Component, rollforward, and
supplemental schedules have different reconciliation contracts; a future
maturity or amortization ladder is not forced to add to a present balance.
Sparse note periods remain sparse and missing known disclosures remain open.

### L6. Cash flow extras

Cash walk check (beginning + net change − ending) and, when the mapping
is clean, ending cash vs the BS cash line (`{cf_end}-{BS:cash}` — omit
with a Cover note when the CF ends at "cash, equivalents and restricted
cash" and the BS splits those). Then the FCF block, under an
EXPLICIT sign convention: source cash-flow rows keep their disclosed
signs exactly as filed (a PP&E purchase outflow stays −20), and
**FCF = `{cfo}` + the signed capital-expenditure outflow rows** —
e.g. `{cfo}+{acq_ppe}+{acq_leasing}`, so CFO 100 with a filed capex
of −20 gives FCF 80. Never write `{cfo}-{capex}` against
signed-negative source rows (100 − (−20) = 120 is wrong), and never
apply ABS() blindly — refunds of deposits, disposal proceeds, and
net investment measures keep their own economic signs. Name the
qualifying capex rows on the Cover (source mapping + definition:
which filed investing lines count as capital spending). The
"capex % of revenue" memo shows positive spending explicitly:
`(-({acq_ppe}+{acq_leasing}))/{IS:total_rev}`. FCF per share
(`{fcf}/{IS:waso_dil}`), FCF conversion (`{fcf}/{IS:net_income}`).

### L7. Segments

**Identify the company's segment profit measures by definition.** The generic
category is "company-disclosed segment profit measures", not EBITDA. Examples
include Segment operating profit/income, Segment profit, Segment adjusted EBIT,
Segment EBITDA and Segment adjusted EBITDA; this is not an exhaustive list or
a required set of rows. Retain the actual disclosed names. Do not automatically
equate operating profit with EBIT, segment profit with EBITDA, or adjusted and
unadjusted measures, even when vendor fields or similar captions group them.

Use the existing `definition`, `basis_id`, `metric_id`, source locators and
notes to record the company's definition, disclosed adjustments/inclusions and
exclusions, segment perimeter, units, applicable periods and any reconciliation
comparator. Check treatment of D&A, corporate allocations and other adjustments
where relevant to the disclosed definition; do not infer them from the name.
Multiple disclosed measures get separate rows and matching margin labels.
A changed name with evidenced unchanged meaning can retain its ID and add an
alias. A changed economic definition or adjustment policy requires a distinct
source identity per definition, even if the displayed name is unchanged; the
identities sit on the SAME row (`metric_ids`, L1) with the change marked by
`definition_changes`. A measure that changes kind (operating profit →
adjusted EBITDA) gets its own row. This
does not mean creating a new identity whenever the amount of an unchanged
adjustment varies. Use the recast values on the row, keep first-reported
values on the collapsed memo row, and let growth across the change follow L1. If a definition is unclear, retain the source-backed
reported series with a short unresolved-definition note; do not guess an
equivalence, derive an undisclosed measure or manufacture a reconciliation.
Resolve only that named question under the existing bounded research rules.

**Financial completeness and one source home.** Segments summary (`SEG`)
uses green `link` rows for each segment's revenue and disclosed profit measures,
pulling from that segment's own sheet (`S1`…). Every company-disclosed segment
profit series shown in the summary must also appear in its
individual segment page for the same applicable periods, units and basis.
Segment pages own these accepted source inputs; the summary is a linked view,
not the only home for a segment profit measure. If revising a workbook whose
summary owns the input, move that canonical home to the segment page and update links
and mappings without recollecting unchanged evidence or duplicating coverage
cells. Summary/detail agreement must preserve each measure's exact definition,
not merely equal numeric values or a generic "segment profit" caption.

**Financial flow first.** Use ONE first `display: "statement"` block per
segment, with an explicit economic row order:

1. Revenue components and total revenue, including related historical/recast
   rows; keep recurring product/service revenue here even if discovered in a
   KPI source. Dataset classification does not dictate presentation location.
2. Disclosed expenses and other P&L lines, ordered to explain the profit
   measure. Include disclosed intermediate subtotals where appropriate.
3. The company's disclosed segment profit measures, each with its own label.
4. Matching measure-specific margins and comparable revenue-share/growth memos.

Use `label` rows, indentation and subtotal styles inside this block; do not
split revenue, expenses and profit into disconnected numbered sections or
place operating KPI blocks between them. Show other financial schedules such
as segment assets, capex/D&A and a disclosed profit reconciliation before
operating KPIs. Each disclosed profit result stays visible in the first block even
when its detailed reconciliation belongs in a supporting schedule. Omit
undisclosed expense detail; do not invent expenses by subtracting a profit
measure from revenue or manufacture another profit measure to complete the
layout. Preserve known gaps under the existing coverage policy without opening
a new broad discovery task.

**Segment revenue and profit across changes.** A segment revenue or profit
line whose definition or perimeter changes (a business moved in from another
segment, a new adjustment in the profit measure) stays on its row: use the
company's recast values where supplied and mark the periods still on the
earlier definition with `definition_changes` (L1). A new revenue breakdown
(new business lines, product lines or end markets, or components of a total
the company newly discloses) gets new rows starting in the first period
disclosed, adjacent to the related revenue rows in that first block, with
explicit annual AND interim applicability; never back-fill a new breakdown
with old values. A subtotal uses one compatible set of components, never old
plus recast duplicates. Margins carry the same marking as their profit row
(`same_basis_as`), and growth across a change follows L1.

Encode the section explicitly in `layout.json`: one block with
`"display": "statement"`, ordered `rows`, and row-level `applicable_periods`
or annual/interim bounds. Do not put rows on separate top-level blocks merely
to control cell eligibility. Use supported `period_ref` or
`period_expr` mappings for a reviewed continuous total; `continuous: true`
does not make incompatible values comparable.

**Summary reconciliation.** Keep disclosed eliminations/corporate inputs,
subtotals, margin memos and checks in `SEG`. A segment profit definition may
reconcile to operating income, pretax income or another disclosed comparator:
prove the comparator and adjustments before linking to `{IS:...}`, rather
than assuming net income. Check summary-to-detail agreement by period and
basis, including each disclosed profit measure and its matching margin, not
revenue alone. The summary can retain different segments' actual
profit labels; do not force unlike definitions into an "EBITDA" total. Aggregate
only compatible measures with the company's supported comparator/bridge.

**Operating KPIs follow the financial view.** Then use one block
per KPI group **in the company's own business grouping** — fleet,
orders/backlog, capacity, pricing, whatever the company's disclosures
use. NEVER name or split KPI groups by research batching ("Part 1 /
Part 2 / Part 3", agent set numbers, or arbitrary row counts):
transcription-set boundaries are workflow artifacts and must not
reach the workbook. The KPI row list is the accepted register governed by
sourcing.md's recurring-disclosure admission rules and shared-rules.md §5.
Every admitted `kind: "actual"` KPI belonging to the segment is presented;
the fact that a number appears in a document does not itself admit a KPI.
Unadmitted one-off/event facts and candidates do not create model rows or
historical fill obligations. Each admitted KPI is an `input` row labeled with the
metric's latest disclosed name and unit, older wordings in the note;
growth memos where meaningful; annual-only metrics get `max_label`;
for an annual view of a quarterly KPI, prefer the company's disclosed annual
value. A complete set of compatible fiscal-quarter flows may support a live,
explicitly derived annual sum; a stock may link the same fiscal-year-end Q4
observation. Never annualize a partial year, sum stocks, average ratios without
their components, or imply a reported annual series from quarterly recurrence.
Any needed operands have explicit source homes and periods; derived displays
do not create duplicate reported-actual coverage cells.
monthly metrics go in a MONTHLY block (`"months"` grid — the
supported schema under Row types above) with `monthly_rollup` rows
on the fiscal grid (`sum` for flows, `eom` for period-end stocks,
ratios recomputed from rolled components); guidance/target metrics,
if wanted, get their own
clearly labeled block and never mix into actual rows (the Guide History table
sheet, L10, is that block for full-year guidance). If an event/cumulative
metric qualifies under sourcing.md or is explicitly requested, retain its
actual cadence and explicit periods; ranges/bounds keep disclosed text.
Useful one-off context may remain in a supporting source note without a KPI
series. Every blank cell of the row on the period grid — inside or outside its
applicable periods — has a reason in `raw/blank_cells.json` (shared-rules §7),
shown on the Blank Cell Audit sheet: confirmed N/D, cadence not disclosed,
before/after the series, inaccessible, or pending in a clearly labeled stage
workbook. Pending prevents final completion. One metric is one row across
venues and cadences; never place annual-report and deck values of the same
metric on two half-filled rows.
Unresolved candidates belong in the candidate audit with their reasons; do
not multiply dense empty rows for unreviewed vendor or incidental candidates.
Presentation changes follow L1: a KPI whose definition changes stays on
its row with the change marked; a new row only for a new business line or
a metric of a different kind. No legacy sections, tabs or era blocks.

### L7S. Supplementary sheets

A schedule decided `tier: "supplement"` (schedules.py) stands on a sheet after the segment sheets and before Revenue Model, so
the main sheets stay readable. Name the sheet by its subject (Reserves, Pension, Income Tax, Leases and Commitments, Other
Company Data), never "Supplement 1". Same period grid, same rules for rows, sources and blanks; one numbered section per
schedule, titled as the company titles it. A schedule with many like rows (reserves by state) keeps its totals visible and
groups the detail rows. The Cover lists the supplementary sheets in one line. Nothing on a main sheet links to a supplementary sheet, except a figure that already has its
one home there.

### L8. Cover, Charts and Sources

The Cover is generated (`scripts/front_page.py`): latest quarter, periods, checks, empty cells, key figures of the last four years
and five quarters, four charts, every sheet with its check result, the colour code. A Charts sheet and the sheet Definition Changes
follow the same way. All figures there are formulas and charts on the model rows. The host's Cover `table` therefore holds only what a
script cannot know, one row each as `["<short name>", "<sentence>"]`: fiscal calendar, units and basis, limits (documents nobody
could open and the cells that depend on them), presentation order (L2), comparability (restatements, fiscal-year
changes, re-segmentations, splits, perimeter). Never the word "final": delivery status lives in `delivery.json` and the delivery
message, because `finalize` binds the saved workbook hash. Rows that repeat the generated part are dropped.

Key figures and charts come from `raw/analysis_spec.json`. Choose better ones in `raw/cover_spec.json` (format at the top of
front_page.py): the four to seven figures the company is judged by (revenue, adjusted EBITDA or operating income, EPS, free cash
flow, the main volume and the profit per unit), four charts, and one band of four charts per segment for the Charts sheet. Test it with
`python3 scripts/front_page.py check WORKSPACE`; assemble refuses a reference to a row that does not exist.

Sources: the document register (every filing
AND every other company document used, with type, period, date, link; mark the header line's first cell `"row": "head"`, a sub-heading
`"row": "group"`, and group by kind of document, newest first),
one row per data pull, the spot-check log, and the KPI coverage table
under its own bold header — one row per register metric: metric,
segment, unit, kind, venue(s), first–last period disclosed, periods in
window, cells by status (sourced / ndisclosed / inaccessible / pending),
nonpoint disclosures, numeric fill and evidence resolution with unchanged
expected denominators, and each gap's reason. Include BS note coverage,
source-version decisions, material comparability breaks, and clearly labeled
stage/limited status where applicable.

A number lives in exactly ONE place; every other appearance is a `link`
or part of a formula. That's what keeps the workbook auditable.

### L9. Analysis sheets — Revenue Model, Cost Structure, Unit Economics, Algorithm

Four supporting sheets show the model's own history in the forms an analyst
uses: where $1 of revenue goes, what each cost line does, what one unit earns,
and what drove EPS. They sit after the segment sheets and before Guide History,
Blank Cell Audit and Sources, on the SAME period grid as the statements (the
11-year annual window and the quarters), so every trend reads across.

They are generated, not typed: write `raw/analysis_spec.json` (below) and
`model_pipeline.py assemble` adds the sheets with `scripts/analysis_sheets.py`
(a checkpoint defers them while their rows are outside its scope). Every cell
is a live formula over rows the model already holds — nothing new is sourced,
the sheets hold no input rows, the grid audit has nothing to audit there, and
verify_model, workbook_check and the real-engine scan check every formula.
Definition changes flow through: links inherit the target's changes and the
calc rows carry `same_basis_as`, so earlier-definition periods are shaded and a
growth or look-back cell across a change shows "n.m." (L1).

```json
{"money_scale": 1000000, "shares_scale": 1000000,
 "unit": {"row": "SEG:procedures", "name": "da Vinci procedures", "singular": "procedure", "scale": 1000,
          "revenue": ["IS:rev_ia"]},
 "revenue": "IS:rev",
 "recurring_revenue": ["IS:rev_ia", "IS:rev_services", "IS:rev_lease"],
 "recurring_basis": "company's own definition: instruments & accessories, services and operating lease revenue (Q3 2026 call: '84% was recurring revenue'; investor deck)",
 "recurring_reported": {"row": "SEG:recurring_pct", "kind": "pct"},
 "labels": {"IS:cogs_product": "Cost of revenue - product"},
 "cost_lines": [{"row": "IS:cogs_product", "sign": -1}, {"row": "IS:rnd", "sign": -1}],
 "cost_lines_complete": true,
 "operating_income": "IS:ebit", "pretax_income": "IS:pti", "net_income": "IS:ni",
 "eps_diluted": "IS:eps_dil", "shares_diluted": "IS:sh_dil",
 "cfo": "CF:cfo", "capex": ["CF:capex"],
 "balance": {"Receivables": "BS:ar", "Inventory": "BS:inv", "Payables": "BS:ap"},
 "working_capital": {"plus": ["BS:ar", "BS:inv"], "minus": ["BS:ap"]}}
```

- `margin_decimals` (optional, 1 or 2): 2 prints the cost and margin percentages with two decimals and the amounts per
  $1 of revenue with four. Use it for companies whose operating margin is below about 3% (distributors, grocers);
  assemble says so when it is missing. The default is 1.
- Row references are `SHORT:row_id` tokens of the model. `money_scale` is the
  reporting currency per model unit ($ in millions → 1000000); `shares_scale`
  the shares per model share unit; `unit.scale` the count per model unit of the
  volume KPI (thousands → 1000).
- `sign` makes each cost POSITIVE (a cost filed as a negative number → -1). The
  script refuses a sign that leaves the cost negative in most periods with a
  nonzero value (zeros are ignored; subtotals and formulas are checked on their
  calculated values). A gain inside operating income (a gain on a sale) takes
  `"kind": "income"` (it comes out as a negative cost) and a line that changes
  sign takes `"kind": "mixed"` (no sign test); both stay in the completeness
  check. A subtotal and its own parts cannot both be listed. Signs on the
  statements are never changed.
- `cost_lines_complete: true` says the lines are every cost between revenue and
  operating income; the Revenue Model then carries a check that revenue less
  the listed costs equals operating income, which catches a missing line.
- "Recurring" is the company's OWN definition, named in `recurring_basis` with
  where it is stated; never our classification. Read the definition, do not
  guess it from line names (Intuitive Surgical's recurring revenue includes
  operating lease revenue: 84% of FY2025 revenue, not the 75% that instruments,
  accessories and services alone give). When the model holds the company's own
  recurring figure, name it in `recurring_reported` (`kind` "pct" or "amount"):
  a check compares the two (±0.5 points for a percentage, which companies round).
- A cost line that exists only in some periods (a one-off settlement) keeps its
  span on the statement row (`applicable_periods`). Outside its span it is left
  out of "Listed costs" and the completeness check, because the company did not
  present it; a blank INSIDE its span stays missing. The completeness check and
  the EPS check must run wherever operating income / reported EPS has a value
  (`required_where`): a missing value fails verification instead of passing
  silently.
- Labels: a statement row that sits under a caption ("Cost of revenue:" then
  "Product") is shown as "Cost of revenue - Product"; `labels` sets any label
  outright. The unit row shows its scale ("da Vinci procedures (thousands)"), and
  the script refuses a `unit.scale` that contradicts the unit row's own label
  ("thousands", "millions").
- `unit.revenue` (optional) names the revenue that belongs to one unit (for
  Intuitive Surgical, instruments & accessories per procedure). Without it,
  revenue per unit is "all revenue" and is not called price/mix.
- Diluted shares that move more than 20% in a year (annual, or a quarter against
  the same quarter a year earlier) are refused unless the series is restated for
  stock splits or `shares_jump_reason` says why the change is real (merger,
  spin-off). Check the company's split history before building the Algorithm.
- Every key is checked: an unknown key (a typo such as `cost_lines_completed`)
  is refused; keys starting with `_` are free comments. A spec that holds only
  the Guide History keys (L10) is valid and adds no analysis sheets. Capex rows
  must carry the filed outflow sign (negative in most periods).
- Ratios over a zero or negative base show "n.m." (`positive`): per unit with
  zero units, per $1 of revenue with zero revenue, pretax ÷ operating income
  when operating income ≤ 0, net income ÷ pretax when pretax ≤ 0, free cash
  flow ÷ net income when net income ≤ 0. Every analysis calc carries the
  definition changes of EVERY row it reads (`same_basis_as` list), so a change
  to revenue or to the unit count shades the ratios and makes their growth
  "n.m." across it.
- Optional interface fields, not used by the four sheets but read by the
  company-market-data and company-deep-dive skills (a wrong token is refused):
  `currency` (ISO code, "USD"), `fiscal_year_end` ("MM-DD"), `interest_expense`,
  `da`, `sbc`, `dividends`, `buybacks` (a token or a list of tokens, filed
  signs), and `segments: [{"key", "name", "revenue", "operating_profit"}]`.
  Fill the ones the model has; leave out the rest.
- Without a disclosed volume KPI set `"unit": null`: there is no Unit Economics
  sheet and the Algorithm uses revenue growth instead of volume × price/mix.

What each sheet shows (labels name the model's currency: "€1" on a EUR model, "$1" on a USD
model, "1 <CCY>" otherwise; the examples below say $1):
- **Revenue Model** — per $1 of revenue (three decimals, so a one-point change shows): each cost line (shown as money going
  out), operating income, pretax income and net income; the recurring share of
  revenue; cash from operations, capex (filed sign) and free cash flow (CFO +
  capex) per $1, and free cash flow ÷ net income; period-end balances and net
  working capital per $1 of revenue (quarters: ÷ quarterly revenue × the
  quarters per year).
- **Cost Structure** — each cost line as % of revenue, operating margin, each
  line's growth and its growth minus revenue growth, and the average cost per
  unit (links to Unit Economics).
- **Unit Economics** — volume and its growth; revenue per unit and its growth
  (price/mix); each cost line ÷ units, labelled AVERAGE per unit (never "the
  cost of one unit": a split of costs between units, systems and services is
  an estimate and belongs to the deep dive); operating income, cash from
  operations, capex and cash profit (CFO + capex) per unit. Per-unit rows are in
  WHOLE currency units per unit (× money_scale), not in the statements'
  millions: each per-unit block opens with a units line ("Values in € per
  system (whole currency units, not € millions like the statements)"), row 2
  of the sheet says so, and the data columns widen to fit the values (Cost
  Structure's per-unit block and the Algorithm's revenue per unit likewise).
- **Algorithm** — EPS = revenue × operating margin × (pretax ÷ operating income)
  × (net income ÷ pretax) ÷ diluted shares, with revenue split into volume ×
  revenue per unit where the unit KPI exists, and each year's EPS growth split
  into those parts in LOG POINTS (`growth_yoy` with `"mode": "log"`; the share
  count with `"negate": true`). The sum uses revenue, so it adds up in every
  period even where the unit count is missing (volume and revenue per unit are
  "of which" rows, blank there; the Volume block names the periods with no count).
  The parts are shown only where every factor is positive in both years
  (`gate`): in a loss year all parts show "n.m." rather than a partial bridge. Log points add up
  exactly to the log change in EPS (a check row proves it); for small changes
  they are close to % growth. A factor that is zero or negative has no log and
  shows "n.m.". A check compares the computed EPS with reported diluted EPS
  (tolerance $0.02, or `"eps_tolerance"` for a high-EPS company whose share
  count is rounded; set `"eps_check": false` when the company's EPS is not net
  income ÷ diluted shares, e.g. two-class EPS, and say why in STATE.md).

### L10. Guide Scorecard and Guide History — records and table sheets

The workbook carries a "Guide Scorecard" (one line per metric, one column per year: how far the actual was from the first guide) and,
behind it, a "Guide History" table
sheet: every full-year guide the company gave, each later update (raise, hold,
cut, narrowed, widened, withdrawn), and the actual, for each guided metric, as
far back as the company's releases and calls go. It is company-disclosed
history, but it is not on the period grid: it is a table sheet with its own
column headers, so a guide can never be read against the fiscal-year columns.
Tab order: after the analysis sheets (L9), before Blank Cell Audit.

The sheet is generated, never typed. `model_pipeline.py assemble` builds it
from `raw/guidance/*.jsonl` and inserts it into model.json; invalid records
stop assembly, and `build` refuses to run when the records or
`raw/analysis_spec.json` changed after assembly. With no guidance files there
is no sheet. To check records, or to preview the sheet on its own:

```
python3 scripts/guide_history.py validate raw/
python3 scripts/guide_history.py sheet raw/ --spec raw/analysis_spec.json \
  --model model.json --out /tmp/guide_sheet.json
```

`sheet` refuses invalid records (exit 1) and prints non-blocking flags. A
live-link actual is written in the house link green. Options: `--pct-tol` (default 0.05 percentage
points), `--rel-tol` (default 0.001 = 0.1%), `--no-link` (actual values
instead of live links).

#### Records — `raw/guidance/*.jsonl`

One JSON object per guide statement (research-and-verify §1D writes them).

| field | required | content |
|---|---|---|
| `guide_id` | yes | unique across all files |
| `metric` | yes | normalized lower_snake_case key: revenue, revenue_growth, eps_gaap, eps_adjusted, gross_margin, operating_margin, opex, opex_growth, tax_rate, capex, fcf, or a KPI key (procedure_growth). One key has one unit |
| `metric_label` | yes | the company's words |
| `fiscal_year` | yes | the model's annual label, `FY2025` |
| `unit` | yes | `<CCY> m`, `<CCY> bn`, `<CCY> per share`, `%`, `% growth`, `bps`, `count`, `x` |
| `basis` | yes | `GAAP` (the statutory basis: US GAAP or IFRS), `non-GAAP` (adjusted, pro forma), `company-defined` (operating measures) |
| `kind` | yes | `range`, `point`, `floor`, `ceiling`, `qualitative`, `actual` |
| `low`, `high`, `point` | by kind | JSON numbers as stated; null or absent where not given. range: low < high; point: point; floor: low; ceiling: high; qualitative: none; actual: point |
| `quote` | yes | the company's exact words, at most 25 words |
| `date` | yes | YYYY-MM-DD, the document's own date |
| `event` | yes | "4Q24 release", "1Q25 call", "2025 investor day" |
| `source` | yes | `{"doc_id", "locator"}` plus optional `url`, `sha256` |
| `status_as_filed` | guides | `initial`, `update`, `reaffirmed`, `withdrawn` (what the document says) |
| `segment` | no | default `company` |
| `seq` | no | integer order of two guides of one series on one date |
| `also_in` | no | further sources stating the same guide on the same date |
| `notes` | no | free text |

Percent units are written as the company writes them (67 = 67%). Currency in
billions is converted to millions by the script (x 1000, stated in the cell
comment) and joins the millions series. A withdrawn guide is `qualitative`
with no numbers. Unknown fields are refused, so a typo such as `Low` cannot
pass silently.

A series is (metric, segment, basis, fiscal year), ordered by date and `seq`.
Validation refuses, with file, line and guide_id: missing fields or source
locator; unknown fields; numbers written as text; booleans as numbers; the
wrong numbers for the kind; low above or equal to high; units outside the
list; one metric with two units; duplicate guide_id; two guides of a series on
one date without distinct `seq`; a guide dated after its series' actual; two
actuals in one series; a date that is not a real date or is implausible for
the fiscal year; a quote over 25 words. It warns on a percent level written as
a fraction (0.67) and on an actual with no guide.

**Signs.** Guides are written as positive amounts ("SAG of $550 million"). A cost or cash
outflow that the model stores with a minus sign cannot be the actual: every "above / below the
guide" would be wrong. Link the guide to a row that shows the positive figure, or add an "as
printed" memo row for it. The script compares the numbers without checking the sign;
`tools/model_warnings.py` lists every actual whose sign is opposite to all guides of its metric
(Vulcan, Dec 2026: 13 comparisons for SAG, capex and tax were wrong this way). Give the basis for
every non-GAAP and KPI entry, or the actual is reported as "not comparable".

#### `raw/analysis_spec.json` keys

```json
{
  "guide_actuals": {
    "revenue": "IS:total_rev",
    "revenue_growth": "IS:rev_yoy",
    "eps_adjusted": {"ref": "IS:eps_adj", "basis": "non-GAAP", "unit": "USD per share"},
    "procedure_growth|company-defined": {"ref": "S1:proc_growth", "basis": "company-defined", "unit": "% growth"}
  },
  "guide_coverage": {
    "reason": "archive_start",
    "note": "earliest call transcript reached: 4Q06 call",
    "metrics": {"procedure_growth": {"reason": "began_guiding", "note": "first guided at the 4Q07 call"}}
  },
  "guide_metric_order": ["revenue", "revenue_growth", "eps_adjusted", "procedure_growth"]
}
```

- `guide_actuals`: keys `metric`, `metric|basis` or `metric|basis|segment`
  (most specific wins). The short form `"SHEET:row_id"` (SHEET = the statement
  sheet's `short`) reads the basis as GAAP only for a row in a filed block, and
  the unit from the row (growth_yoy: `% growth`; fmt pct: `%`; fmt ps:
  `<CCY> per share`; fmt x: `x`; fmt num/num1 in a filed block: `<CCY> m`).
  Anything else (per-share block, KPI rows, non-GAAP bridge) needs the dict
  form with `basis` and `unit`. Model pct rows hold fractions and are
  multiplied by 100 to compare with percent guides; this is the only scale
  change. A guide for a SEGMENT needs the full key `metric|basis|segment`: the short keys name the company's row, and
  count for a segment only when the metric is guided for that one segment and nothing else. Assemble lists the
  segment guides still without a key (`segment_guides_without_actual`). In the dict form, `record_years`: ["FY2023"]
  keeps the company-stated actual for years whose guide stood on another basis than the row, and `only_years` limits the
  mapping to the years it names.
- `guide_coverage.reason`: `began_guiding`, `archive_start` or
  `not_researched`, overall and per metric. Without it the sheet says the
  reason is not recorded and the CLI warns.
- `guide_metric_order`: block order; other metrics follow by importance (revenue, profit, EPS, cash flow and capex,
  volume and price, then costs, tax and interest). The scorecard always uses the importance order first.

#### Which actual is used

1. The model cell from `guide_actuals`, when it has a value on the guide's
   basis and unit. The Actual cell is then a live link to that cell (one home
   per number).
2. Otherwise the series' `actual` record (years before the model window, or a
   company-stated figure the model does not carry).
3. Otherwise the reason: no actual recorded, fiscal year not yet reported,
   outside the model window, model cell empty, or not comparable.

When both 1 and 2 exist and differ by more than the tolerance and more than half of the last decimal the company
printed (a stated "15%" agrees with 14.8%, a stated "$13.00" does not agree with $13.40; the decimals come from the
`quote`), the Actual cell is shaded and its comment gives both values. An actual on another basis or unit
is "not comparable" with the reason; nothing is converted.

#### Layout

**Guide Scorecard** (generated, formulas only): legend, one header, the metrics with three or more years of results, the others folded
below, then "How to read this sheet": coverage and why history starts there, how the actual is compared, what raise and cut mean, what
the marked cells mean. A cell shows actual ÷ middle of the first guide − 1 (points for percent metrics), coloured above / within / below the
guided range; "open", "words" and "n.c." where there is no figure. Counts by first and last guide stand at the right. A metric links to its
block on Guide History.

**Guide History**: one header in row 4, frozen with the year column, then one numbered block per (metric, segment, basis): a light
band with the title and, beside it, basis, unit, the years guided, years without a guide and, when the metric has a reason of its own, why
history starts there. The fiscal year stands once per block of lines (the JSON keeps it on every line as `fy`).

| col | header | content |
|---|---|---|
| A | Fiscal year | the year the guide is for |
| B | Date | document date |
| C | Event | "1Q25 release" |
| D | Low | range low or floor (fmt by unit) |
| E | High | range high or ceiling |
| F | Mid / point | `=AVERAGE(Dn,En)` on range rows; the stated point on point rows; blank for floor, ceiling, qualitative |
| G | Mid move | `=Fn-Fm`, m = the row of the guide it is compared with; blank when either side has no mid |
| H | Change vs previous | computed label: initiated, raise, cut, hold, narrowed, widened, raise + narrowed, ..., withdrawn, reinstated, wording only, quantified; flags shaded with a comment |
| I | Actual | on the actual row: live link or value, comment with origin |
| J | vs final guide | above / within / below the range (in line for a point; met floor; within ceiling), with the distance |
| K | vs initial guide | same against the first numeric guide |
| L | Status | what the document said |
| M | Source | the document in words and the place, hyperlinked when a URL exists; "+n more" with the also_in list in the comment |
| N | Company wording | the quote |

Results in J and K carry the scorecard's colours; long reasons are shortened ("not comparable", "year not finished") with the full
sentence in the comment. Fiscal years run newest first; inside a year the guides run in date order and
the year closes with its actual row. Percent values
are shown as fractions with fmt `pct`, so a Mid move of 0.010 reads "1.0%",
one percentage point.

Formulas reference rows of this sheet only, except the Actual link. They
assume the builder writes table row 0 on worksheet row 4
(`TABLE_FIRST_ROW` in guide_history.py, matching `Builder.write_table`); if
the builder's start row changes, change that constant. Labels are computed
values because they apply tolerances and kind rules (bounds, withdrawals,
qualitative rows) that would need long nested IFs across non-adjacent rows;
the numbers they rest on sit beside them.

#### Change rules (summary)

Each guide is compared with the previous guide of its series. Midpoint moved
by more than the tolerance: raise or cut. Same midpoint, width changed:
narrowed or widened (range to point is narrowed). Both: "raise + narrowed".
Floors and ceilings compare the bound, and a change of form is named. A
qualitative record between numeric guides does not reset the comparison.
Tolerance: 0.05 percentage points for `%` and `% growth`, 5 bps for `bps`,
0.1% of the previous midpoint otherwise. Raise and cut describe the number:
a raised cost guide is still a raise. The full rules are in the
guide_history.py docstring.

#### What the other checks do with it

It is a table sheet, so the grid audit, KPI coverage and cell-mapping checks
do not count its cells. Guides never enter the metric register,
`raw/observations/` or a model row. The recalc scan covers its formulas like
any other ordinary formula cells.
