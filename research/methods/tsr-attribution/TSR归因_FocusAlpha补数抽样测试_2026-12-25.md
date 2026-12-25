# FocusAlpha 补数抽样测试

**目的**：检查 FocusAlpha 能否补上 SEC 交付缺失的核心字段。
**日期**：2026-12-25

## 1. 抽样与结果

以 SEC 交付中 FY2018 的宽表为底，抽取 `total_debt` 缺失的 5 个 CIK（均有营业利润、股数和现金），逐个调用 `get_balance_sheets(period="annual", report_period="2018-12-31")`：

| CIK | 公司/代码 | SEC total_debt | FocusAlpha total_debt | 结果 |
|---|---|---:|---:|---|
| 0001286225 | — | 缺失 | 308,976,000 | 补到 |
| 0000875045 | BIIB | 缺失 | 5,936,500,000 | 补到 |
| 0001462418 | ASPS | 缺失 | 331,476,000 | 补到 |
| 0000076605 | PATK | 缺失 | 630,501,000 | 补到 |
| 0000312257 | — | 缺失 | 2,125,102 | 补到 |

**5/5 补到 total_debt**。说明 SEC 宽表的 total_debt 低覆盖主要是标签映射问题，不是数据本身不存在。

## 2. 其他字段测试

| 测试 | 结果 |
|---|---|
| AAPL 年度三表 | 可取；balance 有 `total_debt`、`current_debt`、`non_current_debt`、`cash_and_equivalents`、`shareholders_equity`；income 有 `weighted_average_shares_diluted`；覆盖从 2006-09-30 起 |
| BIIB FY2018 | total_debt 5.94bn、equity_incl_nci 13.03bn、cash 1.22bn；`source_filed_at` 为 2020-02-06 |
| ATVI（已退市） | `search_companies(ticker="ATVI")` 无结果；按 CIK 0000718877 可取 FY2017–2022 利润表和资产负债表 |
| GOOGL FY2018 | 利润表可取，但 `weighted_average_shares_diluted` 为 null；`net_income_common_stock / earnings_per_share_diluted = 30.736bn / 2.185 ≈ 14.07bn` 可反推 |
| 小公司 CIK 0001442999、0001535635 | `get_income_statements` 返回空，不在覆盖范围 |
| CIK 0001403161 | 年度利润表返回空 |

## 3. 股票池测试

- `screen_companies(list_facets=true, country="US")` 显示美国公司 **6,280 家**（当前快照）。
- 工具说明：美国有基本面的 `sec_us_gaap` 约 **3,790 家**，是跟踪池（S&P 500 + IR 覆盖），不是全部 28,245 个 SEC 10-K CIK。
- `search_companies(ticker="TWTR")`、`search_companies(ticker="ATVI")` 均无结果；当前公司目录不含退市公司。
- FocusAlpha 的 `get_market_data` 日线从 2018-09-01 开始；对已退市 ATVI 不返回行情。

## 4. 结论

- FocusAlpha 可以作为 **total_debt 等缺失字段的补数源**，但只是部分覆盖（估计主要覆盖大中盘/被跟踪公司，小盘与部分大盘字段也可能缺失）。
- 不能只用 FocusAlpha 的当前公司目录做历史股票池；应使用 SEC 10-K 的 28,245 个 CIK 作候选池，再用 FocusAlpha 按 CIK 补数。
- FocusAlpha 财务行可能来自后续重述文件（`source_filed_at` 晚于原始 10-K），合并时必须标注，不覆盖 SEC 原值。
- 下一步：按 CIK 批量拉 `get_all_financials(period="annual")`，覆盖 FY2011–FY2024，先以 30 个 CIK 做覆盖率预检；同时另找 2015–2025 行情数据以支持 10 年窗口。
