"""Build annual TSR endpoints from raw FocusAlpha payloads, with explicit fallbacks.

Reads the JSON payloads returned by get_all_financials (financials.income_statements,
balance_sheets, cash_flow_statements) and produces one endpoint row per company-year.
Every fallback is recorded; nothing is imputed silently.

Fallback chains
---------------
NOPAT:  operating_income -> ebit -> pretax_income + interest_expense (reconstructed EBIT)
Debt:   total_debt -> long_term_debt_incl_current -> current_debt + non_current_debt
        -> finance_lease_liability (only if every other debt line is absent)
Shares: weighted_average_shares_diluted -> weighted_average_shares
        -> net_income / earnings_per_share_diluted -> outstanding_shares (year-end)
Equity: equity_incl_nci -> shareholders_equity + minority_interest -> shareholders_equity
"""
from __future__ import annotations

import json
from pathlib import Path


def num(x):
    return x if isinstance(x, (int, float)) else None


def pick(rows, year):
    cand = [r for r in rows if str(r.get("report_period", ""))[:4] == str(year) and r.get("fiscal_period") == "FY"]
    return max(cand, key=lambda r: r["report_period"]) if cand else None


def nopat_of(a):
    op = num(a.get("operating_income"))
    if op is not None:
        return op, "operating_income"
    ebit = num(a.get("ebit"))
    if ebit is not None:
        return ebit, "ebit"
    pre, inte = num(a.get("pretax_income")), num(a.get("interest_expense"))
    if pre is not None and inte is not None:
        return pre + inte, "pretax_plus_interest"
    return None, "missing"


def ni_of(a):
    ni = num(a.get("net_income_common_stock"))
    if ni is not None:
        return ni, "net_income_common_stock"
    ni = num(a.get("net_income"))
    return (ni, "net_income") if ni is not None else (None, "missing")


def debt_of(b):
    for key in ("total_debt", "long_term_debt_incl_current"):
        v = num(b.get(key))
        if v is not None:
            return v, key
    cur, non = num(b.get("current_debt")), num(b.get("non_current_debt"))
    if cur is not None and non is not None:
        return cur + non, "current_plus_noncurrent"
    fin = num(b.get("finance_lease_liability"))
    if fin is not None:
        return fin, "finance_lease_only"
    return None, "missing"


def equity_of(b):
    v = num(b.get("equity_incl_nci"))
    if v is not None:
        return v, "equity_incl_nci"
    sh, mi = num(b.get("shareholders_equity")), num(b.get("minority_interest"))
    if sh is not None and mi is not None:
        return sh + mi, "holders_plus_nci"
    if sh is not None:
        return sh, "holders_only"
    return None, "missing"


def shares_of(a, b, ni):
    for key in ("weighted_average_shares_diluted", "weighted_average_shares"):
        v = num(a.get(key))
        if v is not None and v > 0:
            return v, key
    eps = num(a.get("earnings_per_share_diluted"))
    if ni is not None and ni > 0 and eps is not None and eps > 0:
        return ni / eps, "ni_over_eps"
    v = num(b.get("outstanding_shares"))
    if v is not None and v > 0:
        return v, "outstanding_shares"
    return None, "missing"


def build_company(payload, ticker):
    fin = payload.get("financials") or {}
    inc = fin.get("income_statements") or []
    bal = fin.get("balance_sheets") or []
    out = []
    for y in range(2018, 2026):
        a, b = pick(inc, y), pick(bal, y)
        if not a or not b:
            out.append(dict(ticker=ticker, year=y, valid=False, reason="missing_statement"))
            continue
        op, op_src = nopat_of(a)
        ni, ni_src = ni_of(a)
        debt, debt_src = debt_of(b)
        eq, eq_src = equity_of(b)
        cash = num(b.get("cash_and_equivalents"))
        sh, sh_src = shares_of(a, b, ni)
        ic = debt + eq - cash if None not in (debt, eq, cash) else None
        out.append(dict(ticker=ticker, year=y, report_period=a["report_period"],
                        operating_income=op, op_source=op_src,
                        net_income=ni, ni_source=ni_src,
                        debt=debt, debt_source=debt_src,
                        equity=eq, equity_source=eq_src, cash=cash,
                        invested_capital=ic,
                        nopat=op * 0.75 if op is not None else None,
                        shares=sh, shares_source=sh_src,
                        valid=all(x is not None for x in (ic, op, ni, sh, cash))))
    return out


def load_payloads(directory: Path):
    for p in sorted(directory.glob("*.json")):
        try:
            d = json.loads(p.read_text())
        except Exception:
            continue
        fin = (d.get("financials") or {})
        rows = fin.get("income_statements") or []
        if rows:
            yield p.stem, d
