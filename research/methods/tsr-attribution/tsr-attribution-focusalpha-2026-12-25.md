---
id: session-2026-12-25-tsr-attribution-focusalpha
type: research-session
title: 美股TSR归因：10年以内维度与FocusAlpha补数
date: 2026-12-25
status: in-progress
related: ["tsr-attribution-formal-2026-12-24.md", "tsr-attribution-focusalpha-expanded-2026-12-24.md"]
tags: [TSR, ROIC, FocusAlpha]
---

# 10年以内维度与FocusAlpha补数

## 决策

- 15 年、20 年持有期删除；只研究 5 年、10 年。
- 数据源：FocusAlpha 为主补数源，SEC 10-K 交付为 as-reported 底表；不再依赖 Fiscal AI。
- 股票池：以 SEC 10-K 交付的 28,245 个 CIK 为候选池，FocusAlpha 当前美国公司列表仅作对照；接受无法完整识别退市/交易所的局限。
- 时间范围：以 SEC 交付可用的 2012–2025 为主；5 年窗口形成年度 2012–2020；10 年窗口 2012–2015。具体起始年度待 FocusAlpha 补数后的覆盖率确认。

## FocusAlpha 测试结论

- 财务接口包含 `total_debt`、`current_debt`、`non_current_debt`、`shareholders_equity`、`cash_and_equivalents`、`operating_income`、`net_income`、`weighted_average_shares_diluted` 等字段。
- FY2018 `total_debt` 缺失的 5 家抽样 CIK，FocusAlpha 全部补到。
- 退市 ATVI 可按 CIK 取到 2017–2022 年报表；但当前公司目录不含 ATVI、TWTR。
- `weighted_average_shares_diluted` 仍有缺失（GOOGL FY2018 为 null），可用 `net_income_common_stock / earnings_per_share_diluted` 反推。
- FocusAlpha 日线从 2018-09-01 起；10 年窗口需另找行情数据。

## 下一步

1. 用 SEC `companies.csv` 生成候选 CIK，按 SIC 剔除金融与 REIT。
2. 对 30 个 CIK 预检后批量拉 FocusAlpha annual 三表（FY2011–FY2024）。
3. 生成 focusalpha fill 宽表、覆盖表和失败表。
4. 评估 5 年与 10 年可用的 formation 年度。
