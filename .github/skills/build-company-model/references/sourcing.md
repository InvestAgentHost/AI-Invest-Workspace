# Source policy

Two distinct tests govern every number in the workbook: **authorship**
decides whether a document may source anything at all, and
**presentation** decides whether it may source the three statements.

## 1. The three statements — full presentations only

The IS, BS, and CF come from FULL statement presentations in
company-authored filings:

- 10-K/10-Q (20-F/6-K for US-listed foreign issuers). A foreign issuer may also
  publish a statutory annual report on another basis (EU-IFRS, for example) next
  to its US GAAP 20-F. Check the basis on each report's cover before using it:
  amounts come from the basis the model uses; the other report serves operating
  data only (ASML, Dec 2026: two "annual reports" were EU-IFRS statutory reports);
- full-presentation recast statements furnished in 8-K exhibits — after
  re-segmentations or discontinued-ops reclasses these are often the
  only home of recast history;
- registration documents: S-1/prospectus for pre-IPO years, Form 10
  information statements for spin-off carve-out history, S-4/merger
  documents and debt prospectuses (audited historical and carve-out
  statements count; clearly labeled PRO FORMA columns belong in separate
  comparison blocks with explicit basis, never in as-reported histories);
- for companies with NO SEC presence (a Euronext- or LSE-only listing),
  home-market statutory documents are tier 1: the annual report /
  universal registration document and the half-year report from the IR
  site or home regulator; exchange news-service announcements (RNS,
  Euronext, DGAP) play the earnings-release role with the same
  condensed-presentation limits.

**Banned: CONDENSED presentation** — the earnings release's combined
captions, one-line equity, netted working-capital changes. A model
transcribed from condensed statements passes every internal tie-out,
spot-checks cleanly against its own source, and is still collapsed.
Condensed statements keep exactly four jobs: the just-announced period
whose 10-Q/10-K isn't filed yet; Q4-derivation cross-checks; non-GAAP
reconciliation tables; KPIs. If you catch yourself taking a balance
sheet from a press release because it is fewer pages than the 10-Q,
stop and open the 10-Q.

### Source version selection within a fixed basis

Choose the authoritative full source for the same metric, period, perimeter,
accounting definition, and presentation/restatement basis. A later filing's
explicit restatement/recast takes precedence within that basis. A later
rounded deck headline, growth attribution, pro forma comparison, or differently
aggregated row does not automatically supersede an earlier exact statement.
Record filing date, covered period, source locator, and the reason for the
selection. Retain rejected/alternate observations; conflicting eligible values
require a reviewed choice rather than file-order or last-write-wins selection.
An omitted row in a later comparative is not proof the original value is zero
or obsolete. Inspect the original period and compatible alternatives before
recording a gap.

### Spin-offs and pre-listing history — automatic scope

When the company was spun off, independently locate Form 10 / 10-A, S-1 and
amendments as applicable, attached information statements, actual financial
statement exhibits, and later filed revisions. Opening an index or cover form
does not establish that its financial exhibit was read. Plan the exhibit as
its own document with parent accession, exhibit identity, source date, and
hash. Confirm which version contains the final historical statements; retain
older versions when they uniquely cover earlier history.

Also review the parent's annual/interim segment notes and company-authored
historical supplements through the separation. Four distinct bases must remain
separate in source selection, mapping, growth comparisons, and workbook labels:

1. Parent-company segment history.
2. Combined/carve-out financial statements before separation.
3. Pro forma standalone statements and adjustments.
4. Actual standalone statements after separation.

Extend the requested analytical history into the parent period wherever these
sources support it; do not start the model at the listing date by default.
Keep history on the same continuous rows. A perimeter, basis or accounting
change is marked on the row with `definition_changes` (data-schema.md L1),
never handled with duplicate statements, tabs or era blocks; growth across the
change is computed on one definition or shown as "n.m.". Pro forma comparisons
remain explicitly separate from actuals. Parent segment revenue/profit may
extend operating history without manufacturing a carve-out balance sheet or
cash-flow statement. Do not construct pre-spin quarterly or standalone data
from incompatible combinations. Record unavailable history by statement and
period after checking the relevant exhibits and parent sources.

