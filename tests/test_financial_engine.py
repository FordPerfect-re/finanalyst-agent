import unittest
from datetime import date
from decimal import ROUND_DOWN, Decimal, localcontext

from finanalyst_agent.financial_engine import calculate_financial_metrics


def june_income(year, **amounts):
    return (f"{year - 1}-07-01", f"{year}-06-30", amounts, "test-income")


def balance(as_of, **amounts):
    return (as_of, amounts, "test-balance")


def june_cash_flow(year, **amounts):
    return (f"{year - 1}-07-01", f"{year}-06-30", amounts, "test-cash-flow")


class FinancialEngineTests(unittest.TestCase):
    def test_microsoft_annual_metrics_match_independent_10k_benchmarks(self):
        # Item 8 of FY2026 supplies the income amounts; FY2026 and FY2025
        # supply the balance amounts. Figures are converted from millions to USD.
        million = 1_000_000
        income_keys = ("revenue", "cost_of_revenue", "gross_profit", "operating_income", "net_income")
        filings = (
            (2026, "0001193125-26-323660", (331839, 106374, 225465, 155237, 133749), 758376, 442387),
            (2025, "0000950170-25-100235", (281724, 87831, 193893, 128528, 101832), 619003, 343479),
            (2024, "0000950170-24-087843", (245122, 74114, 171008, 109433, 88136), 512163, 268477),
        )
        income = []
        balances = []
        for year, accession, values, assets, equity in filings:
            period_end = f"{year}-06-30"
            amounts = dict(zip(income_keys, (value * million for value in values), strict=True))
            income.append((f"{year - 1}-07-01", period_end, amounts, accession))
            balances.append((period_end, {"assets": assets * million, "stockholders_equity": equity * million}, accession))
        report = calculate_financial_metrics(iter(income), iter(reversed(balances)))
        fy2024, fy2025, fy2026 = report.annual
        self.assertEqual([row.period_end.year for row in report.annual], [2024, 2025, 2026])
        self.assertEqual(fy2024.period_start, date(2023, 7, 1))
        self.assert_unavailable(fy2024.revenue_growth, "missing_prior_year")
        self.assert_unavailable(fy2024.net_income_growth, "missing_prior_year")
        self.assert_unavailable(fy2024.roe, "missing_opening_balance")
        self.assert_unavailable(fy2024.roa, "missing_opening_balance")

        metrics = (
            "revenue_growth", "net_income_growth", "gross_profit_margin", "operating_margin",
            "net_profit_margin", "roe", "roa",
        )
        expected = (
            (fy2024, metrics[2:5], ("0.69764444", "0.44644300", "0.35955973")),
            (fy2025, metrics, (
                "0.14932156", "0.15539621", "0.68823742", "0.45621956", "0.36146015", "0.33280824", "0.18004784",
            )),
            (fy2026, metrics, (
                "0.17788687", "0.31342800", "0.67944093", "0.46780818", "0.40305389", "0.34038627", "0.19420798",
            )),
        )
        for row, names, values in expected:
            for name, value in zip(names, values, strict=True):
                with self.subTest(year=row.period_end.year, metric=name):
                    result = getattr(row, name)
                    self.assertIsNone(result.unavailable_reason)
                    self.assertEqual(result.value.quantize(Decimal("0.00000001")), Decimal(value))
        cagr = report.revenue_cagr
        self.assertEqual(
            (cagr.first_period_end, cagr.last_period_end, cagr.years),
            (date(2024, 6, 30), date(2026, 6, 30), 2),
        )
        self.assertIsNone(cagr.result.unavailable_reason)
        self.assertEqual(cagr.result.value.quantize(Decimal("0.00000001")), Decimal("0.16351656"))

    def test_zero_denominators_and_zero_numerators_are_distinct(self):
        income = [june_income(2024, revenue=0, net_income=0), june_income(2025, revenue=100, net_income=0)]
        balances = [
            balance("2024-06-30", stockholders_equity=-100, assets=0),
            balance("2025-06-30", stockholders_equity=100, assets=0),
        ]
        report = calculate_financial_metrics(income, balances)
        prior, current = report.annual
        self.assert_unavailable(prior.net_profit_margin, "zero_denominator")
        self.assert_unavailable(current.revenue_growth, "zero_denominator")
        self.assert_unavailable(current.net_income_growth, "zero_denominator")
        self.assert_unavailable(current.roe, "zero_denominator")
        self.assert_unavailable(current.roa, "zero_denominator")
        self.assert_unavailable(report.revenue_cagr.result, "zero_denominator")
        self.assertEqual(current.net_profit_margin.value, Decimal(0))

    def test_growth_from_a_loss_is_unavailable_and_growth_into_loss_is_signed(self):
        for base, current, expected in ((-10, -5, None), (-10, 5, None), (10, -5, Decimal("-1.5"))):
            with self.subTest(base=base, current=current):
                income = [june_income(2024, net_income=base), june_income(2025, net_income=current, revenue=100)]
                row = calculate_financial_metrics(income, []).annual[-1]
                if expected is None:
                    self.assert_unavailable(row.net_income_growth, "negative_base")
                else:
                    self.assertEqual(row.net_income_growth.value, expected)
                self.assertEqual(row.net_profit_margin.value, Decimal(current) / 100)

    def test_missing_values_only_affect_dependent_metrics(self):
        income = [june_income(2024, revenue=None), june_income(2025, revenue=100, gross_profit=40, net_income=10)]
        balances = [
            balance("2024-06-30", stockholders_equity=40, assets=100),
            balance("2025-06-30", stockholders_equity=None, assets=150),
        ]
        report = calculate_financial_metrics(income, balances)
        row = report.annual[-1]
        self.assert_unavailable(row.revenue_growth, "missing_input")
        self.assert_unavailable(row.net_income_growth, "missing_input")
        self.assert_unavailable(row.operating_margin, "missing_input")
        self.assert_unavailable(row.roe, "missing_closing_balance")
        self.assert_unavailable(report.revenue_cagr.result, "missing_input")
        self.assertEqual(row.gross_profit_margin.value, Decimal("0.4"))
        self.assertEqual(row.roa.value, Decimal("0.08"))

    def test_gap_blocks_growth_but_cagr_uses_elapsed_years_and_returns_use_exact_dates(self):
        income = [june_income(2024, revenue=100, net_income=10), june_income(2026, revenue=121, net_income=12)]
        balances = [
            balance("2024-06-30", stockholders_equity=40, assets=80),
            balance("2025-06-30", assets=100),
            balance("2026-06-30", stockholders_equity=60, assets=140),
        ]
        report = calculate_financial_metrics(income, balances)
        row = report.annual[-1]
        self.assert_unavailable(row.revenue_growth, "missing_prior_year")
        self.assert_unavailable(row.roe, "missing_opening_balance")
        self.assertEqual(row.roa.value, Decimal("0.1"))
        self.assertEqual(report.revenue_cagr.years, 2)
        self.assertEqual(report.revenue_cagr.result.value, Decimal("0.1"))

    def test_cagr_endpoint_requirements(self):
        for first, last in ((-10, 10), (10, -10)):
            with self.subTest(first=first, last=last):
                report = calculate_financial_metrics([june_income(2024, revenue=first), june_income(2025, revenue=last)], [])
                self.assert_unavailable(report.revenue_cagr.result, "negative_revenue_endpoint")
        zero_end = calculate_financial_metrics([june_income(2024, revenue=100), june_income(2025, revenue=0)], [])
        self.assertEqual(zero_end.revenue_cagr.result.value, Decimal(-1))
        for income in ([], [june_income(2024, revenue=100)]):
            self.assert_unavailable(calculate_financial_metrics(income, []).revenue_cagr.result, "insufficient_years")
        changed_calendar = [june_income(2024, revenue=100), ("2025-01-01", "2025-12-31", {"revenue": 110}, "test-income")]
        self.assert_unavailable(calculate_financial_metrics(changed_calendar, []).revenue_cagr.result, "incomparable_periods")

    def test_invalid_periods_and_duplicate_dates_are_rejected(self):
        annual = june_income(2024)
        with self.assertRaisesRegex(ValueError, "full annual income period"):
            calculate_financial_metrics([("2024-01-01", "2024-06-30", {}, "test-income")], [])
        with self.assertRaisesRegex(ValueError, "Overlapping annual income period"):
            calculate_financial_metrics([annual, ("2024-01-01", "2024-12-31", {}, "test-income")], [])
        with self.assertRaisesRegex(ValueError, "Duplicate income statement date"):
            calculate_financial_metrics([annual, annual], [])
        with self.assertRaisesRegex(ValueError, "Duplicate balance sheet date"):
            calculate_financial_metrics([annual], [balance("2024-06-30")] * 2)

    def test_caller_decimal_context_does_not_change_results(self):
        income = [june_income(2024, revenue=3), june_income(2026, revenue=10, net_income=1)]
        cash_flow = [june_cash_flow(2024, operating_cash_flow=2, capital_expenditures=1)]
        expected = calculate_financial_metrics(income, [], cash_flow)
        with localcontext() as context:
            context.prec = 2
            context.rounding = ROUND_DOWN
            self.assertEqual(calculate_financial_metrics(income, [], cash_flow), expected)

    def test_microsoft_solvency_and_cash_flow_match_independent_10k_benchmarks(self):
        # Figures from FY2026 and FY2025 10-K Item 8, in millions of USD.
        million = 1_000_000
        income = [
            june_income(2026, revenue=331839 * million, net_income=133749 * million),
            june_income(2025, revenue=281724 * million, net_income=101832 * million),
            june_income(2024, revenue=245122 * million, net_income=88136 * million),
        ]
        balances = [
            balance(f"{year}-06-30", current_assets=ca * million, current_liabilities=cl * million,
                    liabilities=liabilities * million, assets=assets * million)
            for year, ca, cl, liabilities, assets in (
                (2024, 159734, 125286, 243686, 512163),
                (2025, 191131, 141218, 275524, 619003),
                (2026, 207710, 168825, 315989, 758376),
            )
        ]
        cash_flow = [
            june_cash_flow(2025, operating_cash_flow=136162 * million, capital_expenditures=64551 * million),
            june_cash_flow(2026, operating_cash_flow=182935 * million, capital_expenditures=115948 * million),
            june_cash_flow(2024, operating_cash_flow=118548 * million, capital_expenditures=44477 * million),
        ]
        report = calculate_financial_metrics(income, balances, cash_flow=iter(cash_flow))
        metrics = (
            "current_ratio", "debt_ratio", "asset_turnover", "free_cash_flow",
            "operating_cash_flow_to_net_income", "capex_intensity",
        )
        expected = {
            2024: ("1.27495490", "0.47579774", None, 74_071_000_000, "1.34505764", "0.18144842"),
            2025: ("1.35344644", "0.44510931", "0.49811257", 71_611_000_000, "1.33712389", "0.22912851"),
            2026: ("1.23032726", "0.41666535", "0.48184124", 66_987_000_000, "1.36774854", "0.34941041"),
        }
        self.assertEqual([row.period_end.year for row in report.annual], list(expected))
        for row in report.annual:
            for name, value in zip(metrics, expected[row.period_end.year], strict=True):
                with self.subTest(year=row.period_end.year, metric=name):
                    result = getattr(row, name)
                    if value is None:
                        self.assert_unavailable(result, "missing_opening_balance")
                    else:
                        self.assertIsNone(result.unavailable_reason)
                        self.assertIsInstance(result.value, Decimal)
                        actual = result.value
                        if name != "free_cash_flow":
                            actual = actual.quantize(Decimal("0.00000001"))
                        self.assertEqual(actual, Decimal(value))

    def test_optional_cash_flow_preserves_two_argument_calls_and_joins_by_period(self):
        income = [june_income(2025, revenue=100, net_income=10)]
        balances = [balance("2025-06-30", current_assets=80, current_liabilities=40)]
        previous_cash_flow = [june_cash_flow(2024, operating_cash_flow=30, capital_expenditures=5)]
        original = calculate_financial_metrics(income, balances)
        self.assertEqual(calculate_financial_metrics(income, balances, previous_cash_flow), original)
        row = original.annual[0]
        self.assertEqual(row.net_profit_margin.value, Decimal("0.1"))
        self.assertEqual(row.current_ratio.value, Decimal(2))
        self.assert_unavailable(row.free_cash_flow, "missing_input")
        self.assert_unavailable(row.capex_intensity, "missing_input")
        self.assert_unavailable(row.operating_cash_flow_to_net_income, "missing_input")

    def test_cash_flow_quality_requires_positive_net_income_and_keeps_cash_flow_sign(self):
        cash_flow = [june_cash_flow(2025, operating_cash_flow=-12, capital_expenditures=0)]
        for net_income, expected_reason in ((-10, "negative_net_income"), (0, "zero_denominator"), (None, "missing_input")):
            with self.subTest(net_income=net_income):
                row = calculate_financial_metrics([june_income(2025, net_income=net_income)], [], cash_flow).annual[0]
                self.assert_unavailable(row.operating_cash_flow_to_net_income, expected_reason)
                self.assertEqual(row.free_cash_flow.value, Decimal(-12))

        income = [june_income(2025, revenue=100, net_income=10)]
        row = calculate_financial_metrics(income, [], cash_flow).annual[0]
        self.assertEqual(row.operating_cash_flow_to_net_income.value, Decimal("-1.2"))
        self.assertEqual(row.capex_intensity.value, Decimal(0))

    def test_cash_capex_uses_payment_amount_and_excludes_noncash_lease_acquisitions(self):
        income = [june_income(2025, revenue=100, net_income=10)]
        extra_items = {"investing_cash_flow": -99, "noncash_lease_acquisitions": 500}
        cash_flow = [june_cash_flow(2025, operating_cash_flow=30, capital_expenditures=40, **extra_items)]
        row = calculate_financial_metrics(income, [], cash_flow).annual[0]
        self.assertEqual(row.free_cash_flow.value, Decimal(-10))
        self.assertEqual(row.capex_intensity.value, Decimal("0.4"))

        cash_flow = [june_cash_flow(2025, operating_cash_flow=30, capital_expenditures=-40)]
        row = calculate_financial_metrics(income, [], cash_flow).annual[0]
        self.assert_unavailable(row.free_cash_flow, "negative_capex")
        self.assert_unavailable(row.capex_intensity, "negative_capex")
        self.assertEqual(row.operating_cash_flow_to_net_income.value, Decimal(3))

    def test_missing_cash_amounts_only_affect_dependent_metrics(self):
        income = [june_income(2025, revenue=100, net_income=10)]
        cash_flow = [june_cash_flow(2025, capital_expenditures=40)]
        row = calculate_financial_metrics(income, [], cash_flow).annual[0]
        self.assert_unavailable(row.free_cash_flow, "missing_input")
        self.assert_unavailable(row.operating_cash_flow_to_net_income, "missing_input")
        self.assertEqual(row.capex_intensity.value, Decimal("0.4"))

        cash_flow = [june_cash_flow(2025, operating_cash_flow=30, capital_expenditures=None)]
        row = calculate_financial_metrics(income, [], cash_flow).annual[0]
        self.assert_unavailable(row.free_cash_flow, "missing_input")
        self.assert_unavailable(row.capex_intensity, "missing_input")
        self.assertEqual(row.operating_cash_flow_to_net_income.value, Decimal(3))

    def test_asset_turnover_requires_both_balances_and_a_nonzero_average(self):
        income = [june_income(2025, revenue=100)]
        opening = balance("2024-06-30", assets=0)
        closing = balance("2025-06-30", assets=0)
        wrong_date = balance("2024-05-31", assets=100)
        for balances, reason in (
            ([wrong_date, closing], "missing_opening_balance"),
            ([opening], "missing_closing_balance"),
            ([opening, closing], "zero_denominator"),
        ):
            with self.subTest(reason=reason):
                row = calculate_financial_metrics(income, balances).annual[0]
                self.assert_unavailable(row.asset_turnover, reason)

    def test_zero_denominators_in_solvency_and_capex_ratios_preserve_fcf(self):
        income = [june_income(2025, revenue=0)]
        balances = [balance("2025-06-30", current_assets=1, current_liabilities=0, liabilities=0, assets=0)]
        cash_flow = [june_cash_flow(2025, operating_cash_flow=30, capital_expenditures=30)]
        row = calculate_financial_metrics(income, balances, cash_flow).annual[0]
        self.assert_unavailable(row.current_ratio, "zero_denominator")
        self.assert_unavailable(row.debt_ratio, "zero_denominator")
        self.assert_unavailable(row.capex_intensity, "zero_denominator")
        self.assertEqual(row.free_cash_flow.value, Decimal(0))

    def test_cash_flow_rejects_missing_partial_duplicate_and_overlapping_periods(self):
        income = [june_income(2025, revenue=100, net_income=10)]
        annual = june_cash_flow(2025)
        for cash_flow, message in (
            ([(None, "2025-06-30", {}, "test")], "Missing start date for cash flow period"),
            ([("2025-01-01", "2025-06-30", {}, "test")], "Expected a full annual cash flow period"),
            ([annual, annual], "Duplicate cash flow statement date"),
            ([annual, ("2025-01-01", "2025-12-31", {}, "test")], "Overlapping annual cash flow period"),
        ):
            with self.subTest(message=message):
                with self.assertRaisesRegex(ValueError, message):
                    calculate_financial_metrics(income, [], cash_flow)

    def assert_unavailable(self, result, reason):
        self.assertIsNone(result.value)
        self.assertEqual(result.unavailable_reason, reason)
