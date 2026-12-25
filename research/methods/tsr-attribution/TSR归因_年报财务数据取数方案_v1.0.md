# 美股 TSR 历史收益归因：年报财务数据取数方案 v1.0

## 0. 一句话目标

从 Fiscal AI MCP 取 **2004–2025 财年美国上市公司 10-K 年报** 的公司标识、10-K 提交日期与报告期，以及核心利润表、资产负债表和可选现金流字段，输出到 `sources/methodology/tsr-attribution/2026-12-25-fiscalai-annual/`。**不取季报、不做归因分析、不补缺失值、不用重述后数据代替原始年报。**

## 1. 取数前必须知道的研究口径

1. 每条研究样本是一个固定 H 年（H = 5 / 10 / 15 / 20）的**年报周期窗口**，按年滚动形成 cohort。
2. 窗口起点：FY t 年报（10-K）公开后的第一个交易日收盘；终点：FY t+H 年报公开后的第一个交易日收盘。
3. 端点财务变量直接取这两份年报：IC、ROIC、NOPAT、净利润、稀释股数。
4. 年报信息时点以 **10-K 的 SEC filing date / acceptance datetime** 为准，不使用晚于检查点的披露。
5. 研究样本为美国主要交易所普通股（主样本非金融、非 REIT）；具体市值门槛后续筛选，**本取数阶段先按宽口径取年报，不按当前市值、当前上市状态或当前指数成分筛选**。
6. 退市、被并购、破产公司也要能取到历史 10-K；如果 Fiscal AI MCP 只覆盖当前上市公司，必须立即回报，不能默认为不存在。
7. **窗口示例**：2005 年形成、5 年持有 = 2005 年提交的 10-K（通常为 FY2004 年报）→ 2010 年提交的 10-K（通常为 FY2009 年报）。因此需要 2004–2025 财年的年报，且以 **filing_year** 组成 formation cohort。

## 2. 取数总则

- **先列工具**：第一步调用 `list_tools`（或等价工具清单），记录工具名、参数和返回结构；不要猜字段名。
- **先做字段映射**：把本方案的 canonical field 映射到 Fiscal AI MCP 的实际字段，写入 `field_mapping.csv`。映射不上的写 `failures.csv`，不得用相近字段代替并视为同一口径。
- **主键用 CIK**：`cik` 必须是 10 位零填充；不要用 ticker 做主键，ticker 只作辅助。
- **只用 10-K**：表单类型 `10-K`；`10-K/A` 单独存表，不混入原始 10-K 主表。不要用 10-Q、TTM、业绩预告、分析师数据。
- **as-reported / as-filed**：优先取原始 10-K 中报告的数值；如果 MCP 只能给标准化值或最新重述值，必须逐行标注 `as_reported_flag`，并在报告的 `data_quality_flag` 中说明，不能静默混用。
- **保留原始单位**：同时保存 `provider_value`、`provider_unit` 和归一化后的 `value_usd` / `value_shares`；金额统一为美元（不是千美元/百万美元），股数为股。
- **缺失就 null**：缺失不填 0，不插值，不前向填充；记录失败原因。
- **负值保留**：营业利润、净利润、股数等可以为负或零；亏损公司不能删。
- **不要做研究分析**：不要计算 NOPAT、ROIC、IC、CAGR、归因等；只做字段标准化、单位换算、明确标注的 fallback。
- **所有输出可追溯**：每行至少带 `source_tool`、`source_url`/文件标识、`retrieved_at`，以及原始字段名。
- **一个运行一个目录**：不要覆盖既有目录；运行后写 `manifest.json`。

## 3. 需要取的四个核心文件

### 3.1 `companies.csv` — 公司主表

| 字段 | 说明 | 必需 |
|---|---|---|
| company_id | Fiscal AI 内部公司 ID（如有） | 是 |
| cik | 10 位 CIK | 是 |
| company_name | 最新法定名称 | 是 |
| ticker_history | 历史 ticker + 起止日期（如可得） | 否 |
| exchange_history | 历史交易所（NYSE / Nasdaq / NYSE American / 其他） | 是 |
| share_class | 普通股类别（A/B/C 等，如可得） | 否 |
| country_of_incorporation | 注册地 | 是 |
| sic_code / industry | 行业分类 | 是 |
| fiscal_year_end | MM-DD | 是 |
| listing_date | 上市日期（如可得） | 否 |
| delisting_date | 退市日期（如可得） | 否 |
| status | active / delisted / unknown | 是 |

