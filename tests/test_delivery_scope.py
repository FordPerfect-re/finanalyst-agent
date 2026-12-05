import io
import json
import unittest
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError

from finanalyst_agent import edgar
from finanalyst_agent.issuers import MSFT, _DIRECTORY_URL, _cached_directory
from finanalyst_agent.research import run_research
from test_analysis import sec_fixtures
from test_dynamic_issuers import CONTACT, DIRECTORY, IssuerDirectory, _responses


class DeliveryScopeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        _cached_directory.cache_clear()
        self.addCleanup(_cached_directory.cache_clear)

    def archive(self, prompt):
        return run_research(prompt, archived=True, report_root=self.root, report_formats=("html", "excel"))

    def test_unresolved_subject_never_silently_returns_microsoft(self):
        for prompt in ("Fastenal FY2025 revenue.", "Compare MSFT and Fastenal FY2025 revenue.",
                       "MSFT FY2025 net income versus Fastenal.", "MSFT net income and Fastenal net income.",
                       "MSFT FY2025 net income compared with Fastenal.", "MSFT FY2025 net income, Fastenal too.",
                       "FY2025 revenue."):
            with self.subTest(prompt=prompt):
                result = self.archive(prompt)
                self.assertEqual((result.status, result.run.coverage.unmet), ("incomplete", ("issuer_scope",)))
                self.assertIsNone(result.bundle)
                self.assertEqual(result.run.executions, ())

    def test_unequal_financial_scopes_are_declined_before_tools(self):
        for prompt, reason in (
            ("微软 FY2025 Azure revenue.", "unsupported_statement_scope"),
            ("Microsoft FY2025 gaming revenue.", "unsupported_statement_scope"),
            ("What was Microsoft FY2025 revenue from cloud services?", "unsupported_statement_scope"),
            ("Microsoft FY2025 revenue in euros.", "unsupported_currency"),
            ("微软 FY2025 营收（加元）", "unsupported_currency"),
            ("微软 FY2025 净销售额", "unsupported_net_sales"),
            ("Microsoft FY2025 total revenues and other income.", "unsupported_statement_scope"),
            ("微软 FY2025 客户合同收入", "unsupported_statement_scope"),
        ):
            with self.subTest(prompt=prompt):
                result = self.archive(prompt)
                self.assertEqual((result.status, result.run.coverage.unmet), ("incomplete", (reason,)))
                self.assertEqual(result.run.executions, ())

    def test_known_cik_and_no_provider_can_deliver_without_directory(self):
        submissions, facts = sec_fixtures()
        with (patch.object(edgar, "_fetch_json", side_effect=[submissions, {"facts": {"us-gaap": facts}}]) as fetch,
              patch.dict("os.environ", {"LLM_PROVIDER": "", "DEEPSEEK_API_KEY": ""})):
            result = run_research("CIK 0000789019 FY2025 revenue.", sec_user_agent=CONTACT, report_root=self.root)
        self.assertEqual((result.status, result.run.model_request_count), ("completed", 0))
        self.assertEqual([item.args[0] for item in fetch.call_args_list], [MSFT.submissions_url, MSFT.company_facts_url])

    def test_confirmed_dynamic_issuers_share_plan_and_preserve_missing_values(self):
        directory = IssuerDirectory(DIRECTORY)
        responses = _responses(directory)
        first, second = (directory.resolve(ticker) for ticker in ("RRTL", "NRTH"))
        facts = responses[first.company_facts_url]["facts"]["us-gaap"]
        for tag in ("Revenues", edgar.REVENUE_TAG):
            values = facts[tag]["units"]["USD"]
            facts[tag]["units"]["USD"] = [value for value in values if value["end"] != "2026-02-01"]
        with patch.object(edgar, "_fetch_json", side_effect=lambda url, _: responses[url]) as fetch:
            result = run_research(
                "Compare $RRTL $NRTH FY2024–FY2025 operating cash flow.",
                companies=(first, second), sec_user_agent=CONTACT, report_root=self.root, report_formats=("html", "excel"),
            )
            peer = run_research(
                "Compare $RRTL and $NRTH FY2025 operating cash flow.",
                companies=(first, second), sec_user_agent=CONTACT, report_root=self.root, report_formats=("html", "excel"),
            )
        self.assertEqual((result.status, result.run.model_request_count), ("completed", 0))
        self.assertEqual((peer.status, peer.run.model_request_count), ("completed", 0))
        self.assertNotIn(_DIRECTORY_URL, [item.args[0] for item in fetch.call_args_list])
        self.assertEqual([artifact.format for artifact in result.bundle.artifacts], ["html", "excel", "json"])
        report = json.loads(result.bundle.artifacts[-1].path.read_text(encoding="utf-8"))
        latest = report["companies"][0]["periods"][-1]["metrics"]
        self.assertEqual(latest["operating_cash_flow"]["value"], 40)
        self.assertEqual(latest["revenue"], {"accessions": [report["companies"][0]["filings"][-1]["accession"]],
                                            "missing_reason": "missing_reported_fact", "value": None})
        self.assertFalse(any(row.get("ticker") == "RRTL" and row["kind"] == "trend" for row in report["observations"]))

    def test_conflicting_values_for_the_same_total_tag_do_not_return_an_amount(self):
        directory = IssuerDirectory(DIRECTORY)
        issuer = directory.resolve("RRTL")
        responses = _responses(directory)
        observations = responses[issuer.company_facts_url]["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
        observations.append(dict(observations[0], val=999))
        with patch.object(edgar, "_fetch_json", side_effect=lambda url, _: responses[url]):
            result = run_research("$RRTL FY2025 revenue.", companies=(issuer,), sec_user_agent=CONTACT,
                                  report_root=self.root, report_formats=("html", "excel"))
        self.assertEqual((result.status, result.run.error), ("incomplete", "revenue_tag_conflict"))
        self.assertFalse(result.bundle.artifacts)

    def test_consolidated_total_and_sales_components_use_separate_bases(self):
        directory = IssuerDirectory(DIRECTORY)
        issuer = directory.resolve("RRTL")
        responses = _responses(directory)
        facts = responses[issuer.company_facts_url]["facts"]["us-gaap"]
        for point in facts["Revenues"]["units"]["USD"]:
            if point["fy"] == 2024:
                point["val"] = 110
        for point in facts[edgar.REVENUE_TAG]["units"]["USD"]:
            if point["val"] == 120:
                point["val"] = 100
        current = facts[edgar.REVENUE_TAG]["units"]["USD"][0]
        facts["SalesRevenueNet"] = {"units": {"USD": [current.copy()]}}
        facts["OtherIncome"] = {"units": {"USD": [dict(current, val=20)]}}
        facts["GrossProfit"] = {"units": {"USD": [dict(current, val=20)]}}
        totals = facts["Revenues"]["units"]["USD"]
        totals.extend([dict(totals[0], accn="0000000100-27-000001", val=3),
                       dict(totals[0], start="2025-11-03", val=2)])
        prompt = "$RRTL FY2025 total revenues, revenue growth and operating margin."
        with patch.object(edgar, "_fetch_json", side_effect=lambda url, _: responses[url]):
            result = run_research(prompt, companies=(issuer,), sec_user_agent=CONTACT,
                                  report_root=self.root, report_formats=("html", "excel"))
            facts["Revenues"]["units"]["USD"] = [point for point in totals if point["fy"] != 2024]
            mixed = run_research(prompt, companies=(issuer,), sec_user_agent=CONTACT,
                                 report_root=self.root, report_formats=("html", "excel"))
            del facts["Revenues"]
            component_only = edgar.fetch_annual_statements(issuer, CONTACT)
        self.assertEqual(result.status, "completed")
        self.assertEqual(mixed.status, "partial_success")
        report = json.loads(result.bundle.artifacts[-1].path.read_bytes())
        company = report["companies"][0]
        metrics = company["periods"][0]["metrics"]
        self.assertEqual(metrics["revenue"]["value"], 120)
        self.assertEqual(Decimal(metrics["revenue_growth"]["value"]), Decimal(10) / 110)
        self.assertEqual(Decimal(metrics["operating_margin"]["value"]), Decimal(30) / 120)
        self.assertIsNone(metrics["gross_profit_margin"]["value"])
        self.assertEqual({fact["xbrl_tag"] for fact in company["facts"] if fact["metric"] == "revenue"},
                         {"us-gaap:Revenues"})
        mixed_report = json.loads(mixed.bundle.artifacts[-1].path.read_bytes())
        self.assertIsNone(mixed_report["companies"][0]["periods"][0]["metrics"]["revenue_growth"]["value"])
        self.assertNotIn("revenue", component_only.income_statement[0][2])


class SECTransportTests(unittest.TestCase):
    def setUp(self):
        for attr in ("_next_request", "_retry_until"):
            self.enterContext(patch.object(edgar, attr, 0.0))
        self.enterContext(patch.object(edgar, "_retry_code", "sec_rate_limited"))
        self.sleep = self.enterContext(patch.object(edgar, "sleep"))

    @staticmethod
    def error(code, headers=None):
        return HTTPError(MSFT.submissions_url, code, "fixture", headers or {}, io.BytesIO())

    @staticmethod
    def response(raw):
        response = io.BytesIO(raw)
        response.headers = {}
        return response

    def test_transport_classifies_configuration_forbidden_service_and_invalid_json(self):
        for contact, effects, expected, calls in (
            ("missing email", [], "sec_configuration", 0),
            (CONTACT, [self.error(403)], "sec_forbidden", 1),
            (CONTACT, [self.error(503), self.error(503)], "sec_service_error", 2),
            (CONTACT, [TimeoutError(), TimeoutError()], "sec_timeout", 2),
            (CONTACT, [self.response(b"not JSON")], "sec_response", 1),
        ):
            with self.subTest(expected=expected), patch.object(edgar, "urlopen", side_effect=effects) as fetch:
                with self.assertRaises(edgar.SECRequestError) as raised:
                    edgar._fetch_json(MSFT.submissions_url, contact)
                self.assertEqual((raised.exception.code, fetch.call_count), (expected, calls))

    def test_retry_after_is_honored_with_bounded_retry(self):
        with patch.object(edgar, "urlopen", side_effect=[
            self.error(429, {"Retry-After": "2"}), self.response(b"{}"),
        ]) as fetch:
            self.assertEqual(edgar._fetch_json(MSFT.submissions_url, CONTACT), {})
        self.assertEqual(fetch.call_count, 2)
        self.assertTrue(any(item.args[0] > 1 for item in self.sleep.call_args_list))
        with patch.object(edgar, "urlopen", side_effect=self.error(429, {"Retry-After": "120"})) as fetch:
            with self.assertRaises(edgar.SECRequestError) as raised:
                edgar._fetch_json(MSFT.submissions_url, CONTACT)
            with self.assertRaises(edgar.SECRequestError):
                edgar._fetch_json(MSFT.submissions_url, CONTACT)
        self.assertEqual((raised.exception.code, fetch.call_count), ("sec_rate_limited", 1))
