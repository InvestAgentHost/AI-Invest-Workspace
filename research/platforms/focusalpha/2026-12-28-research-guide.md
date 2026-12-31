# FocusAlpha | Investment research guide

**Snapshot: 2026-12-28.** 57 dataset entries; 102 unique MCP tools. Source: my counts of FocusAlpha (`list_datasets` and MCP `tools/list`). The catalog maps 101 distinct tools to datasets; `list_datasets` itself is the additional tool. Every catalog tool appeared in this connection. This checks discovery, not execution of every endpoint. The catalog marks `private-companies` Enterprise; a Stripe lookup succeeded via FocusAlpha (`search_companies`, `get_private_company`).

**How to read this guide.** Each tool description summarizes FocusAlpha’s tool definition. The tool name in the first column is the source for that row. Each dataset ID is from FocusAlpha (`list_datasets`). Questions and workflows are analyst examples, not findings. Coverage varies by issuer and date; missing data is not zero.

**Local source snapshots:** `sources/platforms/focusalpha/2026-12-28/list_datasets.json` and `sources/platforms/focusalpha/2026-12-28/tools-list.json`. Original MCP endpoint: `https://mcp.focusalpha.ai/mcp`.

## Research workflows

**Earnings surprise.** What did investors expect, what did management report, and did the outlook improve?

`get_consensus` → `get_8k_company_measures` → `get_guidance_changes` → `retrieve`. Match the listing, target period and GAAP or adjusted basis. Use a pre-release snapshot when available.

**AI supply chain.** Do chip prices, supplier revenue and management commentary point to the same demand trend?

`get_memory_prices` → `get_taiwan_monthly_revenue` → `get_korea_presentation_deck` → `retrieve`. Compare the same products and dates. Supplier sales alone cannot distinguish price from volume.

**Positioning.** Are funds, insiders and short sellers moving in the same direction?

`get_institutional_holdings` → `get_insider_trades` → `get_short_interest` → `get_etf_holdings`. Align reporting and publication dates. Separate grants from purchases and passive fund holdings from active decisions.

**Refinancing risk.** Does free cash flow cover near-term debt, and do credit markets show stress?

`get_cash_flow_statements` → `get_capital_structure` → `get_bond_prices` → `get_cds_spreads` → `get_credit_basis`. Match currency and the entity that owes the debt. Thin trading and call features can distort spreads.

**Macro backtest.** Could an investor have traded on the payroll surprise using only information available then?

`search_macro_series` → `get_macro_series` → `get_economic_calendar` → `get_benchmark_prices`. Use the first release and the last available pre-release estimate. A revised series creates hindsight bias.

## Discovery & screening

| FocusAlpha tool | Dataset ID | What it does | Example research question |
|---|---|---|---|
| `list_datasets` | `Catalog` | Lists datasets, tools, access tiers, coverage and limitations. | Which sources distinguish the earnings release from the restated financial statements? |
| `list_coverage` | `coverage` | Lists supported SEC identifiers, forms, filing items and covered US healthcare companies. | Can I query this healthcare company by ticker, or do I need its recipient name? |
| `search_companies` | `company-master` | Resolves names, aliases, local codes and tickers to company IDs. | Do 台积电, TSM and 2330.TW point to the same issuer? |
| `get_company` | `company-master` | Shows identifiers, listing history, corporate events and depositary share ratios. | Which share ratio applied when TSMC published its annual EPS? |
| `get_company_facts` | `company-facts` | Returns SEC issuer reference data, including its registered name and CIK. | Which SEC identifier should I use to pull Alphabet’s filings? |
| `screen_companies` | `screening` | Ranks companies by fundamentals, valuation, momentum, positioning, guidance and disclosed relationships. Start with list_facets or find_terms. | Which profitable chip companies improved their outlook and still trade at lower earnings multiples than peers? |

## Financial statements & segments

