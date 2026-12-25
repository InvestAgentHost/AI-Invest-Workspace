from datetime import date
import math
import unittest

from tools.research.tsr_attribution.engine import (
    Endpoint, Interval, chain_attribution, cohort_years, interval_contributions,
)


def d(y):
    return date(y, 12, 31)


class AttributionTests(unittest.TestCase):
    def test_regular_positive(self):
        a = Endpoint(100, 20, 15, 10, 15)
        b = Endpoint(120, 30, 24, 9, 30)
        row = Interval(d(2005), d(2006), 2.1, price_gross=2, first=a, last=b)
        c = interval_contributions(row)
        self.assertAlmostEqual(sum(c.values()), 1.1)
        self.assertGreater(c["capital_growth"], 0)
        self.assertGreater(c["roic_change"], 0)
        self.assertGreater(c["net_shrink"], 0)
        self.assertGreater(c["distributions"], 0)
        self.assertEqual(c["unresolved"], 0)

    def test_bankruptcy_includes_pre_exit_wealth(self):
        a = Endpoint(100, 20, 15, 10, 15)
        b = Endpoint(120, 30, 24, 9, 30)
        rows = [
            Interval(d(2005), d(2006), 2.0, price_gross=2, first=a, last=b),
            Interval(d(2006), d(2007), 0.0, kind="exit"),
            Interval(d(2007), d(2025), 1.0, kind="cash"),
        ]
        result = chain_attribution(rows, 20, expected_start=d(2005), expected_end=d(2025))
        self.assertEqual(result.annualized_return, -1.0)
        self.assertAlmostEqual(result.annualized["exit_event"], -2.0)
        self.assertAlmostEqual(sum(result.annualized.values()), -1.0)
        self.assertEqual(result.exit_intervals, 1)

    def test_acquisition_then_cash(self):
        rows = [
            Interval(d(2005), d(2006), 1.3, kind="exit"),
            Interval(d(2006), d(2010), 1.0, kind="cash"),
        ]
        r = chain_attribution(rows, 5, expected_start=d(2005), expected_end=d(2010))
        self.assertAlmostEqual(r.annualized_return, 1.3 ** .2 - 1)
        self.assertAlmostEqual(r.annualized["exit_event"], r.annualized_return)

    def test_negative_earnings_preserve_tsr_and_distributions(self):
        a = Endpoint(100, -5, -10, 10, 15)
        b = Endpoint(120, 10, 7, 12, 9)
        c = interval_contributions(
            Interval(d(2005), d(2006), 0.65, price_gross=0.6, first=a, last=b))
        self.assertAlmostEqual(sum(c.values()), -0.35)
        self.assertLess(c["unresolved"], 0)
        self.assertGreater(c["distributions"], 0)

    def test_flat_total_return_offsetting_factors(self):
        a = Endpoint(100, 20, 15, 10, 15)
        b = Endpoint(120, 24, 18, 10, 15)
        row = Interval(d(2005), d(2006), 1, price_gross=1, first=a, last=b)
        c = interval_contributions(row)
        self.assertAlmostEqual(sum(c.values()), 0)
        self.assertGreater(c["capital_growth"], 0)
        self.assertLess(c["valuation"], 0)

    def test_missing_return_never_imputed(self):
        with self.assertRaises(ValueError):
            interval_contributions(Interval(d(2005), d(2006), None))

    def test_missing_cash_period_rejected(self):
        with self.assertRaises(ValueError):
            chain_attribution([Interval(d(2005), d(2006), 1.3, kind="exit")],
                              5, expected_start=d(2005), expected_end=d(2010))

    def test_gap_rejected(self):
        with self.assertRaises(ValueError):
            chain_attribution([
                Interval(d(2005), d(2006), 1.0, kind="unresolved"),
                Interval(d(2007), d(2010), 1.0, kind="unresolved"),
            ], 5, expected_start=d(2005), expected_end=d(2010))

    def test_cohort_counts(self):
        a = cohort_years()
        self.assertEqual({h: sum(i[2] == h for i in a) for h in [5, 10, 15, 20]},
                         {5: 16, 10: 11, 15: 6, 20: 1})

    def test_split_basis_mismatch_unresolved(self):
        a = Endpoint(100, 20, 15, 10, 15)
        b = Endpoint(120, 30, 24, 9, 30)
        c = interval_contributions(
            Interval(d(2005), d(2006), 1.5, price_gross=1.5, first=a, last=b))
        self.assertAlmostEqual(c["unresolved"], .5)
        self.assertEqual(c["valuation"], 0)


if __name__ == "__main__":
    unittest.main()
