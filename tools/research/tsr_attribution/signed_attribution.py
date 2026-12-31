"""Signed (Shapley) TSR attribution for endpoints with negative fundamentals.

The multiplicative identity P = IC * ROIC * (NI/NOPAT) * (1/S) * PE holds for
any signs as long as no factor is zero. Log attribution needs every factor
positive; Shapley attribution does not. It splits the exact price change
P1 - P0 across the five factors in an order-independent way, so loss-making
firms and negative invested capital are no longer dropped by construction.

Factors with a zero denominator (NOPAT = 0, NI = 0, IC = 0) are undefined and
must be reported as unresolved, never imputed.
"""
from __future__ import annotations

from itertools import combinations
from math import factorial

FACTORS5 = ("capital_growth", "roic_change", "profit_conversion", "net_shrink", "valuation")


def factors(ic, nopat, ni, shares, price):
    if not all(x is not None for x in (ic, nopat, ni, shares, price)):
        return None
    if ic == 0 or nopat == 0 or ni == 0 or shares == 0:
        return None
    return (ic, nopat / ic, ni / nopat, 1.0 / shares, price / (ni / shares))


def shapley_delta(f0, f1):
    """Exact additive split of P1 - P0 across the five factors."""
    n = len(f0)
    contrib = [0.0] * n
    idx = list(range(n))
    for i in idx:
        others = [j for j in idx if j != i]
        for k in range(n):
            w = factorial(k) * factorial(n - k - 1) / factorial(n)
            for S in combinations(others, k):
                prod0 = prod1 = 1.0
                for j in idx:
                    if j == i:
                        continue
                    use1 = j in S
                    prod0 *= f1[j] if use1 else f0[j]
                    prod1 *= f1[j] if use1 else f0[j]
                contrib[i] += w * ((prod1 * f1[i]) - (prod0 * f0[i]))
    return contrib


def window_attribution(a, b, total_return, years):
    """a, b: (ic, nopat, ni, shares, price); returns annualized contributions."""
    f0, f1 = factors(*a), factors(*b)
    if f0 is None or f1 is None:
        return None
    p0, p1 = a[4], b[4]
    delta = shapley_delta(f0, f1)
    price_return = (p1 - p0) / p0
    contrib = {k: v / p0 for k, v in zip(FACTORS5, delta)}
    contrib["distributions"] = total_return - price_return
    total = sum(contrib.values())
    annual = (1.0 + total) ** (1.0 / years) - 1.0
    scale = annual / total if abs(total) > 1e-12 else 1.0 / years
    return {k: v * scale for k, v in contrib.items()}, annual
