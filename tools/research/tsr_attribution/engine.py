"""Provider-independent chained TSR attribution, including terminal zero wealth.

Market/security identity, period coverage, corporate actions and filing-date
joins must be validated by the upstream adapter. Amounts are in a consistent
currency and prices/shares on a consistent split basis. No missing return is
imputed. Outputs are decimal returns, not percentages.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import math
from typing import Iterable

FACTORS = (
    "capital_growth", "roic_change", "profit_conversion", "net_shrink",
    "valuation", "distributions", "exit_event", "corporate_action",
    "cash_return", "unresolved",
)
KINDS = {"regular", "exit", "cash", "corporate_action", "unresolved"}


@dataclass(frozen=True)
class Endpoint:
    invested_capital: float
    nopat: float
    net_income: float
    diluted_shares: float
    split_adjusted_price: float

    def components(self) -> tuple[float, ...]:
        vals = (self.invested_capital, self.nopat, self.net_income,
                self.diluted_shares, self.split_adjusted_price)
        if not all(math.isfinite(x) and x > 0 for x in vals):
            raise ValueError("endpoint is nonpositive or missing")
        ic, nopat, ni, shares, price = vals
        return ic, nopat / ic, ni / nopat, 1 / shares, price / (ni / shares)


@dataclass(frozen=True)
class Interval:
    start: date
    end: date
    total_gross: float | None  # validated TSR gross multiplier, including event if applicable
    kind: str = "regular"
    price_gross: float | None = None  # split-adjusted price-only gross multiplier
    first: Endpoint | None = None
    last: Endpoint | None = None


@dataclass(frozen=True)
class Attribution:
    total_return: float
    annualized_return: float
    cumulative: dict[str, float]
    annualized: dict[str, float]
    unresolved_intervals: int
    exit_intervals: int


def _blank() -> dict[str, float]:
    return {k: 0.0 for k in FACTORS}


def _scale_log_to_simple(log_total: float) -> float:
    return math.expm1(log_total) / log_total if abs(log_total) > 1e-10 else 1.0


def _price_pieces(row: Interval) -> list[float] | None:
    """Validate the endpoint basis against the independently observed price return."""
    price_gross = row.price_gross
    if price_gross is None or not math.isfinite(price_gross) or price_gross <= 0:
        return None
    if row.first is None or row.last is None:
        return None
    try:
        a, b = row.first.components(), row.last.components()
        parts = [math.log(y) - math.log(x) for x, y in zip(a, b)]
        if math.isclose(sum(parts), math.log(price_gross), rel_tol=1e-8, abs_tol=1e-8):
            return parts
    except ValueError:
        return None
    return None


def interval_contributions(row: Interval) -> dict[str, float]:
    """Exactly add to one-period simple total return, or fail on missing TSR.

    'distributions' is the total-return/price-return bridge, not necessarily
    pure cash dividends. The adapter must separate special distributions
    or flag their intervals as corporate actions if not comparable.
    """
    if row.kind not in KINDS:
        raise ValueError(f"unknown interval kind: {row.kind}")
    gross = row.total_gross
    if gross is None or not math.isfinite(gross) or gross < 0:
        raise ValueError("missing/invalid total return; do not impute")
    out = _blank()
    if row.kind in {"exit", "cash", "corporate_action", "unresolved"}:
        key = {
            "exit": "exit_event", "cash": "cash_return",
            "corporate_action": "corporate_action", "unresolved": "unresolved",
        }[row.kind]
        out[key] = gross - 1
        return out
    if gross == 0:
        raise ValueError("zero wealth must carry explicit exit/unresolved flag")

    L = math.log(gross)
    price_gross = row.price_gross
    if price_gross is None or not math.isfinite(price_gross) or price_gross <= 0:
        out["unresolved"] = gross - 1
        return out
    price_log = math.log(price_gross)
    pieces = _price_pieces(row)
    factor = _scale_log_to_simple(L)
    if pieces is None:
        out["unresolved"] = price_log * factor
    else:
        for k, v in zip(FACTORS[:5], pieces):
            out[k] = v * factor
    out["distributions"] = (L - price_log) * factor
    if not math.isclose(sum(out.values()), gross - 1, abs_tol=1e-9, rel_tol=1e-9):
        raise ArithmeticError("interval attribution does not reconcile")
    return out


def chain_attribution(intervals: Iterable[Interval], years: int,
                      *, expected_start: date, expected_end: date) -> Attribution:
    """Attribute a fixed cohort holding window, including post-exit cash.

    Intervals must be contiguous and cover the entire requested horizon;
    a delisting requires an explicit exit event and subsequent cash intervals.
    Wealth weights preserve the economic history before total loss.
    """
    rows = list(intervals)
    if years <= 0 or not rows:
        raise ValueError("positive horizon and nonempty intervals required")
    if rows[0].start != expected_start or rows[-1].end != expected_end:
        raise ValueError("intervals do not cover requested holding window")
    if expected_end.year - expected_start.year != years:
        raise ValueError("horizon does not match cohort years")
    wealth, out = 1.0, _blank()
    prev = expected_start
    exited = False
    unresolved_n, exit_n = 0, 0
    for row in rows:
        if row.start != prev or row.end <= row.start:
            raise ValueError("intervals overlap, are unordered or have a gap")
        if exited and row.kind != "cash":
            raise ValueError("after terminal exit, only explicit cash intervals allowed")
        if row.kind == "cash" and not exited:
            raise ValueError("cash before terminal exit is not allowed")
        c = interval_contributions(row)
        for k in FACTORS:
            out[k] += wealth * c[k]
        wealth *= row.total_gross  # already validated by interval_contributions
        if row.kind == "exit":
            exited, exit_n = True, exit_n + 1
        if row.kind == "unresolved" or (row.kind == "regular" and _price_pieces(row) is None):
            unresolved_n += 1
        prev = row.end
    cumulative = wealth - 1
    if not math.isclose(sum(out.values()), cumulative, abs_tol=1e-8, rel_tol=1e-8):
        raise ArithmeticError("cumulative attribution does not reconcile")
    annual = -1.0 if wealth == 0 else math.expm1(math.log(wealth) / years)
    scale = annual / cumulative if abs(cumulative) > 1e-10 else 1.0 / years
    annualized = {k: v * scale for k, v in out.items()}
    if not math.isclose(sum(annualized.values()), annual, abs_tol=1e-8, rel_tol=1e-8):
        raise ArithmeticError("annualized attribution does not reconcile")
    return Attribution(cumulative, annual, out, annualized, unresolved_n, exit_n)


def cohort_years(first: int = 2005, last: int = 2025,
                 horizons: Iterable[int] = (5, 10, 15, 20)) -> list[tuple[int, int, int]]:
    """(formation year, target end year, horizon) on annual formation dates."""
    return [(y, y + h, h) for h in horizons for y in range(first, last - h + 1)]