| FocusAlpha tool | Dataset ID | What it does | Example research question |
|---|---|---|---|
| `get_all_financials` | `sec-financial-statements` | Returns income, balance sheet and cash flows together, with notes on comparability. | Can I reconcile Apple’s earnings, cash generation and balance-sheet changes in one model? |
| `get_income_statements` | `sec-financial-statements` | Returns revenue through diluted EPS, including continuing and discontinued operations. | Did sales growth, margins or a lower share count drive EPS growth? |
| `get_balance_sheets` | `sec-financial-statements` | Shows assets, debt, liabilities, equity and restricted cash where reported. | Has inventory grown faster than receivables, and how much cash is restricted? |
| `get_cash_flow_statements` | `sec-financial-statements` | Shows operating cash flow, investment, financing, capex and free cash flow. | Does operating cash cover capex, dividends and buybacks? |
| `get_financial_metrics` | `sec-financial-statements` | Calculates filing-based profitability, growth, leverage and efficiency ratios. Use screen_companies for valuation multiples. | Is the rise in ROE accompanied by higher leverage or better margins? |
| `get_corporate_actions` | `sec-financial-statements` | Identifies acquisitions, disposals, spin-offs, accounting changes and periods recast in later filings. | Which past periods can I compare after the spin-off, and where is growth no longer organic? |
| `get_segmented_financials` | `segments` | Returns SEC-filed segment, product and geographic figures, with definition changes and reconciliations. | Did the apparent jump in US sales reflect demand or a switch from billing address to customer location? |

## Earnings, guidance & expectations

| FocusAlpha tool | Dataset ID | What it does | Example research question |
|---|---|---|---|
| `get_8k_company_measures` | `8k-company-measures` | Returns consolidated figures as announced, including adjusted measures. Separates levels from changes. | What adjusted EBITDA did management actually announce on earnings day? |
| `get_8k_earnings_results` | `earnings-results` | Returns headline results across releases, including company and segment rows and distinct accounting bases. | Which GAAP and adjusted EPS figures did the release put side by side? |
| `get_8k_segments` | `8k-segments` | Extracts release breakouts by business, geography or product. Sum only one breakdown at a time. | Which product line contributed the most incremental revenue? |
| `get_8k_operating_metrics` | `8k-operating-metrics` | Indexes release tables and retrieves individual KPIs with row, column or sentence evidence. Start with the company alone. | Did bookings and backlog slow before reported revenue did? |
| `get_guidance` | `guidance` | Collects management forecasts with source wording, dates, target periods and scope. | What did management project for capex, and is it an annual forecast or a longer-term goal? |
| `get_guidance_changes` | `guidance` | Compares like-for-like guidance for the same target period and flags whether a higher number is unfavorable. | Did the company raise sales expectations or just raise its cost forecast? |
| `get_consensus` | `consensus` | Shows analyst estimates, surprises, price targets and rating actions by listing, with dated snapshots where available. | Did the company beat the pre-release EPS estimate on a comparable accounting basis? |
| `get_prediction_markets_consensus` | `prediction-markets` | Shows the fixed earnings threshold written into each contract and how it settled. | Did reported adjusted EPS clear the original contract threshold even though analyst estimates later moved? |
| `get_prediction_markets_quote` | `prediction-markets` | Shows observed bids, asks, implied probabilities, volume and quote age for earnings, KPI and call-topic contracts. | How liquid is the market betting on a delivery target, and is its quote recent enough to use? |

## Filings, IPOs & litigation

| FocusAlpha tool | Dataset ID | What it does | Example research question |
|---|---|---|---|
| `get_company_disclosures` | `company-disclosures` | Indexes SEC current reports and filings across Japan, Korea, Taiwan, Hong Kong and mainland China. | Did the home exchange carry the announcement before the company filed it in the US? |
| `get_filings` | `sec-filings` | Lists SEC filings by form and filing date, including amendments and registration statements. | Which annual reports and amendments should I review for a restatement? |
| `get_filing_items` | `sec-filing-items` | Retrieves named SEC filing sections or prospectus chapters, including risk factors and management discussion. | How did customer-concentration language change between annual reports? |
| `get_8k_raw_filings` | `8k-raw-filings` | Lists current-report exhibits and optionally returns their full text, including foreign issuer releases. | What conditions did the attached press release place on closing the transaction? |
| `get_8k_events` | `8k-events` | Extracts people, terms, amounts, dates and evidence from US current reports; also screens across issuers. | Which companies announced CFO departures this month, and when do they take effect? |
| `get_ipo_filings` | `ipo-filings` | Groups registration filings by offering and tracks ranges, amendments, pricing and withdrawals. | Which recent IPOs priced below the proposed range rather than merely revising it? |
| `get_adr_20f_data` | `form-20f` | Reads annual foreign-issuer profiles, depositary ratios, segments, ownership and tagged facts. | How do reported ordinary-share figures translate into the US depositary shares? |
| `get_adr_20f_notes` | `form-20f` | Indexes and retrieves foreign issuers’ annual financial statement notes. | What does the lease note say about off-balance-sheet commitments and lease terms? |
| `get_court_cases` | `court-cases` | Finds US federal dockets and opinions naming the company or covered aliases, with its role in each case. | Is the company a defendant in a new patent case or the party bringing it? |
| `get_court_docket_filings` | `court-cases` | Lists dated entries and available documents for a selected federal docket. | Has the court ruled on the motion to dismiss, or has a party merely filed it? |