## 2. KPI scope — repeatedly disclosed core operating actuals

The KPI register targets the operating actuals the company **repeatedly or
routinely discloses across reporting periods** to explain its core business
performance, scale, growth drivers, or operating efficiency. Establish this
bounded metric list first, then complete its justified history. Do not select metrics to favor an investment view.

**Inclusion test: does the company print it again and again?** A table, chart or sentence quantity the company
discloses for two or more periods goes in. An agent does not weigh whether it is "core": that judgement, made row by row
by agents, left the reserves tables out of the Martin Marietta model and again out of its audit, and the ASML run used it for 358 of
875 decisions. Relevance decides only WHERE a schedule stands: main (statement, segment and KPI sheets) or supplement (its
own sheet after them, for example Reserves, Pension, Income Tax, Leases and Commitments). When in doubt: supplement, with
`close_call`. Only the analyst can say a schedule does not belong. Recurrence means observations for distinct reporting
periods, including comparative periods in one table; repeating the same period's
number in a release, deck, and call does not establish recurrence. There is no
mechanical minimum count: a newly introduced regular measure may qualify when
the company explicitly establishes its definition and ongoing reporting role.
A single number described as important, without that evidence, does not qualify.
Recurrence is tested across all planned documents, not only the discovery set:
the disclosure inventory (research-and-verify §1C) lists every quantity that
recurs across periods in the planned documents. A number in the prepared remarks
or release highlight bullets for two or more periods recurs, even when no table
prints it. A number in a sentence counts as much as a number in a table.

- Annual disclosure counts. A metric routinely disclosed in an earlier era
  remains in scope for that era even if the company later stopped publishing it.
  A metric need not be literally labeled "KPI" or "core".
- An average over several years that the company prints again each year (end-use mix, seasonality) is a series: its own row, the
  span in the name ("5-year average"), the value in the last year of the span. A plan-period target or growth rate stays out.
- Decide per schedule first (`schedules.py`, research-and-verify §0S); all rows of a schedule that is in follow it.
- Record the recurring-reporting evidence (documents and distinct
  periods, or the explicit newly established reporting policy) in
  `inclusion_basis` (shared-rules.md §5). Record cadence and active period bounds
  in `frequency`, `applicable_periods`, and `scope_basis`.
- One-off event numbers, facts given for one period only, promotional
  statistics, market-size figures, and qualitative milestones stay out. Before calling an investor-day, presentation or call fact isolated,
  check the previous investor day, the previous standing presentation and the
  other planned calls: a breakdown repeated at each investor day, or a number the
  CFO gives every quarter, recurs. A measure the company lists in its own KPI or
  key-metrics table (annual-report KPI table, MD&A key-metrics section, release
  highlights table) is always admitted. Retain a useful fact with its source in research notes or the relevant
  event/accounting bridge; it creates no KPI row, expected-period grid, N/D
  backfill, or completion blocker. Never encode qualitative milestones as 1 or 0.
  Incidental context stays outside `raw/observations/*.jsonl`, accepted registers,
  and coverage files; required financial bridge records retain their appropriate
  statement/note scope.
- Save plausible recurring-metric candidates and their observed values during
  the first planned read. An uncertain candidate may have
  `inclusion_basis: "borderline"`; it goes in and is listed as a close call. The list of
  recurring quantities the documents contain is built by
  `scripts/disclosure_inventory.py`, not by the agent: every recurring item it
  lists gets one decision in `raw/candidate_decisions.json` (in the model,
  admitted, or excluded with a reason code and the evidence). A known omitted
  recurring metric requires correction; an unaccepted incidental fact does not.
- Sibling rule: when one quantity from a sentence, bullet, chart or table is
  admitted, every other quantity in the same sentence, bullet, chart or table is
  a candidate too and gets its own decision. A sentence that gives backlog and
  "of which marine about $1.1 billion" gives two candidates, not one. The same
  applies to the related counts in one sentence (employees and the number of
  U.S. and international facilities) and to the next row of a customer table
  (top-four customers next to top-ten customers).