### 3.2 `filings_10k.csv` — 10-K 年报索引

| 字段 | 说明 | 必需 |
|---|---|---|
| cik | 公司 CIK | 是 |
| company_id | 公司 ID | 是 |
| accession_no | SEC accession number | 是（如果 MCP 提供） |
| form_type | `10-K` 或 `10-K/A` | 是 |
| period_of_report | 年报覆盖期末（YYYY-MM-DD） | 是 |
| fiscal_year | 财年标签，如 `FY2004` | 是 |
| filing_date | SEC 提交日期（YYYY-MM-DD） | 是 |
| acceptance_datetime | SEC 受理日期时间（如可得） | 否，但强烈建议 |
| is_original | 是否原始 10-K | 是 |
| amendment_of | 如为 10-K/A，指向原 accession | 否 |
| primary_document_url | 原始文件 URL | 否 |
| source | `fiscal_ai` + 工具名 | 是 |

**筛选范围**：`filing_date` 从 2004-12-01 到 2025-12-31；`period_of_report` 覆盖 2004–2025 财年。若 MCP 支持按表单/日期筛选，优先按此范围拉全；**不要仅按当前公司列表拉取**。

**去重规则**：同一 `cik × fiscal_year` 保留最早提交的原始 10-K 一条；10-K/A 单独保存。重复或冲突写 `failures.csv`。

### 3.3 `financials_annual_wide.csv` — 年报财务主表（宽表）

**一行 = 一个 `cik × fiscal_year` 的原始 10-K。** 主表字段：

| canonical field | 说明 | 必需 |
|---|---|---|
| cik / company_id / fiscal_year / fiscal_year_end | 主键与财年 | 是 |
| accession_no / filing_date | 对应 10-K 与提交日 | 是 |
| currency | 报表币种（主样本应为 USD） | 是 |
| operating_income | 营业利润（GAAP operating income） | 是 |
| ebit | EBIT（若 provider 直接提供） | 否 |
| net_income | 合并净利润 | 是 |
| net_income_attributable_common | 归属普通股股东净利润（优先） | 是 |
| diluted_eps | 稀释每股收益 | 是 |
| diluted_weighted_average_shares | 稀释加权平均股数 | 是 |
| basic_weighted_average_shares | 基本加权平均股数（备查） | 否 |
| cash_and_equivalents | 现金及现金等价物 | 是 |
| total_debt | 总债务 | 是 |
| short_term_debt | 短期债务 / 一年内到期长期债务 | 是 |
| long_term_debt | 长期债务 | 是 |
| total_equity_including_nci | 含非控股权益的股东权益合计 | 是 |
| stockholders_equity | 归属母公司股东权益 | 是 |
| noncontrolling_interest | 非控股权益（少数股东权益） | 否 |
| operating_income_source | `operating_income` / `ebit` / `missing` | 是 |
| net_income_source | `attributable_common` / `net_income` / `missing` | 是 |
| shares_source | `reported` / `derived_from_eps` / `missing` | 是 |
| debt_source | `total_debt` / `components_sum` / `missing` | 是 |
| equity_source | `incl_nci` / `parent_plus_nci` / `parent_only` / `missing` | 是 |
| as_reported_flag | true / false / unknown | 是 |
| data_quality_flag | `original_10k` / `standardized` / `restated_only` | 是 |
| source_url | 来源链接 | 否 |

**字段口径与 fallback（逐行写进 `field_mapping.csv`）：**

- `operating_income`：优先 GAAP operating income；缺失时才用 EBIT，并记录 `operating_income_source`。
- `net_income_attributable_common`：优先归属普通股股东净利润；缺失时用 `net_income`，并记录来源。
- `diluted_weighted_average_shares`：优先年报稀释加权平均股数；缺失且 `net_income > 0`、`diluted_eps > 0` 时，可用 `net_income / diluted_eps` 反推，并标 `shares_source = derived_from_eps`。
- `total_debt`：优先 provider 的 total debt；缺失时只有 `short_term_debt` 与 `long_term_debt` 都已知才相加；任一项缺失则 total_debt 留空，标 `missing`。
- `total_equity_including_nci`：优先含非控股权益的权益；缺失时用 `stockholders_equity + noncontrolling_interest`（两者都已知才加）；再不行用 parent-only 并标 `equity_source = parent_only`。
- 现金只取现金及现金等价物；不要把短期投资加进去。
- 所有数值按年报原始值；不要做重述、不要按最新准则追溯调整。
- 单位换算：provider 若给 thousands / millions，要转成 USD；保留原始值/单位列。

