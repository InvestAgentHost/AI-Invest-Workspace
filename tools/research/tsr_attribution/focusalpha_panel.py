"""Run current-snapshot-conditioned FA annual TSR panel from saved field extracts.

This is an explicitly survivor-conditioned research sample, not a historically
complete security universe. Annual financial endpoints are retrospective,
including restated figures; the adapter does not impute unavailable numbers.
"""
from __future__ import annotations

import argparse
import csv
from datetime import date
import json
import math
from pathlib import Path
from statistics import mean, median

from engine import Endpoint, Interval, FACTORS, chain_attribution


def finite(x):
    return isinstance(x, (int, float)) and math.isfinite(x)


def positive(x):
    return finite(x) and x > 0


def year_end(y):
    return date(y, 12, 31)


def prices(c, y):
    p = c["prices"].get(str(y))
    if (p and p.get("symbol") == c["ticker"] and p.get("currency") == "USD"
            and positive(p.get("close")) and positive(p.get("adj_close"))):
        return p
    return None


def make_endpoint(c, y, p):
    """Latest common annual report period in that calendar year; never use a later period."""
    f = c.get("financial") or {}
    inc = {r["report_period"]: r for r in f.get("income", [])
           if r.get("report_period") and r["report_period"][:4] == str(y)}
    bal = {r["report_period"]: r for r in f.get("balance", [])
           if r.get("report_period") and r["report_period"][:4] == str(y)}
    dates = sorted(inc.keys() & bal.keys())
    if not dates or not p:
        return None, {"reason": "missing_matched_annual_report_or_price"}
    dt = dates[-1]
    a, b = inc[dt], bal[dt]
    op = a["operating_income"] if finite(a.get("operating_income")) else a.get("ebit")
    ni = a["net_income_common_stock"] if finite(a.get("net_income_common_stock")) else a.get("net_income")
    debt = b.get("total_debt")
    if not finite(debt) and all(finite(b.get(k)) for k in ["current_debt", "non_current_debt"]):
        debt = b["current_debt"] + b["non_current_debt"]
    eq = b["equity_incl_nci"] if finite(b.get("equity_incl_nci")) else b.get("shareholders_equity")
    cash = b.get("cash_and_equivalents")
    shares = a.get("weighted_average_shares_diluted")
    share_inferred = False
    if not positive(shares) and positive(ni) and positive(a.get("earnings_per_share_diluted")):
        shares = ni / a["earnings_per_share_diluted"]
        share_inferred = True
    ic = debt + eq - cash if all(finite(x) for x in (debt, eq, cash)) else None
    nopat = op * .75 if finite(op) else None
    m = dict(report_period=dt, income_filed=a.get("source_filed_at"), balance_filed=b.get("source_filed_at"),
             income_source=a.get("filing_url"), balance_source=b.get("filing_url"),
             currency=a.get("currency"), accounting_standard=a.get("accounting_standard"),
             operating_income=op, ebit_fallback=not finite(a.get("operating_income")),
             net_income=ni, debt=debt, equity=eq, cash=cash, invested_capital=ic,
             nopat=nopat, diluted_shares=shares, share_inferred=share_inferred,
             share_basis_as_of=a.get("share_basis_as_of"), price=p["close"], adj_close=p["adj_close"])
    if a.get("currency") != "USD" or b.get("currency") != "USD":
        m["reason"] = "non_usd_financials"
        return None, m
    if not all(positive(x) for x in [ic, nopat, ni, shares, p["close"]]):
        m["reason"] = "nonpositive_or_missing_financials"
        return None, m
    m["reason"] = ""
    m["roic"] = nopat / ic
    return Endpoint(ic, nopat, ni, shares, p["close"]), m