- This narrower KPI scope does **not** reduce full financial-statement lines,
  required financial-note schedules, statutory segment disclosures, regular
  company-disclosed non-GAAP reconciliations, or necessary event/perimeter
  bridges. Keep those in their financial schedules; do not duplicate them as
  KPIs unless they independently pass the inclusion test. Required financial
  notes include, besides the balance-sheet notes: the revenue disaggregation
  note (ASC 606 / IFRS 15 — by product line, business, end market, geography,
  timing), the remaining performance obligation / backlog note, every line
  of the segment note (revenue, profit measure, expenses, capex, D&A, assets),
  the research and development cost disclosure, and restructuring charges by
  segment and type, in every period the 10-K/10-Q or annual/half-year report
  prints them. Every ratio and derived measure the company prints next to its
  non-GAAP reconciliations (adjusted gross, operating and EBITDA margins, free
  cash flow, free cash flow conversion, net debt leverage) belongs to the
  non-GAAP schedule. When the company defines and prints free cash flow, the
  row is company-disclosed: never label it an analyst calculation.
- Cadence follows disclosure, and the cadence is tested, not assumed
  (shared-rules §5): monthly observations need no invented quarter values, and
  cumulative measures retain their actual intervals. A metric is annual-only
  only after the quarterly venues were checked, and quarterly-only only after
  the annual venues were checked. Discontinued series stop at their evidenced
  disclosure boundary. Fill the 4Q column from the Q4 release or deck, from
  FY − 9M for compatible additive flows, or from the year-end value for stocks;
  a missing 10-Q for Q4 is never a reason for a blank 4Q cell. The quarterly
  venues include the prepared remarks of each call.
- Year-to-date figures in any venue ("through Q3", "first nine months", 9M, 6M,
  YTD), including decks and calls, are a cumulative series: keep one
  YTD-as-filed input row and derive the quarters by difference
  (research-and-verify §6). Never put a YTD figure in a quarter column.
- A growth rate the company prints for periods whose prior-year base is not in
  the model (the first window year) goes on its own input row,
  "<metric> % change y/y (as printed)", bounded to those periods and marked
  `"printed_growth_of": "<growth row id>"`: like a first-reported memo row it is
  partial by design, so the grid audit skips it. The calculated growth row is a
  formula row, so its blank first-year cells need no reason; the printed rate
  is not left out.
- **Actuals stay separate from guidance.** Retain relevant guidance, targets,
  and illustrative context in labeled research notes unless the user's scope
  calls for a nonactual series. Do not populate accepted registers or observation
  files with optional context or pending guidance. Any in-scope nonactual series
  uses its own `kind` and never expands the recurring-actual denominator. A full-year guide history is that
  series: see shared-rules §9A and research-and-verify §1D.
- For an in-scope metric, a labeled chart is a disclosure: exact data labels
  may be captured with basis "from chart". A chart that visibly lacks numerical disclosure has
  no disclosed exact scalar; record that confirmed limitation without
  estimating from pixels. A chart that is only an image (a slide picture with no
  text layer) is read from its printed data labels only, never from bar heights
  or line positions: a label printed in full is exact; a label rounded coarser
  than the model's unit (€ billion to one decimal) is `approx`, with the label
  as its `reported_text`. Values found only in a page image (a transcript or
  slide read as a picture) get a second reading by another agent before they
  count: `pictures.py` lists every picture, hands it to two readers and compares them. A chart that cannot be accessed/read is
  inaccessible, not N/D. Keep disclosed ranges, thresholds, approximations,
  and indexed measures as such; never substitute a midpoint or false precision.

## 3. Source categories for the document plan

**Principal sources** are discovery categories, not an instruction to retrieve
every historical document in each category. Use a bounded discovery set, named
in the document plan:
- the latest annual report, including 10-K Item 1 (Business: segment, end-market
  and customer mix, employees), Item 2 (Properties: sites, floor space, by
  country) and the MD&A results discussion;
- the latest Q4 release and deck, and the latest 10-Q (or half-year report) with
  its release and deck. The PLAN holds more than the discovery set: the release and the results deck of every quarter in the
  window and of every fourth quarter of the annual window, and the company's presentations at broker and industry
  conferences (company site; 8-Ks with item 7.01). `document_types.py` checks it;