## Management, news & outside research

| FocusAlpha tool | Dataset ID | What it does | Example research question |
|---|---|---|---|
| `list_documents` | `documents` | Lists indexed documents and available periods by issuer, including calls and conferences. | Which investor-day and earnings-call transcripts are available for this company? |
| `get_document` | `documents` | Returns metadata for a specific corpus document ID. | Was this margin comment made at a broker conference or on the earnings call? |
| `get_document_segments` | `documents` | Returns ordered text passages for a specific document. | What was the analyst’s question immediately before management discussed pricing? |
| `retrieve` | `search` | Searches management commentary across calls, conferences and indexed documents, returning cited passages. | How have cloud providers explained the gap between AI investment and revenue? |
| `get_us_presentation_deck` | `us-ir-web` | Finds US-listed issuer presentations, supplements and shareholder letters on IR sites. | Did the investor-day slides quantify the long-term margin goal discussed on the call? |
| `get_company_events` | `news-stream` | Groups reports into company events and separates direct news from inferred effects on other firms. | Which developments affected Micron directly, and which were inferred from rivals’ news? |
| `get_company_news` | `news-stream` | Returns individual articles, publishers, links and available scoring. Include follow-ons to see repeated coverage. | Was this catalyst independently reported or mostly repeated from one release? |
| `get_macro_news` | `news-stream` | Finds macro stories by theme, including those naming no company, and distinguishes decisions from commentary. | Which tariff changes were adopted, and which were only discussed? |
| `get_research` | `research` | Finds outside research and specialist claims with publisher, stance and supporting quotes. | Where do trade publications disagree about the timing of advanced packaging capacity? |
| `get_podcast_transcript` | `research` | Retrieves cleaned automatic captions for an indexed podcast episode. Verify names and speaker attribution. | What qualifications surrounded the guest’s claim about inference costs? |
| `manage_push_subscriptions` | `push-delivery` | Manages webhook or streaming delivery of event updates or raw news. It is not a historical query. | How could I send earnings and deal updates on my watchlist to a research dashboard? |

## Prices, risk & credit

| FocusAlpha tool | Dataset ID | What it does | Example research question |
|---|---|---|---|
| `get_market_data` | `market-data` | Provides stock prices, delayed quotes, market caps, splits and spin-offs. Distinguishes as-traded, adjusted and total-return series. | How did the stock perform after earnings including dividends, and what price actually traded that day? |
| `get_benchmark_prices` | `market-data` | Looks up and retrieves index, commodity and crypto price histories in their quoted units. | Did a gold miner outperform bullion over the same dates? |
| `get_risk_stats` | `risk-stats` | Estimates beta, correlations, volatility and factor exposures across different historical windows. | Is a semiconductor holding more sensitive to its industry or to the broad market? |
| `get_capital_structure` | `capital-structure` | Maps debt and equity instruments, guarantors, coupons, seniority, maturity schedules and reconciliation gaps. | Which debt comes due first, in what currency, and which subsidiary owes it? |
| `get_bond_prices` | `bond-prices-and-basis` | Reports traded corporate bond prices, yields and spreads over Treasuries, with liquidity flags. | Did the issuer’s longer bonds widen more than its nearer maturities after the acquisition? |
| `get_cds_spreads` | `cds-spreads` | Summarizes traded credit-default-swap spreads and identifies the legal entity insured. | Did default protection become more expensive for the parent or a financing subsidiary? |
| `get_credit_basis` | `bond-prices-and-basis` | Compares CDS spreads with matched-maturity bond spreads over Treasuries, not option-adjusted spreads. | Are cash bonds pricing more credit risk than CDS, and does excluding callable debt change the result? |
| `get_memory_prices` | `memory-prices` | Tracks DRAM, NAND, modules and drives by market and contract type, with company exposure evidence. | Are spot DRAM prices leading contract prices, and which covered issuers buy rather than sell memory? |

