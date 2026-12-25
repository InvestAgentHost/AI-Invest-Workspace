# Fiscal.ai data layer — disabled

> This reference is retained for provenance only. Fiscal.ai retrieval is disabled in the installed skill. Do not load or call these recipes. Use FocusAlpha and the active filing/IR routes instead.

<!-- BEGIN DISABLED FISCAL.AI ADAPTER
# Fiscal.ai data layer — cheat sheet

The Fiscal.ai MCP server exposes two tools. Tool names and loading are
host-specific — in Claude Code they load via ToolSearch as
`mcp__Fiscal_ai__execute_code` / `mcp__Fiscal_ai__api_docs`; in another
host (Codex: `mcp_servers` in `~/.codex/config.toml`), discover the
server's tools under whatever names that host exposes and use those. No
Fiscal.ai server configured at all → filings-only path
(research-and-verify.md §6). The two tools:

- `execute_code` — runs JavaScript in exactly the shape `async () => { ... }`
  inside a network-isolated, **60-second** sandbox with injected
  `codemode.<name>()` helpers. No markdown fences, imports, TypeScript, named
  functions, or bare bodies. Run **at most six helper promises at once**.
  Emit ONE compact payload with `console.log(JSON.stringify(result))`.
- `api_docs` — full reference; only consult it if something below fails.

In Claude, `_save_result_to_file: true` keeps a bulk pull out of the conversation. In Codex the program of
codex-save.md does that: use it for every pull, with the recipes below unchanged. Either way, process
oversized payloads from files with scripts instead of reading them into
context.

## Identifiers

- `companyKey` = `<EXCHANGE>_<TICKER>`, e.g. `NASDAQ_MSFT`, `NYSE_JPM`,
  `NYSE_BRK.A`, `XLON_AT.`. Exchanges seen: NASDAQ, NYSE, TSX, XPAR, XSWX,
  XETR, XLON, XMIL.
- No ticker-search helper. Resolve via
  `companies_list({ pageNumber?, pageSize? })` (pageSize max 1000) and filter
  client-side by `ticker`/`name`. Each entry carries `companyKey`,
  `reportingCurrency`, `cik`, and
  `availableDatasets: ["financials" | "segments_and_kpis" | "stock_prices" | "adjusted_numbers"]`
  — check it before pulling segments/adjusted data.
- `company_profile({ companyKey })` adds `financialPeriodsAvailable`
  (`annual | quarterly | ltm | semi-annual`) and `terminalUrl`. Never construct
  fiscal.ai URLs by hand.
- Free-plan keys only reach ~100 large caps; other companies return **403**.
  Keys can also fail outright on `execute_code` with "Invalid api key" even
  while `api_docs` responds. On 403 or any auth error (one retry), fall back
  to the filings-only path (research-and-verify.md §6).

## The feed pull (do this first; it is all row_fill.py needs)

One call, about two seconds, about 90,000 characters for a large company. Change the first line only. Save
the result to a file and run `python3 -I scripts/feeds.py fiscal WORKSPACE <file>`.

```js
async () => {
  const key = "NYSE_VMC", since = 2015, quarters = 2024;
  const keep = d => d.fiscalYear >= since && (d.periodType === "Annual" || d.fiscalYear >= quarters);
  const per = d => d.periodType === "Annual" ? "FY" + d.fiscalYear : d.periodType === "YTD" ? (d.fiscalQuarter * 3) + "M" + String(d.fiscalYear).slice(2) : d.fiscalQuarter + "Q" + String(d.fiscalYear).slice(2);
  const st = t => codemode.company_financials_as_reported({ statementType: t, companyKey: key, periodType: "annual,quarterly,ytd" });
  const names = ["IS", "BS", "CF", "SEG", "ADJ"];
  const got = await Promise.allSettled([st("income-statement"), st("balance-sheet"), st("cash-flow-statement"),
    codemode.company_segments_and_kpis({ companyKey: key, periodType: "annual,quarterly" }),
    codemode.company_adjusted_metrics({ companyKey: key, periodType: "annual,quarterly" })]);
  const out = { feed: "fiscal_ai", companyKey: key, lines: [], failed: {} };
  got.forEach((g, i) => {
    const n = names[i]; if (g.status !== "fulfilled" || g.value.noData) { out.failed[n] = g.status === "fulfilled" ? g.value.message : String(g.reason && g.reason.message || g.reason); return; }
    const r = g.value, by = {};
    for (const d of r.data.filter(keep)) for (const [k, m] of Object.entries(d.metricsValues || d.metricValues || {})) {
      const v = m && typeof m === "object" ? m.value : m; if (v === null || v === undefined) continue;
      (by[k] = by[k] || []).push([per(d), v]); }
    for (const m of r.metrics) { const k = m.asReportedMetricId || m.metricId; if (by[k]) out.lines.push({ id: n + ":" + k, label: m.metricName, group: (m.headers || []).join(" > ") || m.metricType || "", values: by[k] }); }
  });
  console.log(JSON.stringify(out));
}
```

