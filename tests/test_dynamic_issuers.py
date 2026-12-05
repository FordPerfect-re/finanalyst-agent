"""Exercise issuer discovery, annual evidence and reporting outside the legacy issuer set."""

import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import URLError

from streamlit.testing.v1 import AppTest

from finanalyst_agent import edgar, research_terminal
from finanalyst_agent.analysis import analyze_issuer
from finanalyst_agent.finance_verification import read_evidence
from finanalyst_agent.issuers import IssuerDirectory, _DIRECTORY_URL, _cached_directory
from finanalyst_agent.research import _UnconfiguredReportPlanner, run_research

CONTACT = "Research Team research@example.test"
DIRECTORY = {
    str(index): {"cik_str": index + 100, "ticker": ticker, "title": company}
    for index, (ticker, company) in enumerate((
        ("RRTL", "River Retail Inc"), ("NRTH", "North Supply Co"), ("SLFD", "South Field Ltd"),
        ("ESPR", "East Produce Corp"), ("BKNK", "Brook National Bank"), ("BRK-A", "Brook National Bank"),
    ))
}
# Filing FY labels are the prior calendar year; actual year-ends use a 52/53-week calendar.
PERIODS = (
    (2025, "2025-02-03", "2026-02-01", "0000000100-26-000001"),
    (2024, "2024-01-29", "2025-02-02", "0000000100-25-000001"),
    (2023, "2023-01-30", "2024-01-28", "0000000100-24-000001"),
)


def _recent(periods):
    return {"form": ["10-K"] * len(periods), "reportDate": [item[2] for item in periods],
            "accessionNumber": [item[3] for item in periods]}


def _responses(directory):
    responses = {_DIRECTORY_URL: DIRECTORY}
    for ticker in ("RRTL", "NRTH", "SLFD", "ESPR", "BKNK"):
        issuer = directory.resolve(ticker)
        submissions = {"cik": issuer.cik, "sic": "6021" if ticker == "BKNK" else "5200",
                       "filings": {"recent": _recent(PERIODS[:2]), "files": [
                           {"name": f"CIK{issuer.cik}-submissions-001.json", "filingTo": "2024-10-01"},
                       ]}}
        responses[issuer.submissions_url] = submissions
        responses[f"https://data.sec.gov/submissions/CIK{issuer.cik}-submissions-001.json"] = _recent(PERIODS[2:])
        concepts = {}
        for tag, value in (("Revenues", 120), (edgar.REVENUE_TAG, 120), ("CostOfRevenue", 80),
                           ("OperatingIncomeLoss", 30), ("NetIncomeLoss", 24),
                           ("NetCashProvidedByUsedInOperatingActivities", 40),
                           ("PaymentsToAcquireProductiveAssets", 11)):
            units = [
                dict(start=start, end=end, accn=accession, form="10-K", fy=year, fp="FY", val=value)
                for year, start, end, accession in PERIODS
            ]
            units.extend((units[0].copy(), dict(units[0], start="2025-11-03", val=1)))
            concepts[tag] = {"units": {"USD": units, "EUR": [dict(units[0], val=2)]}}
        concepts["Assets"] = {"units": {"USD": [
            dict(end=end, accn=accession, form="10-K", val=200) for _, _, end, accession in PERIODS
        ]}}
        responses[issuer.company_facts_url] = {"cik": issuer.cik, "facts": {"us-gaap": concepts}}
    return responses