## Ownership, insiders & funds

| FocusAlpha tool | Dataset ID | What it does | Example research question |
|---|---|---|---|
| `get_institutional_holdings` | `institutional-holdings` | Retrieves quarterly US Form 13F positions by manager or security, not the manager’s complete portfolio. | Which managers increased their reported share counts in Nvidia rather than merely benefiting from price appreciation? |
| `get_insider_trades` | `insider-trades` | Returns US Form 4 transactions, including purchases, sales, grants and exercises. | Did directors buy shares in the open market after the sell-off, or receive awards? |
| `get_short_interest` | `short-interest` | Shows reported short balances, changes, days to cover and available float ratios by settlement. | Did days to cover rise because shorts increased or because trading volume fell? |
| `get_executive_compensation` | `proxy-statements` | Breaks down proxy-reported pay by executive and fiscal year, with checks against the reported total. | Did CEO pay rise because of cash bonuses or equity awards? |
| `get_proxy_ownership` | `proxy-statements` | Shows beneficial ownership from the latest proxy, separating individual, group and major-holder rows. | How much do directors and officers own as a group without double-counting individual directors? |
| `search_institutions` | `institution-info` | Resolves adviser names to regulatory identifiers, firm type, location and reported assets. | Which filing manager and CIK correspond to the adviser I want to track? |
| `screen_institutions` | `institution-info` | Filters advisers by declared investment approach, products and measured portfolio style. | Which self-described value managers hold growth-heavy US equity portfolios? |
| `get_institution_profile` | `institution-info` | Combines adviser disclosures, fee schedules, mandates and the style implied by reported holdings. | Do the adviser’s largest positions and sector weights match its stated investment mandate? |
| `search_etfs` | `etf` | Resolves fund names, tickers and security IDs to share classes and underlying portfolios. | Which ETF share classes represent the same underlying portfolio? |
| `screen_etfs` | `etf` | Ranks US-listed ETF share classes by exposure, fees, size, flows and concentration. | Which plain semiconductor ETFs have low fees and the least concentration in their largest holdings? |
| `get_etf` | `etf` | Summarizes a fund’s objective, fees, structure, assets, exposures, distributions and splits. | Is this high-yielding ETF a conventional equity fund or an options-income strategy? |
| `get_etf_history` | `etf` | Retrieves historical NAV, shares, flows, distributions or total returns as separate series. | Was the fund’s asset growth driven by net creations or investment performance? |
| `get_etf_holdings` | `etf` | Returns dated portfolio positions, identifiers, weights and available derivative notionals. | Which chip stocks appear in both funds, and what is their combined weight in my allocation? |
| `get_etf_taxonomy` | `etf` | Defines the classification codes and rules used by the ETF screener. | Which category filters distinguish biotechnology funds from broader healthcare funds? |

## Japan & Korea

| FocusAlpha tool | Dataset ID | What it does | Example research question |
|---|---|---|---|
| `get_japan_financials` | `japan-edinet` | Retrieves tagged Japanese statutory accounts and exchange earnings releases. Check cumulative periods and consolidated scope. | What was Toyota’s standalone September-quarter operating profit after subtracting the prior cumulative period? |
| `get_japan_segments` | `japan-edinet` | Shows Japanese segment revenue, profit, assets, capex and other tagged data, with subtotal checks. | Which operating units generated the highest profit relative to assets, excluding parent subtotals? |
| `get_japan_ownership` | `japan-edinet` | Combines large-holder disclosures, stated investment purpose and annual major-shareholder rankings. | Did an activist group increase its stake and change the purpose stated in its filing? |
| `get_japan_officers` | `japan-edinet` | Shows annual officer roles and holdings, plus compensation by category and available individual disclosures. | How did executive shareholdings change between annual reports? |
| `get_japan_disclosure` | `japan-edinet` | Finds statutory extraordinary reports and buyback progress filings rather than general exchange headlines. | Did the issuer report progress on its announced repurchase program? |
| `get_japan_report_sections` | `japan-edinet` | Retrieves Japanese narrative sections on strategy, risks, governance, operations and cross-shareholdings. | How does management justify keeping strategic equity stakes? |
| `get_japan_transcript` | `japan-ir-web` | Finds published scripts, transcripts and company-written Q&A summaries, labeled by type. | Did management explain weak orders in its briefing, and is the text verbatim or summarized? |
| `get_japan_presentation_deck` | `japan-ir-web` | Retrieves earnings, strategy and conference decks from Japanese company IR sites. | How has the medium-term plan changed its capital-return targets? |
| `get_japan_ir_web_disclosure` | `japan-ir-web` | Finds other IR materials, including earnings summaries, notices, AGM materials and forecasts. | Has the board proposed a dividend increase ahead of the shareholder meeting? |
| `get_korea_financials` | `korea-financials` | Reads Korean DART accounts by reporting period and consolidation basis. Check quarter versus year-to-date fields. | How did SK hynix’s standalone-quarter profit compare with its year-to-date cash generation? |
| `get_korea_report_sections` | `korea-financials` | Extracts Korean ownership, treasury shares, investments, debt, pay and dividend disclosures. | How much stock is held in treasury, and what debt matures soon? |
| `get_korea_presentation_deck` | `asia-ir-decks` | Finds Korean company earnings and investor presentations with available extracted text. | What did Samsung’s investor slides say about the mix of memory products? |

