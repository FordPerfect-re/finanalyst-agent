import gzip
import io
import json
import unittest
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
from unittest.mock import patch

from finanalyst_agent import edgar
from finanalyst_agent.__main__ import main
from finanalyst_agent.analysis import analyze_msft, analyze_msft_statements
from test_balance_sheet import ACCESSIONS, AMOUNTS as BALANCE_AMOUNTS, TAGS as BALANCE_TAGS
from test_cash_flow import AMOUNTS as CASH_AMOUNTS, TAGS as CASH_TAGS
from test_edgar import OFFICIAL_AMOUNTS, OFFICIAL_TAGS


STATEMENTS = {
    "income_statement": (OFFICIAL_TAGS, {f"{year}-06-30": amounts for year, amounts in OFFICIAL_AMOUNTS.items()}),
    "balance_sheet": (BALANCE_TAGS, BALANCE_AMOUNTS),
    "cash_flow": (CASH_TAGS, CASH_AMOUNTS),
}
ANNUAL_METRICS = (
    "revenue_growth", "net_income_growth", "gross_profit_margin", "operating_margin",
    "net_profit_margin", "roe", "roa", "current_ratio", "debt_ratio", "asset_turnover",
    "free_cash_flow", "operating_cash_flow_to_net_income", "capex_intensity",
)
# Independent 10-K benchmarks from P1-F001 and P1-F002, rounded to 8 ratio places.
EXPECTED = {
    2024: (
        None, None, "0.69764444", "0.44644300", "0.35955973", None, None,
        "1.27495490", "0.47579774", None, 74_071_000_000, "1.34505764", "0.18144842",
    ),
    2025: (
        "0.14932156", "0.15539621", "0.68823742", "0.45621956", "0.36146015",
        "0.33280824", "0.18004784", "1.35344644", "0.44510931", "0.49811257",
        71_611_000_000, "1.33712389", "0.22912851",
    ),
    2026: (
        "0.17788687", "0.31342800", "0.67944093", "0.46780818", "0.40305389",
        "0.34038627", "0.19420798", "1.23032726", "0.41666535", "0.48184124",
        66_987_000_000, "1.36774854", "0.34941041",
    ),
}
MISSING_REASONS = {
    "revenue_growth": "missing_prior_year",
    "net_income_growth": "missing_prior_year",
    "roe": "missing_opening_balance",
    "roa": "missing_opening_balance",
    "asset_turnover": "missing_opening_balance",
}


def sec_fixtures():
    ends = list(reversed(ACCESSIONS))
    submissions = {"filings": {"recent": {
        "form": ["10-K"] * len(ends),
        "reportDate": ends,
        "accessionNumber": [ACCESSIONS[end] for end in ends],
    }}}
    us_gaap = {}
    for statement, (tags, annual) in STATEMENTS.items():
        for index, tag in enumerate(tags.values()):
            observations = []
            for end, amounts in annual.items():
                fact = dict(end=end, accn=ACCESSIONS[end], form="10-K", val=amounts[index] * 1_000_000)
                if statement != "balance_sheet":
                    fact["start"] = f"{int(end[:4]) - 1}-07-01"
                observations.append(fact)
            us_gaap[tag] = {"units": {"USD": observations}}
    return submissions, us_gaap


