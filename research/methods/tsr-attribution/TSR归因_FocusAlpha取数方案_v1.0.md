# 美股 TSR 归因：FocusAlpha 取数方案 v1.0

## 1. 范围

- 持有期：5 年、10 年（15/20 年不再研究）。
- 数据窗口：以 SEC 交付为底，目标覆盖 FY2011–FY2024；形成年度 2012 年起。
- 研究样本：以上一份 SEC 10-K 交付的 CIK 清单为候选池（28,245 个 CIK）；FocusAlpha 当前美国公司列表用作对照/补充，不作为唯一历史股票池。
- 数据源：FocusAlpha MCP。财务用 `get_all_financials` / `get_income_statements` / `get_balance_sheets` / `get_cash_flow_statements`；公司和行业用 `search_companies` / `get_company_facts` / `screen_companies`。

## 2. 取数逻辑

### 2.1 候选公司

1. 从 SEC 交付的 `companies.csv` / `filings_10k.csv` 提取去重 CIK，输出 `candidate_ciks.csv`。
2. 剔除金融与 REIT：SIC 6000–6999、6798（先按 SIC 粗筛，后续再看行业）。
3. 保留主样本候选，不按当前市值筛。初次筛出 14,728 个 CIK（其中 620 个 SIC 缺失，暂保留），见 `data/derived/tsr-attribution/2026-12-25-focusalpha-fill/candidate_ciks.csv`。
4. 另从 `screen_companies(country="US", has_cik=true)` 取当前美国公司列表，保存为对照，不替代候选池。

### 2.2 年度财务

对每个 CIK 调：

```
get_all_financials(cik=..., period="annual",
                   report_period_gte="2011-01-01",
                   report_period_lte="2025-12-31",
                   limit=20)
```

或分别调 `get_income_statements`、`get_balance_sheets`、`get_cash_flow_statements`。只取 `fiscal_period = FY`、`report_period` 在范围内的年度行；不取 quarterly、TTM。

## 3. 字段映射

| 方案字段 | FocusAlpha 字段 | 备注 |
|---|---|---|
| operating_income | income: `operating_income` | 直接用 |
| ebit | income: `ebit` | 备用 |
| net_income | income: `net_income` / `net_income_common_stock` | 记录用哪一个；优先 `net_income_common_stock`（归属普通股），否则 `net_income` |
| diluted_eps | income: `earnings_per_share_diluted` | — |
| diluted_weighted_average_shares | income: `weighted_average_shares_diluted` | 缺失时可用 `net_income_common_stock / earnings_per_share_diluted` 反推 |
| basic_weighted_average_shares | income: `weighted_average_shares` | 备查 |
| total_debt | balance: `total_debt` | 若缺失，尝试 `current_debt + non_current_debt` |
| short_term_debt | balance: `current_debt` | — |
| long_term_debt | balance: `non_current_debt` | — |
| cash_and_equivalents | balance: `cash_and_equivalents` | — |
| total_equity_including_nci | balance: `equity_incl_nci` | 缺失时用 `shareholders_equity + minority_interest`；再不行用 `shareholders_equity` 并标记 |
| stockholders_equity | balance: `shareholders_equity` | — |
| noncontrolling_interest | balance: `minority_interest` | — |
| shares_outstanding | balance: `outstanding_shares` / `shares_outstanding_eop` | 年末口径 |
| dividends | cashflow: `dividends_paid` / `dividends_and_other_cash_distributions` | 仅补充分析用，不进入 TSR 分配项 |
| repurchases | cashflow: `share_repurchases` / `issuance_or_purchase_of_equity_shares` | 仅补充分析用 |
| share_based_compensation | cashflow: `share_based_compensation` | 仅补充分析用 |
| 报表日期 | `report_period` | 与 SEC 的 fiscal_year_end 对齐 |
| 披露时间 | `source_filed_at` | 不是严格原始版本时需标记 |
| 版本/重述 | `accession_number`、`filing_url`、`basis_changes`、`not_comparable` | 有 basis 变化时记录 |
| 币种/准则 | `currency`、`accounting_standard` | 主样本仅 USD / US GAAP |
| 股本基准 | `share_basis_as_of`、`split_adjustment_factor` | 股数按当前拆股基准；两端必须同一基准 |