## Taiwan, mainland China & Hong Kong

| FocusAlpha tool | Dataset ID | What it does | Example research question |
|---|---|---|---|
| `get_taiwan_financials` | `taiwan-financials` | Returns Taiwan income and balance-sheet data, distinguishing cumulative from standalone-quarter flows. | Did TSMC’s gross margin expand in the latest standalone quarter? |
| `get_taiwan_cashflow` | `taiwan-financials` | Adds filed cash flows, capex, free cash flow, borrowings and net debt. | After fab spending, how much cash did TSMC generate in the quarter? |
| `get_taiwan_monthly_revenue` | `taiwan-financials` | Tracks monthly and cumulative sales with growth rates. Check reporting scope before reconciling to accounts. | Which suppliers showed accelerating sales before quarterly results? |
| `get_taiwan_foreign_ownership` | `taiwan-financials` | Shows daily foreign share counts, holdings percentages and applicable ceilings. | Did foreign ownership fall because holders sold or because shares outstanding increased? |
| `get_taiwan_ownership` | `taiwan-financials` | Returns monthly director and manager holdings and pledges, or a separate list of major holders. | Which directors pledged more of their holdings despite unchanged ownership? |
| `get_taiwan_earnings` | `taiwan-financials` | Indexes investor conferences with dates, slide links and available recordings. | Where can I watch the original results briefing rather than a later repeat presentation? |
| `get_taiwan_presentation_deck` | `taiwan-financials` | Searches available investor slides by text, language and date and identifies reused decks. | When did management first mention advanced packaging in the covered English slides? |
| `get_china_financials` | `china-financials` | Provides mainland statements and segments, including as-printed lines. Interim flows are generally cumulative. | What was the standalone third-quarter margin after removing first-half revenue and profit? |
| `get_china_report_timing` | `china-financials` | Finds the earliest public release date and available timestamp for a periodic report. | Could my backtest have used this annual report before the next market open? |
| `get_mainland_china_disclosure` | `china-disclosures` | Indexes mainland announcements by date and filing category with original document links. | Which performance forecasts or equity incentive plans appeared before results? |
| `get_hk_financials` | `hongkong-financials` | Provides Hong Kong annual, interim and available quarterly accounts, segments and operating KPIs. | How did Tencent’s segment gross profit change on a consistent reporting basis? |
| `get_hk_interest_disclosures` | `hongkong-interests` | Returns Hong Kong director and major-holder notices, distinguishing trades from pledges and awards. | Was the founder’s reported change in interest a sale, a pledge or a grant? |
| `get_hong_kong_disclosure` | `hongkong-disclosures` | Finds HKEX announcements by category and release time, optionally including withdrawals. | When did the profit warning become public, and was a clarification issued later? |
| `get_china_hk_presentation_deck` | `asia-ir-decks` | Finds issuer-hosted earnings and conference slides for mainland and Hong Kong companies. | How did management’s investor slides explain the margin change in the exchange filing? |

## Europe & Latin America

| FocusAlpha tool | Dataset ID | What it does | Example research question |
|---|---|---|---|
| `get_europe_financials` | `europe-esef` | Reads covered European annual ESEF statements as printed, with original signs and available links. | How did annual cash conversion change after the company restated its comparative figures? |
| `get_latam_financials` | `latam-filings` | Reads filings from Brazil, Mexico and Chile on annual, quarter or cumulative bases. Cash flow is cumulative. | What was the standalone quarter’s operating cash flow after subtracting successive cumulative statements? |