- the prepared remarks of the latest four earnings calls, and of one call two to
  three years earlier;
- the current and the previous standing investor presentation, and the latest
  and the previous investor day or capital markets day;
- earnings supplements and IR data files, where they exist;
- the annual report at the start of the window and one near its middle, and the
  first report after each segment recast or definition change.
The period sweep (research-and-verify §5A) later reads every other planned
document once, including each quarter's call prepared remarks, and the
disclosure inventory scans the text of every planned document, so discovery
does not need to read the whole archive to catch a missed recurring metric.
Cache every planned document with its parsed text (`model_pipeline.py cache
--parsed`): a document without text cannot be scanned. Check which categories
exist and whether they contain recurring metrics absent from the others. Read
their metric sections, definitions, tables, labeled charts, and the sentences
that state numbers (MD&A results discussion, release highlight bullets,
prepared remarks): many recurring KPIs exist only in sentences. Read a call's
prepared remarks in full; read its Q&A only for a named question.
After accepting the metric list, retrieve further historical documents for
unresolved accepted metric-period cells, the grid-audit worklist (the
period sweep reads each period's planned documents), a known discontinued
recurring series, or a specific comparability question. Reuse the complete statement/note sources
already required independently of KPI discovery.

The categories are:

1. 10-K and 10-Q filings, including Items 1 and 2 of the 10-K, MD&A (any
   "key metrics" / "operating metrics" section and the results discussion
   with its price, volume, mix, productivity and cost bridges in sentences),
   the segment note, and other notes
   carrying operating quantities (backlog/RPO, unit counts, headcount,
   capacity, reserves) — plus the historical filings needed across the requested window, because
   formerly recurring metrics since discontinued still belong in early periods. Include the
   registration financial exhibits and parent segment history above for
   spin-offs;
2. quarterly earnings releases and earnings supplements / data packages
   (including downloadable IR data workbooks);
3. earnings presentation decks and prepared remarks;
4. earnings call transcripts: the prepared remarks of every quarter's call in
   the window are planned documents, because companies often give segment
   margins, backlog by segment, production or delivery rates, channel growth
   and product-line sales only there. Cite the call and quarter, and prefer a
   written venue for the same figure when one exists. A number the company gives
   on each call recurs; a number given once on one call does not;
5. standing investor presentations and investor day / capital markets day
   materials: end-market, application and channel mix is often repeated at each
   investor day;
6. routine operating releases where the company publishes core metrics
   that way — monthly orders and deliveries, traffic statistics,
   production reports, monthly sales/comps (standard for aerospace,
   airlines, autos, retail).

**Supplementary sources** — consulted when needed to supplement or
verify the same core metrics, never swept by default: company-authored
regulator filings (bank call reports, Pillar 3, insurer statutory
filings, utility FERC filings), the proxy/DEF 14A where it defines the
adjusted metrics used in comp plans, sustainability reports when they
carry operating volumes disclosed nowhere else, IR fact sheets, and 8-K
exhibits beyond the release. Do not default to an unrestricted search
across all regulatory, ESG, and other disclosures.

Do not exhaust every venue to confirm an isolated non-core fact, and do not
add historical investor days or call Q&A outside the window to the completion
denominator. The prepared remarks of each call inside the window are in the plan. Expand the
plan when evidence identifies a specific in-scope missing disclosure, not merely
because another document or number exists.

One discipline everywhere: record in-scope figures exactly as disclosed and note
the basis — investor-day numbers are often rounded, indexed, or
"illustrative", and that caveat belongs next to the value.

## 4. Never a source of numbers

Third-party aggregators, news stories, analyst estimates, or anything
else the company didn't author — nowhere in the workbook. FocusAlpha records are copies of company documents: the workbook cites the
company document behind them, and the Sources tab names the tool. How each is
used, and what FocusAlpha is used for, is in data-routes.md. The vendor
dataset is tolerated only as a transcription of company documents,
because the research-and-verify.md §5 gates witness it against those documents.
Vendor-only register entries are CANDIDATES: they take the same §2
core-metric test against company disclosure before they count, and
unresolved candidates stay visible with a reason — vendor presence is
neither proof of eligibility nor permission to omit a known core
metric.
