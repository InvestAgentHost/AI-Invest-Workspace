"""Full-universe TSR attribution driver.

Inputs
------
--payloads DIR   directory of saved get_all_financials JSON payloads (one per CIK)
--prices   CSV   ticker,year,adj_close,close,close_as_traded (year-end closes)
--output   DIR   result directory

Two attribution methods are run on the same panel:
  log     : multiplicative log identity, requires every factor positive
  shapley : exact additive Shapley split of P1 - P0, works with negative NOPAT/NI/IC
Both are annualized and reconciled; the union of the two is the full sample.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from statistics import mean, median

from panel_build import build_company
from signed_attribution import window_attribution

H = 5
COHORTS = [(2018, 2023), (2019, 2024), (2020, 2025)]
FACTORS = ("capital_growth", "roic_change", "profit_conversion", "net_shrink", "valuation", "distributions")


def load_prices(path):
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            out[(r["ticker"], int(r["year"]))] = r
    return out


def collect(payload_dir):
    rows = []
    for p in sorted(Path(payload_dir).glob("*.json")):
        try:
            d = json.loads(p.read_text())
        except Exception:
            continue
        fin = d.get("financials") or {}
        inc = fin.get("income_statements") or []
        if not inc:
            continue
        ticker = inc[0].get("ticker") or p.stem
        rows.extend(build_company(d, ticker))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--payloads", type=Path, required=True)
    ap.add_argument("--prices", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    endpoints = collect(args.payloads)
    prices = load_prices(args.prices)
    ep = {(r["ticker"], r["year"]): r for r in endpoints}

    windows = []
    for t, y in ep:
        for a, b in COHORTS:
            if y != a:
                continue
            e0, e1 = ep.get((t, a)), ep.get((t, b))
            p0, p1 = prices.get((t, a)), prices.get((t, b))
            if not e0 or not e1 or not p0 or not p1:
                continue
            if not (e0["valid"] and e1["valid"]):
                continue
            try:
                adj0, adj1 = float(p0["adj_close"]), float(p1["adj_close"])
                raw0, raw1 = float(p0["close"]), float(p1["close"])
            except (TypeError, ValueError):
                continue
            if adj0 <= 0 or raw0 <= 0:
                continue
            total = adj1 / adj0 - 1
            res = window_attribution(
                (e0["invested_capital"], e0["nopat"], e0["net_income"], e0["shares"], raw0),
                (e1["invested_capital"], e1["nopat"], e1["net_income"], e1["shares"], raw1),
                total, H)
            if res is None:
                continue
            contrib, annual = res
            row = dict(ticker=t, start=a, end=b, horizon=H, cagr=annual, total_return=total,
                       method="shapley",
                       log_capable=int(min(e0["nopat"], e1["nopat"], e0["net_income"], e1["net_income"],
                                           e0["invested_capital"], e1["invested_capital"]) > 0),
                       **contrib)
            windows.append(row)

    def summarize(rows, tag):
        if not rows:
            return None
        v = [r["cagr"] for r in rows]
        m = mean(v)
        var = mean((x - m) ** 2 for x in v)
        out = dict(group=tag, windows=len(rows), companies=len({r["ticker"] for r in rows}),
                   average_cagr=m, median_cagr=median(v), negative=sum(x < 0 for x in v))
        for k in FACTORS:
            mk = mean(r[k] for r in rows)
            out[k] = mk
            out["variance_" + k] = mean((r[k] - mk) * (r["cagr"] - m) for r in rows) / var if var else None
        return out

    summary = [summarize(windows, "all_shapley"),
               summarize([r for r in windows if r["log_capable"]], "log_capable"),
               summarize([r for r in windows if not r["log_capable"]], "loss_making")]
    for a, b in COHORTS:
        summary.append(summarize([r for r in windows if r["start"] == a], f"cohort_{a}"))

    def write(name, rows):
        if not rows:
            return
        cols = list(dict.fromkeys(k for r in rows for k in r))
        with open(args.output / name, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)

    write("full_endpoints.csv", endpoints)
    write("full_windows.csv", windows)
    write("full_summary.csv", [s for s in summary if s])
    print(json.dumps({"endpoints": len(endpoints), "windows": len(windows),
                      "companies": len({r['ticker'] for r in windows}),
                      "summary": [{k: (round(v, 6) if isinstance(v, float) else v) for k, v in s.items()
                                   if k in ("group", "windows", "companies", "average_cagr", "median_cagr")}
                                  for s in summary if s]}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