## Macro & calendars

| FocusAlpha tool | Dataset ID | What it does | Example research question |
|---|---|---|---|
| `search_macro_series` | `macro-data` | Finds official series keys, units, seasonal adjustments and vintage coverage. Catalog mode distinguishes listed from ingested series. | Which US core inflation series are seasonally adjusted and have historical release dates? |
| `get_macro_series` | `macro-data` | Returns observations, first releases, revisions and historical as-of readings where supported. | Would the payroll trend have looked as weak using only what investors knew on each release date? |
| `get_economic_calendar` | `economic-calendar` | Lists releases, rate meetings, elections and holidays, with expectations, actuals and available consensus snapshots. | How did inflation consensus move ahead of the release, and what was the surprise? |
| `get_company_calendar` | `company-calendar` | Lists scheduled earnings, conferences, shareholder meetings, IPOs and dividend or split dates with source type. | Which watchlist earnings dates are issuer-confirmed, and which are vendor estimates? |

## Healthcare & private markets

| FocusAlpha tool | Dataset ID | What it does | Example research question |
|---|---|---|---|
| `get_medicare_part_d` | `us-healthcare` | Reports Medicare drug spending, claims, manufacturers and geography. Gross spending is not net manufacturer revenue. | Did spending on a drug fall because of fewer claims or lower cost per claim? |
| `get_federal_awards` | `us-healthcare` | Searches US contracts, grants and obligation actions by company, recipient, agency or keyword. | How much new funding did the agency actually obligate rather than announce as a contract ceiling? |
| `get_us_healthcare_monitor` | `us-healthcare` | Checks a company list for federal funding actions and changes in Medicare spending per claim. | Which healthcare names warrant review because of new awards or a sharp move in cost per claim? |
| `search_vc_investors` | `vc-investors` | Searches a dated venture investor directory by stage, themes, geography and typical investment size. | Which firms historically led early-stage fintech rounds in this market, subject to reconfirmation? |
| `get_private_company` | `private-companies` | Shows sourced private valuations, funding rounds, pending transactions and mutual-fund marks where available. | How have funds marked Stripe shares since the last tender, and which valuation reports remain unconfirmed? |

## Dataset index

Source: FocusAlpha (`list_datasets`). IDs can be passed to `list_datasets` as the `dataset` argument to refresh coverage and limitations.