## 4. 输出文件

目录：`data/derived/tsr-attribution/2026-12-25-focusalpha-fill/`

| 文件 | 内容 |
|---|---|
| `candidate_ciks.csv` | 来自 SEC 交付的候选 CIK、SIC、公司名 |
| `focusalpha_income_annual.csv` | 年度利润表原始字段 + cik + report_period + source_filed_at + accession |
| `focusalpha_balance_annual.csv` | 年度资产负债表原始字段 |
| `focusalpha_cashflow_annual.csv` | 年度现金流原始字段（可选） |
| `focusalpha_fill_wide.csv` | 与 SEC 宽表同键（cik, fiscal_year, fiscal_year_end）的补充宽表 |
| `focusalpha_fill_long.csv` | 一行一个 cik × fiscal_year × field |
| `focusalpha_coverage.csv` | 按年统计：有数据公司数、各字段非空率、从 FocusAlpha 补到的条数 |
| `focusalpha_failures.csv` | 无数据、空 IP、字段缺失、basis 冲突 |
| `field_mapping.csv` | 本方案字段与 FocusAlpha 字段的对应 |

## 5. 合并规则

1. 用 `cik` + 财年 + `report_period` 与 SEC 宽表匹配；报告期相差 ±7 天内视为同一财年。
2. **SEC 交付中已有的 as-reported 值优先保留**，不覆盖。
3. SEC 缺失的字段才用 FocusAlpha 补，新增 `field_source = focusalpha`、`source_filed_at`、`focusalpha_accession`。
4. SEC 与 FocusAlpha 都有值时，若差异超过 5%，写入冲突表，不自动覆盖。
5. 两边都缺失的保留 null，写 `focusalpha_failures.csv`。
6. 不引入 `ebit` 作为独立新字段；`operating_income` 用原有口径。
7. 股本字段：不要混用 SEC 的 as-reported 股数与 FocusAlpha 的当前拆股基准股数；同一窗口的两端要么都用 FocusAlpha，要么都用 SEC 并做拆股调整。

## 6. 已知限制

- FocusAlpha 的 `screen_companies` 是当前快照：美国公司约 6,280 家，有基本面的约 3,790 家（工具说明）。退市公司不在当前目录内。
- 按 CIK 调财务接口可以取到部分退市公司（已测 ATVI 0000718877 可取得 2017–2022 年报表），但不是全部。
- FocusAlpha 的 `source_filed_at` 可能是后一年的重述/重分类版本，不等于原始 as-reported 时点。
- `weighted_average_shares_diluted` 等字段在小公司或部分大公司中会为空；必须逐字段统计覆盖率，不能假定补齐成功。
- FocusAlpha 的 `get_market_data` 日线从 2018-09-01 开始，20 年/10 年前段行情不在其中；如做 10 年窗口需另找行情数据。

## 7. 执行顺序

1. 从 SEC 交付生成 `candidate_ciks.csv`。
2. 已生成 30 个 CIK 的预检样本 `data/derived/tsr-attribution/2026-12-25-focusalpha-fill/sample_ciks_30_2018.csv`（2018 年、非金融、按 operating_income 分三层各 10 家）；逐个调 FocusAlpha，输出 `focusalpha_coverage_precheck.csv`。
3. 预检通过后，分批按 CIK 调 `get_all_financials`，每批保存原始 JSON 快照。
4. 生成 `focusalpha_fill_wide.csv`，并与 SEC 宽表合并。
5. 输出覆盖率表，决定最终可用的起始年度。