def event_between(c, y, z, p, q):
    """Conservative price/per-share corporate-action comparability check."""
    for event in c.get("split_events") or []:
        if event.get("symbol") != c["ticker"] or not event.get("date"):
            continue
        if str(year_end(y)) < event["date"] <= str(year_end(z)):
            if not event.get("restates_per_share") or event.get("type") == "spin-off":
                return True
    # Conservative flag for reverse-merger/reorganization years where
    # a split alone is not evidence of continuity.
    if c["ticker"] == "SYRE" and y < 2023 <= z:
        return True
    if c["ticker"] == "XPRO" and y < 2021 <= z:
        return True
    a, b = p.get("close_as_traded"), q.get("close_as_traded")
    if positive(a) and positive(b):
        r = (a / p["close"]) / (b / q["close"])
        standard = [.01,.02,.04,.05,.1,.125,1/6,.2,.25,1/3,.4,.5,2/3,.75,.8,
                    1,1.25,4/3,1.5,2,2.5,3,4,5,6,8,10,12,15,20,25,30,40,50,100]
        # vendor event history empty despite a price-factor change
        if c["ticker"] == "MIDD" and abs(r-1) > .015:
            return True
        if not any(abs(r/k-1) < .015 for k in standard):
            return True
    return False


def write_csv(path, rows):
    if not rows:
        raise ValueError(f"empty output: {path}")
    cols = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("x", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)


def summarize(rows, h, tag):
    v = [r["cagr"] for r in rows]
    avg = mean(v)
    var = mean((x-avg)**2 for x in v)
    out = dict(group=tag, horizon=h, companies=len({r["ticker"] for r in rows}), windows=len(rows),
               average_cagr=avg, median_cagr=median(v), negative_cagr=sum(x<0 for x in v),
               fully_attributable=sum(r["complete_operating"] for r in rows),
               unresolved_windows=sum(r["unresolved_intervals"]>0 for r in rows),
               corporate_action_windows=sum(r["corporate_intervals"]>0 for r in rows),
               mean_capital_roic=mean(r["capital_growth"]+r["roic_change"] for r in rows))
    for k in FACTORS:
        m = mean(r[k] for r in rows)
        out[k] = m
        out["share_"+k] = m/avg if avg else None
        out["variance_"+k] = mean((r[k]-m)*(r["cagr"]-avg) for r in rows)/var if var else None
    out["sum_error"] = sum(out[k] for k in FACTORS)-avg
    return out