| Dataset ID | Scope | Plan label | Tools |
|---|---|---|---|
| `8k-company-measures` | The company's own measures, as the release printed them | all | `get_8k_company_measures` |
| `8k-events` | Structured 8-K events | all | `get_8k_events` |
| `8k-operating-metrics` | Operating metrics & KPIs | all | `get_8k_operating_metrics` |
| `8k-raw-filings` | 8-K raw filings (press releases) | all | `get_8k_raw_filings` |
| `8k-segments` | Segment, product and geography breakouts from the release | all | `get_8k_segments` |
| `asia-ir-decks` | Korea, Hong Kong and mainland China company IR websites: presentation decks | all | `get_korea_presentation_deck`, `get_china_hk_presentation_deck` |
| `bond-prices-and-basis` | Corporate bond prices and the CDS-bond basis | all | `get_bond_prices`, `get_credit_basis` |
| `capital-structure` | Company capital structure | all | `get_capital_structure` |
| `cds-spreads` | Single-name CDS spreads | all | `get_cds_spreads` |
| `china-disclosures` | Mainland China company announcements | all | `get_mainland_china_disclosure` |
| `china-financials` | Mainland China financials and report timing | all | `get_china_financials`, `get_china_report_timing` |
| `company-calendar` | Company event calendar | all | `get_company_calendar` |
| `company-disclosures` | Company disclosures — the filing index, US and global | all | `get_company_disclosures` |
| `company-facts` | Company facts | all | `get_company_facts` |
| `company-master` | Company registry | all | `search_companies`, `get_company` |
| `consensus` | Analyst consensus | all | `get_consensus` |
| `court-cases` | Federal court cases | all | `get_court_cases`, `get_court_docket_filings` |
| `coverage` | Coverage lists | all | `list_coverage` |
| `documents` | Document corpus | all | `list_documents`, `get_document`, `get_document_segments` |
| `earnings-results` | Reported figures from the earnings release | all | `get_8k_earnings_results` |
| `economic-calendar` | Economic calendar and consensus | all | `get_economic_calendar` |
| `etf` | ETF directory, series and holdings | all | `search_etfs`, `screen_etfs`, `get_etf`, `get_etf_history`, `get_etf_holdings`, `get_etf_taxonomy` |
| `europe-esef` | Europe (ESEF) annual financial statements | all | `get_europe_financials` |
| `form-20f` | Form 20-F disclosures | all | `get_adr_20f_notes`, `get_adr_20f_data` |
| `guidance` | Management guidance | all | `get_guidance`, `get_guidance_changes` |
| `hongkong-disclosures` | Hong Kong company announcements | all | `get_hong_kong_disclosure` |
| `hongkong-financials` | Hong Kong financials | all | `get_hk_financials` |
| `hongkong-interests` | Hong Kong directors' and substantial shareholders' dealings | all | `get_hk_interest_disclosures` |
| `insider-trades` | Insider trades (SEC Form 4) | all | `get_insider_trades` |
| `institution-info` | Investment-adviser directory (ADV + brochure + 13F style) | all | `search_institutions`, `screen_institutions`, `get_institution_profile` |
| `institutional-holdings` | 13F institutional holdings | all | `get_institutional_holdings` |
| `ipo-filings` | IPO filings (SEC registration statements) | all | `get_ipo_filings` |
| `japan-edinet` | Japan (EDINET) statutory filings: financials, segments, ownership, events | all | `get_japan_financials`, `get_japan_segments`, `get_japan_ownership`, `get_japan_officers`, `get_japan_disclosure`, `get_japan_report_sections` |
| `japan-ir-web` | Japan company IR websites: transcripts, presentation decks, other IR disclosures | all | `get_japan_transcript`, `get_japan_presentation_deck`, `get_japan_ir_web_disclosure` |
| `korea-financials` | Korea (DART) financials and report sections | all | `get_korea_financials`, `get_korea_report_sections` |
| `latam-filings` | Latin America (Brazil, Mexico, Chile) quarterly and annual financial statements | all | `get_latam_financials` |
| `macro-data` | Macroeconomic series | all | `search_macro_series`, `get_macro_series` |
| `market-data` | Daily prices, market caps and benchmarks | all | `get_market_data`, `get_benchmark_prices` |
| `memory-prices` | Memory-chip prices (DRAM, NAND, modules, SSD) | all | `get_memory_prices` |
| `news-stream` | Live news and events | all | `get_company_events`, `get_company_news`, `get_macro_news` |
| `prediction-markets` | Prediction-market prices | all | `get_prediction_markets_quote`, `get_prediction_markets_consensus` |
| `private-companies` | Private companies: valuations, rounds and fund marks | enterprise | `get_private_company` |
| `proxy-statements` | Executive pay and proxy ownership | all | `get_executive_compensation`, `get_proxy_ownership` |
| `push-delivery` | Outbound push (webhooks + live stream) | all | `manage_push_subscriptions` |
| `research` | Analyst and specialist research insights | all | `get_research`, `get_podcast_transcript` |
| `risk-stats` | Beta, correlation and factor loadings | all | `get_risk_stats` |
| `screening` | Cross-company screening | all | `screen_companies` |
| `search` | Transcript and filing search | all | `retrieve` |
| `sec-filing-items` | SEC filing items (full text) | all | `get_filing_items` |
| `sec-filings` | SEC filing index | all | `get_filings` |
| `sec-financial-statements` | SEC financial statements and metrics | all | `get_income_statements`, `get_balance_sheets`, `get_cash_flow_statements`, `get_all_financials`, `get_financial_metrics`, `get_corporate_actions` |
| `segments` | Segment breakdowns | all | `get_segmented_financials` |
| `short-interest` | Short interest | all | `get_short_interest` |
| `taiwan-financials` | Taiwan financials and ownership | all | `get_taiwan_financials`, `get_taiwan_cashflow`, `get_taiwan_monthly_revenue`, `get_taiwan_foreign_ownership`, `get_taiwan_ownership`, `get_taiwan_earnings`, `get_taiwan_presentation_deck` |
| `us-healthcare` | US healthcare: Medicare Part D and federal awards | all | `get_medicare_part_d`, `get_federal_awards`, `get_us_healthcare_monitor` |
| `us-ir-web` | US company IR websites: presentation decks | all | `get_us_presentation_deck` |
| `vc-investors` | Venture-investor directory | all | `search_vc_investors` |