A company with a half-year reporting cycle: add `semi-annual` to `periodType`. Dataset names in `failed` are
printed by the script ("not served").

## Core pulls for the model (six calls, batched)

Only when the feed pull is not enough, for example to read a filing link per value.

```js
async () => {
  const key = "NASDAQ_MSFT";
  const stmts = ["income-statement", "balance-sheet", "cash-flow-statement"];
  const [is0, bs, cf, seg, adj, std] = await Promise.all([
    ...stmts.map(statementType => codemode.company_financials_as_reported(
      { statementType, companyKey: key, periodType: "annual,quarterly" })),
    codemode.company_segments_and_kpis({ companyKey: key, periodType: "annual,quarterly" }),
    codemode.company_adjusted_metrics({ companyKey: key, periodType: "annual,quarterly" }),
    codemode.company_financials_standardized(
      { statementType: "income-statement", companyKey: key, periodType: "annual,quarterly" }),
  ]);
  // slice + compact IN the sandbox, then log ONE payload (see below)
}
```

- `periodType` is comma-separated: `annual, quarterly, ltm, semi-annual, ytd`.
- There is **no period-count/date-range parameter** — every call returns all
  available history; slice by `fiscalYear` inside the sandbox.
- Responses are `{ metrics, data }`:
  - as-reported: `metrics[]` has `asReportedMetricId`, `metricName` (the exact
    filed line-item label — this is what preserves "uncollapsed"), `headers`
    (section context), `isPointInTime`, `isPerShare`.
  - `data[]` rows: `periodType ("Annual"|"Quarterly"|…)`, `reportDate`,
    `fiscalYear`, `fiscalQuarter`, `calendarYear`, `isStubPeriod`,
    `stubType ("fye"|"inception")`, `isRestated`, `earningsDate`, and
    `metricsValues` keyed by metric id →
    `{ value, unit, currency, isCalculated, sources: [{ auditUrl?, originalSourceUrl?, pageNumber?, document }] }`.
- Watch `unit` (some filers report in thousands — normalize currency amounts
  to reporting-currency millions, retaining operating/per-share units),
  `isStubPeriod` (fiscal-year-end changes), `isRestated`.

## EPS, share counts, adjusted figures

- Standardized IS ids: `income_statement_basic_eps`,
  `income_statement_diluted_eps`,
  `income_statement_basic_weighted_average_shares_outstanding`,
  `income_statement_diluted_weighted_average_shares_outstanding`.
  ADRs: use `ordinaryShareConversion.value` when present.
- `company_adjusted_metrics({ companyKey, periodType })` → company-disclosed
  non-GAAP metrics (`metrics[].metricName`, rows with `metricValues` incl.
  `sources`). This is where adjusted EPS / adjusted EBITDA come from. Gated by
  `availableDatasets` containing `"adjusted_numbers"`.
- `company_shares_outstanding({ companyKey })` → point-in-time share counts by
  class (for the cover; WASO comes from the standardized IS).
- `company_stock_splits({ companyKey })` → splits that may break per-share
  comparability across the 11-year window.

## Segments & KPIs