### 3.4 `cashflow_supplement_wide.csv` — 现金流补充字段（可选但请一并取）

用于后续区分“现金分红 / 实际回购 / 增发”的股东回报补充分析，**不进入可加总恒等式**：

- `cash_dividends_paid_common`
- `repurchase_of_common_stock`
- `issuance_of_common_stock`
- `share_based_compensation`

一行一个 `cik × fiscal_year`，附 accession、filing_date、currency、source。

### 3.5 可直接建表的 CSV 表头

**companies.csv**
```
company_id,cik,company_name,ticker_history,exchange_history,share_class,country_of_incorporation,sic_code,industry,fiscal_year_end,listing_date,delisting_date,status,source
```

**filings_10k.csv**
```
cik,company_id,accession_no,form_type,period_of_report,fiscal_year,filing_date,acceptance_datetime,is_original,amendment_of,primary_document_url,source
```

**financials_annual_wide.csv**
```
cik,company_id,fiscal_year,fiscal_year_end,accession_no,filing_date,currency,operating_income,ebit,net_income,net_income_attributable_common,diluted_eps,diluted_weighted_average_shares,basic_weighted_average_shares,cash_and_equivalents,total_debt,short_term_debt,long_term_debt,total_equity_including_nci,stockholders_equity,noncontrolling_interest,operating_income_source,net_income_source,shares_source,debt_source,equity_source,as_reported_flag,data_quality_flag,source_url
```

**cashflow_supplement_wide.csv**
```
cik,company_id,fiscal_year,fiscal_year_end,accession_no,filing_date,currency,cash_dividends_paid_common,repurchase_of_common_stock,issuance_of_common_stock,share_based_compensation,source_url
```

## 4. 建议保存的审计文件

| 文件 | 内容 |
|---|---|
| `field_mapping.csv` | canonical field → provider 工具/字段/口径/fallback |
| `financials_annual_long.csv` | 一行一个 `cik × fiscal_year × field`：field、provider_concept、provider_label、value、unit、value_usd、statement、period_start、period_end、accession、filing_date、source |
| `coverage_summary.csv` | 按 fiscal_year 统计：公司数、10-K 数、核心字段非空率、as_reported 比例、USD 比例 |
| `failures.csv` | cik、fiscal_year、阶段、问题、报错、尝试的查询参数 |
| `manifest.json` | 运行时间、工具清单、调用次数、行数、数据源版本、脚本路径 |
| `README.md` | 运行说明、已知缺口、未映射字段 |

## 5. 给取数 AI 的执行顺序

**Step 0｜盘点工具。**  
调用 `list_tools`，输出工具清单与参数结构；确认哪些工具用于：公司搜索、10-K 文件列表、利润表、资产负债表、现金流、财报日期。

**Step 1｜覆盖预检（先不要全量拉取）。**  
选 5 家当前上市公司 + 5 家已退市公司（可由行情/证券主表提供），验证能否取得：
- 公司主表；
- 10-K 列表及 filing_date；
- 利润表、资产负债表字段。

输出预检结果。**如果退市公司大面积取不到，或 MCP 只给当前公司/最新重述数据，立即停止并报告，不要继续全量。**

**Step 2｜公司主表。**  
从 MCP 拉美国主要交易所公司主表，保存 `companies.csv`；保留交易所、CIK、注册地、行业、财年末。

**Step 3｜10-K 索引。**  
按 `filing_date` 2004-12-01 至 2025-12-31 拉取所有 10-K / 10-K/A，保存原始 JSON 快照到 `raw/`，并生成 `filings_10k.csv`。

**Step 4｜形成年报主键。**  
按 `cik × fiscal_year` 选最早原始 10-K；记录重复、缺失和冲突。输出 `annual_report_keys.csv`。

**Step 5｜逐份拉财务。**  
对每个主键，用 MCP 的年度报表工具拉取上述字段；原始返回存 `raw/`，再生成 `financials_annual_long.csv` 与 `financials_annual_wide.csv`。不要先汇总到行业或组合层面。

**Step 6｜可选现金流补充。**  
按同样主键拉 `cashflow_supplement_wide.csv`。

**Step 7｜质量检查。**  
执行第 6 节校验，写 `coverage_summary.csv`、`failures.csv`、`manifest.json`、`README.md`。

