"""Formal 5-year TSR attribution: 2018->2023, 2019->2024, 2020->2025 cohorts.

Input: saved FocusAlpha field extracts (company_extract_*.jsonl) for the
129-company expanded sample. Output: cohort-level chain attribution,
direct endpoint log attribution, variance decomposition, sector/stratum
breakdown and ticker-cluster bootstrap confidence intervals.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
from pathlib import Path
from statistics import mean, median

from engine import Endpoint, Interval, FACTORS, chain_attribution
from focusalpha_panel import prices, make_endpoint, event_between, year_end

H = 5
COHORTS = [(2018, 2023), (2019, 2024), (2020, 2025)]


def load(source: Path):
    companies = []
    for f in sorted(source.glob("company_extract_*.jsonl")):
        companies.extend(json.loads(l) for l in f.read_text().splitlines() if l)
    assert len({c["cik"] for c in companies}) == len(companies)
    return companies


def build(companies):
    endpoints, rows, exclusions = [], [], []
    endpoint_map = {}
    for c in companies:
        t = c["ticker"]
        endpoint_map[t] = {}
        for y in range(2018, 2026):
            p = prices(c, y)
            e, m = make_endpoint(c, y, p)
            endpoints.append(dict(ticker=t, year=y, sector=c["sector"], stratum=c["stratum"],
                                  valid_endpoint=e is not None, **m))
            endpoint_map[t][y] = e
    for y, z in COHORTS:
        for c in companies:
            t = c["ticker"]
            p, q = prices(c, y), prices(c, z)
            if not p:
                exclusions.append(dict(ticker=t, start=y, end=z, horizon=H, reason="no_formation_price"))
                continue
            if not q:
                exclusions.append(dict(ticker=t, start=y, end=z, horizon=H, reason="no_exit_or_end_price"))
                continue
            years = [k for k in range(y, z + 1) if prices(c, k)]
            intervals, corp, gaps = [], 0, 0
            for a, b in zip(years, years[1:]):
                pa, pb = prices(c, a), prices(c, b)
                gross, pgross = pb["adj_close"] / pa["adj_close"], pb["close"] / pa["close"]
                ep1, ep2 = endpoint_map[t][a], endpoint_map[t][b]
                kind = "corporate_action" if event_between(c, a, b, pa, pb) else "regular"
                corp += kind == "corporate_action"
                if b - a > 1:
                    gaps += 1
                    ep1 = ep2 = None
                intervals.append(Interval(year_end(a), year_end(b), gross, kind, pgross, ep1, ep2))
            res = chain_attribution(intervals, H, expected_start=year_end(y), expected_end=year_end(z))
            row = dict(ticker=t, sector=c["sector"], stratum=c["stratum"], start=y, end=z, horizon=H,
                       cagr=res.annualized_return, total_return=res.total_return,
                       unresolved_intervals=res.unresolved_intervals, corporate_intervals=corp,
                       gap_intervals=gaps,
                       complete_operating=int(not (corp or gaps or res.unresolved_intervals)),
                       **res.annualized)
            a, b = endpoint_map[t][y], endpoint_map[t][z]
            row["roiic"] = ((b.nopat - a.nopat) / (b.invested_capital - a.invested_capital)
                            if a and b and b.invested_capital > a.invested_capital and not corp else None)
            rows.append(row)
    return endpoints, rows, exclusions, endpoint_map


def summarize(rows, tag, start=None, end=None):
    v = [r["cagr"] for r in rows]
    if not v:
        return None
    avg = mean(v)
    var = mean((x - avg) ** 2 for x in v)
    out = dict(group=tag, start=start, end=end, horizon=H, companies=len({r["ticker"] for r in rows}),
               windows=len(rows), average_cagr=avg, median_cagr=median(v),
               negative_cagr=sum(x < 0 for x in v),
               complete_operating=sum(r["complete_operating"] for r in rows),
               unresolved_windows=sum(r["unresolved_intervals"] > 0 for r in rows),
               corporate_action_windows=sum(r["corporate_intervals"] > 0 for r in rows))
    for k in FACTORS:
        m = mean(r[k] for r in rows)
        out[k] = m
        out["variance_" + k] = (mean((r[k] - m) * (r["cagr"] - avg) for r in rows) / var) if var else None
    out["sum_error"] = sum(out[k] for k in FACTORS) - avg
    return out


def direct_log(rows, endpoint_map):
    out = []
    for w in rows:
        a = endpoint_map[w["ticker"]][w["start"]]
        b = endpoint_map[w["ticker"]][w["end"]]
        if not a or not b or w["corporate_intervals"]:
            continue
        total = math.log1p(w["total_return"]) / H
        p = math.log(b.split_adjusted_price / a.split_adjusted_price) / H
        factors = [(math.log(v) - math.log(u)) / H for u, v in zip(a.components(), b.components())]
        out.append({**{k: w[k] for k in ["ticker", "sector", "stratum", "start", "end"]},
                    **dict(zip(FACTORS[:6], [*factors, total - p])),
                    "total_log": total, "cagr": w["cagr"]})
    return out


def direct_summary(rows, tag, start=None, end=None):
    if not rows:
        return None
    avg = mean(w["total_log"] for w in rows)
    var = mean((w["total_log"] - avg) ** 2 for w in rows)
    s = dict(group=tag, start=start, end=end, windows=len(rows), companies=len({w["ticker"] for w in rows}),
             mean_total_log=avg, mean_cagr=mean(w["cagr"] for w in rows))
    for k in FACTORS[:6]:
        m = mean(w[k] for w in rows)
        s[k] = m
        s["variance_" + k] = mean((w[k] - m) * (w["total_log"] - avg) for w in rows) / var if var else None
    return s


def bootstrap(rows, n=2000, seed=20261228):
    """Cluster bootstrap by ticker: resample companies, keep all their windows."""
    by = {}
    for r in rows:
        by.setdefault(r["ticker"], []).append(r)
    tickers = sorted(by)
    rng = random.Random(seed)
    draws = []
    for _ in range(n):
        pick = [rng.choice(tickers) for _ in tickers]
        sample = [r for t in pick for r in by[t]]
        v = [r["cagr"] for r in sample]
        avg = mean(v)
        var = mean((x - avg) ** 2 for x in v)
        d = {"average_cagr": avg, "median_cagr": median(v)}
        for k in FACTORS:
            m = mean(r[k] for r in sample)
            d[k] = m
            d["variance_" + k] = mean((r[k] - m) * (r["cagr"] - avg) for r in sample) / var if var else None
        draws.append(d)
    def ci(key):
        xs = sorted(d[key] for d in draws if d[key] is not None)
        if not xs:
            return (None, None)
        return xs[int(0.025 * (len(xs) - 1))], xs[int(0.975 * (len(xs) - 1))]
    keys = ["average_cagr", "median_cagr"] + list(FACTORS) + ["variance_" + k for k in FACTORS]
    return {k: ci(k) for k in keys}


def write(path, rows):
    if not rows:
        raise ValueError(path)
    cols = list(dict.fromkeys(k for r in rows for k in r))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)

    companies = load(args.source)
    endpoints, rows, exclusions, endpoint_map = build(companies)
    dlog = direct_log(rows, endpoint_map)

    summary = [summarize(rows, "all_observed_5y")]
    for y, z in COHORTS:
        summary.append(summarize([r for r in rows if r["start"] == y], "cohort", y, z))
    summary.append(summarize([r for r in rows if r["complete_operating"]], "complete_operating_5y"))
    for y, z in COHORTS:
        summary.append(summarize([r for r in rows if r["start"] == y and r["complete_operating"]],
                                 "cohort_complete_operating", y, z))
    summary.append(summarize([r for r in rows if r["start"] == 2018], "fixed_start_2018", 2018, 2023))
    summary.append(summarize([r for r in rows if r["end"] == 2025], "fixed_end_2025", 2020, 2025))

    dsum = [direct_summary(dlog, "all_5y")]
    for y, z in COHORTS:
        dsum.append(direct_summary([w for w in dlog if w["start"] == y], "cohort", y, z))

    sector, stratum = [], []
    for s in sorted({r["sector"] for r in rows}):
        sector.append(summarize([r for r in rows if r["sector"] == s], s))
    for s in sorted({r["stratum"] for r in rows}):
        stratum.append(summarize([r for r in rows if r["stratum"] == s], s))

    boot = []
    for tag, sel in [("all_observed_5y", rows)] + [
            (f"cohort_{y}", [r for r in rows if r["start"] == y]) for y, _ in COHORTS]:
        ci = bootstrap(sel)
        for k, (lo, hi) in ci.items():
            boot.append(dict(group=tag, metric=k, low=lo, high=hi))

    write(args.output / "formal_5y_windows.csv", rows)
    write(args.output / "formal_5y_summary.csv", summary)
    write(args.output / "formal_5y_direct_log.csv", dlog)
    write(args.output / "formal_5y_direct_log_summary.csv", dsum)
    write(args.output / "formal_5y_sector.csv", sector)
    write(args.output / "formal_5y_stratum.csv", stratum)
    write(args.output / "formal_5y_bootstrap_ci.csv", boot)
    write(args.output / "formal_5y_exclusions.csv", exclusions)
    print(json.dumps({"companies": len(companies), "windows": len(rows),
                      "direct_windows": len(dlog),
                      "summary": [{k: (round(v, 6) if isinstance(v, float) else v) for k, v in s.items()
                                   if k in ("group", "start", "end", "windows", "companies", "average_cagr",
                                            "median_cagr", "complete_operating", "unresolved_windows")}
                                  for s in summary]}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