```js
codemode.company_segments_and_kpis({ companyKey, periodType: "annual,quarterly" })
```
→ `{ metrics: [{ metricId, metricName, metricType: "Segment"|"KPI", metricFormat,
isCurrency, isImportant, isDiscontinued }], segmentGroups: [{ title,
metrics: [{ metricId, metricName, isRollup, rollupMetrics? }] }], data: [rows
with metricsValues keyed by metricId] }`.
`segmentGroups` gives you the company's own grouping — use it to decide the
per-segment sheet structure and which accepted metrics belong on which sheet.
Apply sourcing.md §2 to operating KPIs before admission. Vendor presence,
`isImportant`, or a long response is not evidence of recurring company
disclosure. Preserve required financial/segment lines; for KPIs confirm the
recurring series, cadence and historical bounds from company sources. Cache
the response once, then select the accepted list; do not chase every vendor
field or generate N/D grids for excluded one-offs.

## Filings & citations (Sources tab)

- `company_filings({ companyKey })` → `[{ filingId, documentType ("Annual
  Report" | "Interim Report" | "Earnings Press Release" | "Current Report" |
  amendments…), secFormType, filingDate, reportDate, fiscalYear,
  fiscalQuarter, pdfUrl, sourceUrl }]`.
- For per-value citations prefer each value's `sources[].auditUrl` (opens the
  filing at the exact page); fall back to `originalSourceUrl` (SEC link).
  NEVER put `api.fiscal.ai` / `document` / `image` URLs in user-facing output.
- `filing_page_image({ filingId, pageNumber, companyKey })` → base64 JPEG of a
  filing page — this is how the spot-check subagent eyeballs the filed
  statement without leaving the sandbox. Parse `filingId` from a source's
  `document` URL (segment between `/filing/` and `/pdf`).
- `company_ir_events({ companyKey })` → press releases / slide decks /
  transcripts with URLs for bounded recurring-KPI discovery and named gaps.
  Check investor-day / capital-markets-day archives when needed to establish
  a recurring series or material comparison bridge; their existence does not
  require an exhaustive numerical inventory.

## Sandbox discipline

- 60s per invocation: pull → slice → compact → `console.log` in ONE pass, but
  split unrelated stages across invocations rather than cramming.
- ≤ 6 concurrent promises; `Promise.all` for required calls,
  `Promise.allSettled` for optional enrichment; reduce settled failures to
  message strings before logging (raw Errors stringify to `{}`).
- Compact pattern that keeps payloads small:

```js
async () => {
  const r = await codemode.company_financials_as_reported({
    statementType: "income-statement", companyKey: "NASDAQ_MSFT",
    periodType: "annual" });
  const rows = r.data.filter(d => d.fiscalYear >= 2016 && d.periodType === "Annual");
  const out = {
    labels: r.metrics.map(m => [m.asReportedMetricId, m.metricName, m.headers]),
    periods: rows.map(d => ({ fy: d.fiscalYear, end: d.reportDate,
      restated: d.isRestated || false,
      v: Object.fromEntries(Object.entries(d.metricsValues)
           .map(([k, m]) => [k, m.value])),
      src: Object.fromEntries(Object.entries(d.metricsValues)
           .map(([k, m]) => [k, (m.sources?.[0]?.auditUrl || m.sources?.[0]?.originalSourceUrl || null)])) }))
  };
  console.log(JSON.stringify(out));
}
```

Save each pull's output to `raw/<stmt>_<periodtype>.json` in the working
directory before assembling — never retype numbers by hand between steps.


## Cache and authority discipline

Use cached immutable responses and the document plan before pulling again.
A vendor dataset is an extraction aid; exact filed sources and reviewed
period/perimeter definitions control admission. Source units and vendor unit
metadata are not interchangeable: compare representative values against the
filing to establish whether the API returns absolute currency amounts or
scaled amounts before applying any conversion. Normalize currency amounts to
reporting-currency millions once and preserve the raw factor. Operating units,
ratios, percentages, approximations, and ranges follow their own contracts.

Attach vendor observations to the same stable identities as primary evidence
only after semantic review. Do not let vendor labels dictate a new row for a
pure rename or a definition change, create duplicate identities for scale alone, or override a more
authoritative compatible filing because the API response is newer. An auth
failure after one retry activates the filings-only path; do not keep the
whole model blocked behind repeated vendor attempts.

END DISABLED FISCAL.AI ADAPTER -->