## 6. 数据校验与验收

必须生成并报告以下检查结果：

1. **唯一性**：`cik × fiscal_year` 原始 10-K 唯一；重复数与处理方式记录在 `failures.csv`。
2. **日期逻辑**：`filing_date > period_of_report`；`filing_date − period_of_report` 通常 30–120 天，异常值列出。
3. **期间长度**：annual period 约 300–400 天；财年变化或短期间单独列出。
4. **单位/币种**：主样本 `currency = USD`；非 USD 记录并单列；金额字段不得混用千/百万。
5. **覆盖率**：按 fiscal_year 报告核心字段非空率。目标参考线：
   - `net_income`、`total_equity_including_nci` ≥ 98%；
   - `operating_income`（或 fallback 后）≥ 95%；
   - `cash_and_equivalents`、`diluted_weighted_average_shares` ≥ 95%；
   - `total_debt` 或可加总的 components ≥ 90%；
   - `as_reported_flag = true` 应为主；若 < 90% 或只能取标准化数据，停止并报告。
   未达线的年份不得无声继续，列入 `failures.csv`。
6. **抽样复核**：随机抽 20 个 `cik × fiscal_year`，与 SEC 10-K 原文核对至少 4 个字段（营业收入、净利润、稀释股数、总债务/权益），记录复核结果。
7. **退市覆盖**：报告退市公司样本的命中率；若明显缺失，写出缺失名单，不能用当前存续公司静默替代。

## 7. 绝对不要做的事

- 不要用当前上市名单、当前指数成分、当前市值来筛历史公司。
- 不要把 `10-Q`、TTM、季度数据、业绩预告拼成年报。
- 不要用 ticker 当主键；不要因为 ticker 改名而丢公司。
- 不要用最新重述数据覆盖原始 as-reported 数据而不标注。
- 不要填 0、插值或丢弃亏损/缺失公司。
- 不要在这一步计算 NOPAT、ROIC、IC、TSR、CAGR 或任何归因结果。
- 不要把非美元金额私自换算为美元。
- 不要把 10-K/A 与原始 10-K 混在同一个主键里。

## 8. 行情数据（另一数据源，若 Fiscal AI MCP 无行情）

本方案以财务数据为主。若行情需另取，最低字段：

- 证券主数据：永久证券 ID、CIK、ticker history、交易所、普通股类别、上市/退市日期、退市代码；
- 日/月行情：日期、原始收盘价、仅拆股调整价、含股息再投资总回报指数、成交量；
- 股本/市值：月末或年末股本、总股本、市值；
- 企业行动：拆股、现金分红除息日与金额、分拆、并购对价（现金/换股）、支付日；
- 退市：最后交易日、最后收盘价、退市回报或实际清偿价值。

**频率建议**：若可批量下载，取 2004-12-31 至 2025-12-31 的日频；若带宽受限，取月末总回报 + 年末市值，另对退市/并购/分拆证券取事件前后日频。只取月频时必须同时有企业行动和退市结算表。

## 9. 可直接复制给取数 AI 的任务提示

```
你负责从 Fiscal AI MCP 为「美股 TSR 历史收益归因」项目取年报财务数据。

请严格按《美股 TSR 历史收益归因：年报财务数据取数方案 v1.0》执行。
先调用工具清单并生成 field_mapping.csv，不要猜测 MCP 字段名。
核心任务是：
1) 拉取 2004–2025 财年美国上市公司 10-K 年报（form_type=10-K；10-K/A 另存）的公司标识、filing_date、period_of_report、accession；
2) 取 operating_income、ebit、net_income、net_income_attributable_common、diluted_eps、diluted_weighted_average_shares、cash_and_equivalents、total_debt、short_term_debt、long_term_debt、total_equity_including_nci、stockholders_equity、noncontrolling_interest 等年度字段；
3) 可选取 cash_dividends_paid_common、repurchase_of_common_stock、issuance_of_common_stock、share_based_compensation；
4) 按方案字段口径做 fallback、单位换算、缺失标记，输出 CSV 和审计文件；
5) 先做覆盖预检，尤其检查退市公司是否覆盖。只覆盖当前公司/最新重述数据时立即报告，不要继续。

输出到：sources/methodology/tsr-attribution/2026-12-25-fiscalai-annual/
不要做任何归因分析，不要填缺失值，不要用当前公司名单代替历史样本。
```