class AnalysisTests(unittest.TestCase):
    def setUp(self):
        self.submissions, self.us_gaap = sec_fixtures()
        self.urlopen = self.enterContext(patch.object(edgar, "urlopen", side_effect=self._response))

    def _response(self, request, *, timeout):
        self.assertEqual(request.get_header("User-agent"), "Test contact test@example.test")
        self.assertEqual(request.get_header("Accept-encoding"), "gzip")
        self.assertEqual(timeout, 30)
        if request.full_url == edgar.SUBMISSIONS_URL:
            response = io.BytesIO(json.dumps(self.submissions).encode())
            response.headers = {}
            return response
        self.assertEqual(request.full_url, edgar.COMPANY_FACTS_URL)
        body = json.dumps({"facts": {"us-gaap": self.us_gaap}}).encode()
        response = io.BytesIO(gzip.compress(body))
        response.headers = {"Content-Encoding": "gzip"}
        return response

    def _run_cli(self, *options):
        output, errors = io.StringIO(), io.StringIO()
        args = ["finanalyst-agent", "--analyze", *options]
        status = 0
        with patch("sys.argv", args), redirect_stdout(output), redirect_stderr(errors):
            try:
                main()
            except SystemExit as error:
                status = error.code
        return status, output.getvalue(), errors.getvalue()

    def test_cli_serializes_three_statements_and_all_metrics_in_two_requests(self):
        status, output, errors = self._run_cli("--sec-user-agent", "Test contact test@example.test")
        self.assertEqual((status, errors), (0, ""))
        self.assertEqual([call.args[0].full_url for call in self.urlopen.call_args_list], [
            edgar.SUBMISSIONS_URL, edgar.COMPANY_FACTS_URL,
        ])
        self.assert_msft_payload(json.loads(output))

    def test_service_replays_structured_rows_without_network_and_preserves_precision(self):
        report = analyze_msft("Test contact test@example.test")
        self.urlopen.reset_mock()
        replay = analyze_msft_statements(report.statements)
        self.urlopen.assert_not_called()
        self.assertIs(replay.statements, report.statements)
        self.assertEqual(replay, report)
        payload = replay.to_dict()
        for native, exported in zip(report.metrics.annual, payload["annual_metrics"], strict=True):
            for name, metric in exported["metrics"].items():
                with self.subTest(year=native.period_end.year, metric=name):
                    expected = getattr(native, name).value
                    self.assertEqual(None if metric["value"] is None else Decimal(metric["value"]), expected)
        self.assertEqual(Decimal(payload["revenue_cagr"]["value"]), report.metrics.revenue_cagr.result.value)

    def test_cli_rejects_wrong_accounting_totals_without_partial_json(self):
        for tag, message in (("GrossProfit", "Gross profit mismatch"), ("Assets", "Balance sheet mismatch")):
            with self.subTest(tag=tag):
                fact = self.us_gaap[tag]["units"]["USD"][0]
                fact["val"] += 1
                try:
                    status, output, errors = self._run_cli("--sec-user-agent", "Test contact test@example.test")
                finally:
                    fact["val"] -= 1
                self.assertEqual((status, output), (1, ""))
                self.assertIn(message, errors)

    def test_cli_fails_for_missing_cash_flow_fact_without_partial_json(self):
        self.us_gaap[CASH_TAGS["capital_expenditures"]]["units"]["USD"].pop(0)
        status, output, errors = self._run_cli("--sec-user-agent", "Test contact test@example.test")
        self.assertEqual((status, output), (1, ""))
        self.assertIn("Expected one distinct capital_expenditures value", errors)

    def test_cli_reports_network_failure_on_stderr_without_partial_json(self):
        self.urlopen.side_effect = TimeoutError("SEC timed out")
        status, output, errors = self._run_cli("--sec-user-agent", "Test contact test@example.test")
        self.assertEqual((status, output), (1, ""))
        self.assertIn("Could not analyze MSFT annual financials: SEC 取数超时", errors)

    def test_cli_requires_contact_and_keeps_statement_modes_mutually_exclusive(self):
        for options, message in (
            ((), "--analyze requires --sec-user-agent"),
            (("--cash-flow", "--sec-user-agent", "Test contact test@example.test"), "not allowed with argument"),
        ):
            with self.subTest(options=options):
                status, output, errors = self._run_cli(*options)
                self.assertEqual((status, output), (2, ""))
                self.assertIn(message, errors)
        self.urlopen.assert_not_called()

    def assert_msft_payload(self, payload):
        self.assertEqual(payload["schema_version"], 1)
        self.assertEqual(payload["company"], {"ticker": "MSFT", "cik": "0000789019"})
        self.assertEqual(payload["sources"], {
            "submissions_url": edgar.SUBMISSIONS_URL,
            "company_facts_url": edgar.COMPANY_FACTS_URL,
        })
        facts = payload["facts"]
        self.assertEqual(Counter(fact["statement"] for fact in facts), {
            "income_statement": 15, "balance_sheet": 18, "cash_flow": 12,
        })
        fact_keys = {(f["statement"], f["fiscal_year"], f["metric"]): f for f in facts}
        self.assertEqual(len(fact_keys), 45)
        for statement, (tags, annual) in STATEMENTS.items():
            for end, amounts in annual.items():
                year = int(end[:4])
                period = {"as_of_date": end} if statement == "balance_sheet" else {
                    "period_start": f"{year - 1}-07-01", "period_end": end,
                }
                for (name, tag), amount in zip(tags.items(), amounts, strict=True):
                    with self.subTest(statement=statement, year=year, fact=name):
                        fact = fact_keys[statement, year, name]
                        self.assertIs(type(fact["value"]), int)
                        self.assertEqual(fact, {
                            "statement": statement, "fiscal_year": year, **period, "metric": name,
                            "value": amount * 1_000_000, "unit": "USD", "xbrl_tag": f"us-gaap:{tag}",
                            "accession": ACCESSIONS[end], "filing_index_url": edgar.filing_index_url(ACCESSIONS[end]),
                        })

        definitions = payload["metric_definitions"]
        self.assertEqual(set(definitions), {*ANNUAL_METRICS, "revenue_cagr"})
        multiples = {"current_ratio", "asset_turnover", "operating_cash_flow_to_net_income"}
        for name, definition in definitions.items():
            expected_unit = "multiple" if name in multiples else "fraction"
            if name == "free_cash_flow":
                expected_unit = "USD"
            self.assertEqual(definition["unit"], expected_unit)
            self.assertTrue(definition["formula"])

        annual = payload["annual_metrics"]
        self.assertEqual([row["fiscal_year"] for row in annual], list(EXPECTED))
        calculated, unavailable = 0, 0
        for row in annual:
            year = row["fiscal_year"]
            self.assertEqual(row["period_start"], f"{year - 1}-07-01")
            self.assertEqual(row["period_end"], f"{year}-06-30")
            self.assertEqual(set(row["metrics"]), set(ANNUAL_METRICS))
            for name, value in zip(ANNUAL_METRICS, EXPECTED[year], strict=True):
                with self.subTest(year=year, metric=name):
                    metric = row["metrics"][name]
                    if value is None:
                        unavailable += 1
                        self.assertEqual(metric, {"value": None, "unavailable_reason": MISSING_REASONS[name]})
                    else:
                        calculated += 1
                        self.assertIsNone(metric["unavailable_reason"])
                        self.assertIs(type(metric["value"]), type(value))
                        if isinstance(value, int):
                            self.assertEqual(metric["value"], value)
                        else:
                            self.assertEqual(Decimal(metric["value"]).quantize(Decimal("0.00000001")), Decimal(value))

        cagr = payload["revenue_cagr"]
        self.assertEqual((cagr["first_period_end"], cagr["last_period_end"], cagr["years"]), ("2024-06-30", "2026-06-30", 2))
        self.assertIsNone(cagr["unavailable_reason"])
        self.assertIs(type(cagr["value"]), str)
        self.assertEqual(Decimal(cagr["value"]).quantize(Decimal("0.00000001")), Decimal("0.16351656"))
        self.assertEqual((calculated + 1, unavailable), (35, 5))