class DynamicIssuerTests(unittest.TestCase):
    def setUp(self):
        self.directory = IssuerDirectory(DIRECTORY)
        self.responses = _responses(self.directory)
        _cached_directory.cache_clear()
        self.addCleanup(_cached_directory.cache_clear)
        self.fetch = self.enterContext(patch.object(edgar, "_fetch_json",
                                                   side_effect=lambda url, _: self.responses[url]))
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def _run(self, prompt, **kwargs):
        return run_research(prompt, sec_user_agent=CONTACT, model=_UnconfiguredReportPlanner(),
                            report_root=self.root, report_formats=("html", "excel"), **kwargs)

    def test_resolves_names_tickers_ciks_and_reuses_directory(self):
        from finanalyst_agent.issuers import load_directory

        directory = load_directory(CONTACT)
        self.assertIs(directory, load_directory(CONTACT))
        self.assertEqual(self.fetch.call_count, 1)
        self.assertEqual({directory.resolve(query).ticker for query in ("rrtl", "River Retail", "0000000100")},
                         {"RRTL"})
        self.assertEqual(directory.resolve("BRK.A").ticker, "BRK-A")
        self.assertEqual([i.ticker for i in directory.mentioned("CIK 0000000100 and $NRTH")],
                         ["RRTL", "NRTH"])
        self.assertEqual(directory.search("south")[0].ticker, "SLFD")

    def test_lowercase_ticker_in_chinese_generates_a_three_year_report(self):
        result = self._run("rrtl近三年的数据")
        self.assertIn(result.status, ("completed", "partial_success"))
        self.assertEqual(tuple(company.ticker for company in result.run.coverage.companies), ("RRTL",))
        self.assertEqual(result.run.coverage.delivered_years, (2023, 2024, 2025))
        self.assertEqual({artifact.format for artifact in result.bundle.artifacts}, {"html", "excel", "json"})
        self.assertEqual(self.directory.mentioned("Please show rrtl revenue."), (self.directory.resolve("RRTL"),))
        self.assertEqual(self.directory.mentioned("$rrtl近三年"), (self.directory.resolve("RRTL"),))

    def test_walmart_alias_resolves_against_the_sec_directory(self):
        directory = IssuerDirectory({**DIRECTORY, "wmt": {"cik_str": 104169, "ticker": "WMT", "title": "Walmart Inc."}})
        walmart = directory.resolve("WMT")
        self.assertIsNotNone(walmart)
        for alias in ("沃尔玛", "沃爾瑪"):
            with self.subTest(alias=alias):
                self.assertEqual(directory.search(alias), (walmart,))
                self.assertEqual(directory.mentioned(f"{alias}（WMT）近三年的营收"), (walmart,))
                self.assertEqual(directory.mentioned(f"{alias}近三年的营收"), (walmart,))
                self.assertEqual(self.directory.mentioned(alias), ())
        result = run_research("沃尔玛", archived=True, report_root=self.root, report_formats=("html", "excel"))
        self.assertIn("请切换到实时 SEC 研究", result.run.error)
        self.assertIsNone(result.bundle)
        self.fetch.assert_not_called()

    def test_live_form_retries_failures_and_accepts_multiple_questions(self):
        path = Path(__file__).resolve().parents[1] / "streamlit_app.py"
        with (patch.dict(os.environ, {"SEC_USER_AGENT": CONTACT, "DEEPSEEK_API_KEY": ""}),
              patch.object(research_terminal, "execute_request", wraps=research_terminal.execute_request) as execute):
            app = AppTest.from_file(str(path), default_timeout=25).run()
            app.radio(key="mode").set_value("实时 SEC 研究").run()
            run_ids = []
            for question in ("rrtll数据", "rrtll数据", "rrtl data", "rrtl数据"):
                app.text_area(key="question").input(question)
                next(button for button in app.button if button.label == "执行研究").click().run()
                self.assertFalse(app.exception)
                view = app.session_state["terminal_session"]["run"]
                self.assertEqual(view.request.prompt, question)
                run_ids.append(view.result.run.run_id)
                if question == "rrtll数据":
                    self.assertTrue(any("未识别到 SEC 公司" in item.value for item in app.text))
                else:
                    self.assertEqual([company["ticker"] for company in view.data["companies"]], ["RRTL"])
                    self.assertEqual({item.format for item in view.downloads}, {"html", "excel", "json", "trace"})
            self.assertEqual(len(set(run_ids)), 4)
            self.assertEqual(execute.call_count, 4)

    def test_issuer_uses_filing_labels_and_preserves_missing_inputs(self):
        issuer = self.directory.resolve("RRTL")
        analysis = analyze_issuer(issuer, CONTACT)
        payload = analysis.to_dict()
        evidence = read_evidence(payload, issuer)
        self.assertEqual(evidence.periods[2025], ("2025-02-03", "2026-02-01"))
        self.assertEqual(evidence.values[2025, "revenue"][0], 120)
        self.assertEqual(evidence.values[2025, "capital_expenditures"][2], "missing_reported_fact")
        self.assertEqual(evidence.values[2025, "free_cash_flow"][2], "missing_input")
        self.assertEqual(evidence.values[2025, "operating_margin"][0], analysis.metrics.annual[-1].operating_margin.value)
        source = next(f for f in payload["facts"] if f["metric"] == "revenue")
        self.assertEqual(source["xbrl_tag"], "us-gaap:Revenues")
        source["accession"] = "0000000100-26-111111"
        with self.assertRaisesRegex(ValueError, "provenance"):
            read_evidence(payload, issuer)

    def test_peer_reports_deliver_four_issuers_and_expose_bank_boundary(self):
        result = self._run("Compare $RRTL $NRTH $SLFD $ESPR $BKNK FY2025 revenue, operating margin and free cash flow.")
        self.assertEqual(result.status, "partial_success")
        self.assertEqual({artifact.format for artifact in result.bundle.artifacts}, {"html", "excel", "json"})
        report = next(artifact.path for artifact in result.bundle.artifacts if artifact.format == "json")
        companies = {company["ticker"]: company for company in json.loads(report.read_bytes())["companies"]}
        self.assertEqual(companies["BKNK"]["coverage"]["unmet"], ["industry_not_supported"])
        self.assertEqual(companies["ESPR"]["periods"][0]["metrics"]["revenue"]["value"], 120)
        self.assertFalse(any(call.args[0] == self.directory.resolve("BKNK").company_facts_url
                             for call in self.fetch.call_args_list))
        self.assertEqual(len(result.run.executions), 5)
        self.assertTrue(result.run.verification.checks)

    def test_explicit_tool_budget_and_network_failure_keep_available_peer(self):
        broken = self.directory.resolve("NRTH").company_facts_url

        def fetch(url, _):
            if url == broken:
                raise URLError("fixture connection failure")
            return self.responses[url]

        self.fetch.side_effect = fetch
        result = self._run("Compare $NRTH $RRTL $SLFD FY2025 revenue.", max_tool_calls=2)
        self.assertEqual(result.status, "partial_success")
        self.assertEqual(len(result.run.executions), 2)
        coverage = {item.ticker: item for item in result.run.coverage.companies}
        self.assertIn("sec_network", coverage["NRTH"].unmet)
        self.assertEqual(coverage["RRTL"].status, "complete")
        self.assertIn("tool_limit", coverage["SLFD"].unmet)

    def test_unknown_cik_is_reported_without_loading_any_filings(self):
        url = "https://data.sec.gov/submissions/CIK9999999999.json"
        self.fetch.side_effect = edgar.SECRequestError("sec_not_found")
        result = self._run("CIK 9999999999 FY2025 revenue.")
        self.assertIn("Unknown SEC company identifier", result.run.error)
        self.assertEqual([call.args[0] for call in self.fetch.call_args_list], [url])

    def test_streamlit_can_search_add_and_deliver_dynamic_company(self):
        with patch.dict(os.environ, {"SEC_USER_AGENT": CONTACT}):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "streamlit_app.py"), default_timeout=25).run()
            app.radio(key="mode").set_value("实时 SEC 研究").run()
            app.text_input(key="company_search").set_value("0000000100")
            next(button for button in app.button if button.label == "搜索公司").click().run()
            app.button(key="add_RRTL").click().run()
            self.assertEqual(app.multiselect(key="companies").value, ["RRTL"])
            app.text_area(key="question").set_value("FY2025 营收、营业利润率。")
            next(button for button in app.button if button.label == "执行研究").click().run()
            self.assertFalse(app.exception)
            self.assertIn("RRTL", app.session_state["terminal_session"]["run"].data["companies"][0]["ticker"])
            self.assertEqual({download.format for download in app.session_state["terminal_session"]["run"].downloads},
                             {"html", "excel", "json", "trace"})