def run(source, output):
    companies = []
    for file in sorted(source.glob("company_extract_*.jsonl")):
        companies.extend(json.loads(line) for line in file.read_text().splitlines() if line)
    assert len({c["cik"] for c in companies}) == len(companies)
    endpoints, rows, cohorts, exclusions = [], [], [], []
    endpoint_map = {}
    for c in companies:
        t = c["ticker"]
        endpoint_map[t] = {}
        for y in range(2018, 2026):
            p = prices(c, y)
            e, m = make_endpoint(c, y, p)
            endpoints.append(dict(ticker=t, year=y, sector=c["sector"], stratum=c["stratum"],
                                  price_date=p.get("date") if p else None, valid_endpoint=e is not None, **m))
            endpoint_map[t][y] = e
    for h in (5,6,7):
        for y in range(2018, 2026-h):
            formed = complete = 0
            for c in companies:
                t, z = c["ticker"], y+h
                if not prices(c,y):
                    exclusions.append(dict(ticker=t, start=y, end=z, horizon=h, reason="no_formation_price"))
                    continue
                formed += 1
                if not prices(c,z):
                    exclusions.append(dict(ticker=t, start=y, end=z, horizon=h, reason="no_exit_or_end_price"))
                    continue
                valid_years = [k for k in range(y,z+1) if prices(c,k)]
                intervals = []
                corp = gaps = 0
                for a,b in zip(valid_years, valid_years[1:]):
                    p,q = prices(c,a), prices(c,b)
                    gross, pgross=q["adj_close"]/p["adj_close"],q["close"]/p["close"]
                    ep1,ep2=endpoint_map[t][a],endpoint_map[t][b]
                    kind="corporate_action" if event_between(c,a,b,p,q) else "regular"
                    corp += kind=="corporate_action"
                    if b-a>1:
                        # Retain observed endpoint TSR; do not infer the unobserved annual path.
                        gaps += 1
                        ep1=ep2=None
                    intervals.append(Interval(year_end(a),year_end(b),gross,kind,pgross,ep1,ep2))
                result=chain_attribution(intervals,h,expected_start=year_end(y),expected_end=year_end(z))
                expected=(prices(c,z)["adj_close"]/prices(c,y)["adj_close"])**(1/h)-1
                assert math.isclose(result.annualized_return,expected,rel_tol=1e-9,abs_tol=1e-9)
                row=dict(ticker=t,sector=c["sector"],stratum=c["stratum"],start=y,end=z,horizon=h,
                         cagr=result.annualized_return, total_return=result.total_return,
                         unresolved_intervals=result.unresolved_intervals,corporate_intervals=corp,
                         gap_intervals=gaps,complete_operating=int(not (corp or gaps or result.unresolved_intervals)),
                         **result.annualized)
                a,b=endpoint_map[t][y],endpoint_map[t][z]
                row["roiic"]=(b.nopat-a.nopat)/(b.invested_capital-a.invested_capital) if a and b and b.invested_capital>a.invested_capital and not corp else None
                rows.append(row)
                complete+=1
            cohorts.append(dict(horizon=h,start=y,end=y+h,formation=formed,return_observed=complete,missing_end=formed-complete))
    summary=[]
    for h in (5,6,7):
        group=[r for r in rows if r["horizon"]==h]
        summary.append(summarize(group,h,"all_observed"))
        summary.append(summarize([r for r in group if r["complete_operating"]],h,"complete_operating"))
        summary.append(summarize([r for r in group if r["end"]==2025],h,"fixed_2025_end"))
        # Trimmed sensitivity, not primary estimate.
        sg=sorted(group,key=lambda r:r["cagr"])
        k=len(sg)//20
        summary.append(summarize(sg[k:len(sg)-k],h,"trimmed_5pct_each_tail"))
    seven=sorted([r for r in rows if r["horizon"]==7],key=lambda x:x["cagr"])
    q=len(seven)//4
    summary.extend([summarize(seven[:q],7,"bottom_quartile"),summarize(seven[-q:],7,"top_quartile")])
    sectors=[]
    for h in (5,6,7):
        for s in sorted({r["sector"] for r in rows}):
            a=[r for r in rows if r["horizon"]==h and r["sector"]==s]
            if a:
                sectors.append(summarize(a,h,s))
    # Retrospective direct-endpoint log attribution: comparable to pilot,
    # including positive endpoints despite intervening loss years.
    direct=[]
    for w in rows:
        a=endpoint_map[w["ticker"]][w["start"]]
        b=endpoint_map[w["ticker"]][w["end"]]
        if not a or not b or w["corporate_intervals"]:
            continue
        h=w["horizon"]
        total=math.log1p(w["total_return"])/h
        p=math.log(b.split_adjusted_price/a.split_adjusted_price)/h
        factors=[(math.log(v)-math.log(u))/h for u,v in zip(a.components(),b.components())]
        direct.append({**{k:w[k] for k in ["ticker","sector","stratum","start","end","horizon"]},
                       **dict(zip(FACTORS[:6],[*factors,total-p])),
                       "total_log":total,"cagr":w["cagr"]})
        assert math.isclose(sum(factors)+total-p,total,rel_tol=1e-9,abs_tol=1e-9)
    direct_summary=[]
    for h in (5,6,7):
        r=[w for w in direct if w["horizon"]==h]
        avg=mean(w["total_log"] for w in r)
        var=mean((w["total_log"]-avg)**2 for w in r)
        s=dict(horizon=h,windows=len(r),companies=len({w["ticker"] for w in r}),
               mean_total_log=avg,mean_cagr=mean(w["cagr"] for w in r))
        for k in FACTORS[:6]:
            m=mean(w[k] for w in r)
            s[k]=m
            s["variance_"+k]=mean((w[k]-m)*(w["total_log"]-avg) for w in r)/var if var else None
        direct_summary.append(s)
    for f,data in [("endpoints.csv",endpoints),("windows.csv",rows),("cohorts.csv",cohorts),
        ("exclusions.csv",exclusions),("summary.csv",summary),("sectors.csv",sectors),
        ("endpoint_log_attribution.csv",direct),("endpoint_log_summary.csv",direct_summary)]:
        write_csv(output/f,data)
    print(json.dumps({"candidates":len(companies),"windows":len(rows),
                      "companies":len({r["ticker"] for r in rows}),
                      "cohorts":cohorts,"summary":summary},ensure_ascii=False,indent=2))


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--source",type=Path,required=True)
    ap.add_argument("--output",type=Path,required=True)
    args=ap.parse_args()
    run(args.source,args.output)
