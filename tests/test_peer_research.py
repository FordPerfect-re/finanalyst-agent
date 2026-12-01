"""Regression coverage for issuer calendars, provenance, and comparison delivery."""

import json
import unittest
from copy import deepcopy
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from openpyxl import load_workbook

from finanalyst_agent import edgar
from finanalyst_agent.analysis import analyze_company
from finanalyst_agent.finance_verification import read_evidence
from finanalyst_agent.issuers import ALPHABET, APPLE, MSFT
from finanalyst_agent.llm import AssistantTurn
from finanalyst_agent.research import run_research
from finanalyst_agent.run_trace import persist_run
from test_analysis import sec_fixtures


FIXTURE = Path(__file__).resolve().parents[1] / "outputs" / "p4-e002" / "peer-sec-fixture.json"
PROMPT = "比较微软与 Alphabet FY2025 的营收、毛利率与自由现金流，单位百万美元。"
CORE_FIELDS = ("revenue", "cost_of_revenue", "operating_income", "net_income", "assets",
               "operating_cash_flow", "capital_expenditures")
# Form 10-K consolidated statements, independently transcribed in millions of USD.
CORE_10K = {
    "GOOGL": {
        2023: (307394, 133332, 84293, 73795, 402392, 101746, 32251),
        2024: (350018, 146306, 112390, 100118, 450256, 125299, 52535),
        2025: (402836, 162535, 129039, 132170, 595281, 164713, 91447),
    },
    "AAPL": {
        2024: (391035, 210352, 123216, 93736, 364980, 118254, 9447),
        2025: (416161, 220960, 133050, 112010, 359241, 111482, 12715),
        2026: (478834, 245232, 158063, 132175, 404548, 145097, 9041),
    },
}


class PeerResearchTests(unittest.TestCase):
    def setUp(self):
        submissions, facts = sec_fixtures()
        peers = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.payloads = {MSFT.submissions_url: submissions, MSFT.company_facts_url: {"facts": {"us-gaap": facts}}}
        for issuer in (ALPHABET, APPLE):
            self.payloads[issuer.submissions_url] = peers[issuer.ticker]["submissions"]
            self.payloads[issuer.company_facts_url] = peers[issuer.ticker]["company_facts"]
        self.sec = self.enterContext(patch.object(edgar, "_fetch_json", side_effect=lambda url, _: self.payloads[url]))
        self.model = Mock(model="offline-finance")

    def research(self, prompt, **kwargs):
        return run_research(prompt, sec_user_agent="fixture", model=self.model, **kwargs)

    def test_new_issuer_facts_match_42_independently_transcribed_10k_facts(self):
        for issuer in (ALPHABET, APPLE):
            payload = analyze_company(issuer.ticker, "fixture").to_dict()
            evidence = read_evidence(payload, issuer)
            for year, values in CORE_10K[issuer.ticker].items():
                with self.subTest(issuer=issuer.ticker, year=year):
                    self.assertEqual(tuple(evidence.values[year, metric][0] for metric in CORE_FIELDS),
                                     tuple(value * 1_000_000 for value in values))
                    self.assertTrue(all(f"/{int(issuer.cik)}/" in fact["filing_index_url"]
                                        for fact in payload["facts"] if fact["fiscal_year"] == year))

    def test_alphabet_revenue_tags_are_original_and_gross_profit_is_derived(self):
        payload = analyze_company("GOOG", "fixture").to_dict()
        tags = {fact["fiscal_year"]: fact["xbrl_tag"] for fact in payload["facts"] if fact["metric"] == "revenue"}
        self.assertEqual(tags, {
            2023: f"us-gaap:{edgar.REVENUE_TAG}", 2024: f"us-gaap:{edgar.REVENUE_TAG}", 2025: "us-gaap:Revenues",
        })
        self.assertFalse(any(fact["metric"] == "gross_profit" for fact in payload["facts"]))
        self.assertEqual(read_evidence(payload, ALPHABET).values[2025, "gross_profit"][0], 240_301_000_000)

    def test_apple_53_week_original_context_and_exact_prior_balance(self):
        recent = self.payloads[APPLE.submissions_url]["filings"]["recent"]
        for values in recent.values():
            values.pop(0)  # Replay the period when the FY2025 10-K was the most recent filing.
        analysis = analyze_company("AAPL", "fixture")
        payload = analysis.to_dict()
        evidence = read_evidence(payload, APPLE)
        start, end = map(date.fromisoformat, evidence.periods[2023])
        self.assertEqual((start.isoformat(), end.isoformat(), (end - start).days + 1),
                         ("2022-09-25", "2023-09-30", 371))
        self.assertEqual(analysis.metrics.annual[1].period_start.isoformat(), "2023-10-01")
        self.assertIsNotNone(analysis.metrics.annual[1].roe.value)
        self.assertEqual(analysis.metrics.revenue_cagr.years, 2)

    def test_company_isolation_rejects_foreign_transport_and_cross_issuer_payload(self):
        valid = analyze_company("GOOGL", "fixture").to_dict()
        with self.assertRaisesRegex(ValueError, "identity"):
            read_evidence(valid, APPLE)
        false_provenance = deepcopy(valid)
        false_provenance["facts"][0]["filing_index_url"] = edgar.filing_index_url("0001652044-26-000018")
        with self.assertRaisesRegex(ValueError, "provenance"):
            read_evidence(false_provenance, ALPHABET)
        self.payloads[ALPHABET.company_facts_url] = self.payloads[APPLE.company_facts_url]
        with self.assertRaisesRegex(ValueError, "does not match"):
            analyze_company("GOOG", "fixture")

    def test_ignores_other_contexts_and_rejects_conflicting_original_fact(self):
        observations = self.payloads[ALPHABET.company_facts_url]["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
        annual = observations[0]
        observations.extend([dict(annual, start="2025-10-01", val=9), dict(annual, accn="0001652044-27-000999", val=8)])
        self.assertEqual(analyze_company("GOOG", "fixture").statements.income_statement[0][2]["revenue"], 402_836_000_000)
        observations.append(dict(annual, val=3))
        with self.assertRaisesRegex(ValueError, "distinct revenue value"):
            analyze_company("GOOG", "fixture")

    def test_peer_comparison_reports_actual_periods_values_and_separate_sources(self):
        result = self.research(PROMPT)
        self.assertEqual((result.status, result.run.model_request_count), ("completed", 0))
        self.assertEqual([(company.ticker, company.fiscal_periods) for company in result.run.coverage.companies], [
            ("MSFT", ((2025, "2024-07-01", "2025-06-30"),)),
            ("GOOGL", ((2025, "2025-01-01", "2025-12-31"),)),
        ])
        for text in ("281,724 | 68.82% | 71,611", "402,836 | 59.65% | 73,266", "/789019/", "/1652044/"):
            self.assertIn(text, result.run.text)
        self.assertEqual([call.args[0] for call in self.sec.call_args_list], [
            MSFT.submissions_url, MSFT.company_facts_url, ALPHABET.submissions_url, ALPHABET.company_facts_url,
        ])

    def test_aliases_deduplicate_and_bounded_model_plans_for_all_issuers_once(self):
        prompt = "比较微软、GOOG/GOOGL FY2025 一美元销售额扣除直接成本后还剩多少比例？"
        plan = dict(decision="execute", company="PEERS", fiscal_years=[2025], metrics=["gross_profit_margin"],
                    delivery="answer", money_unit="USD", reconcile=False)
        self.model.plan_json.return_value = AssistantTurn(json.dumps(plan), (), "offline-finance")
        result = self.research(prompt)
        self.assertEqual((result.status, result.run.planning["route"], result.run.model_request_count),
                         ("completed", "assisted", 1))
        self.assertEqual(tuple(item.ticker for item in result.run.coverage.companies), ("MSFT", "GOOGL"))
        self.assertEqual(self.sec.call_count, 4)

    def test_sec_failure_in_one_company_preserves_other_and_never_substitutes_data(self):
        def fail_alphabet(url, _):
            if url == ALPHABET.company_facts_url:
                raise TimeoutError()
            return self.payloads[url]

        self.sec.side_effect = fail_alphabet
        result = self.research(PROMPT)
        msft, googl = result.run.coverage.companies
        self.assertEqual((result.status, msft.status, googl.status), ("partial_success", "complete", "incomplete"))
        self.assertEqual(googl.unmet, ("sec_timeout",))
        self.assertEqual(googl.fiscal_periods, ())
        self.assertIn("281,724", result.run.text)
        self.assertNotIn("402,836", result.run.text)
        with TemporaryDirectory() as directory:
            saved = persist_run(result.run, Path(directory).resolve(), registered_tools=result.registered_tools,
                                sec_user_agent="fixture")
            self.assertEqual(tuple(json.loads(saved.partial_analysis.read_text(encoding="utf-8"))), ("MSFT",))

    def test_provider_fiscal_window_gap_marks_only_affected_year_for_each_company(self):
        result = self.research("比较微软和 Alphabet FY2025、FY2026 的营收。")
        self.assertEqual(result.status, "partial_success")
        self.assertEqual(result.run.coverage.delivered_years, (2025,))
        self.assertEqual(result.run.coverage.companies[1].unmet, ("fiscal_year:FY2026",))
        self.assertIn("FY2026 | 微软", result.run.text)
        self.assertNotIn("FY2026 | Alphabet", result.run.text)

    def test_excel_reports_are_isolated_by_issuer_and_contain_own_provenance(self):
        with TemporaryDirectory() as directory:
            result = self.research("比较微软和 Alphabet 最近三个完整财年的营收并导出 Excel。",
                                   report_root=Path(directory).resolve())
            self.assertEqual(result.status, "completed")
            self.assertEqual([path.name for path in result.reports],
                             ["MSFT_Financial_Analysis.xlsx", "GOOGL_Financial_Analysis.xlsx"])
            book = load_workbook(result.reports[1])
            self.addCleanup(book.close)
            self.assertEqual(book["Summary"]["D8"].value, 402_836_000_000)
            self.assertIn("revenue less cost", book["Income Statement"]["A9"].value)
            self.assertIn("/1652044/", book["Sources"]["J8"].hyperlink.target)

    def test_company_budget_is_shared_and_attached_to_unfulfilled_company(self):
        result = self.research(PROMPT, max_tool_calls=1)
        self.assertEqual(len(result.run.executions), 1)
        self.assertEqual(result.run.coverage.unmet, ("GOOGL:tool_limit",))
        self.assertEqual(result.status, "partial_success")

    def test_different_per_company_scopes_are_explicitly_declined(self):
        result = self.research("Compare Microsoft FY2024 revenue and Alphabet FY2025 net income.")
        self.assertEqual((result.status, result.run.error), ("incomplete", "peer_shared_scope"))
        self.sec.assert_not_called()

    def test_workbook_export_does_not_consume_budget_needed_for_peer_analysis(self):
        with TemporaryDirectory() as directory:
            result = self.research("比较微软和 Alphabet 最近三个完整财年的营收并导出 Excel。",
                                   report_root=Path(directory).resolve(), max_tool_calls=3)
            self.assertEqual([item.call.name for item in result.run.executions],
                             ["analyze_msft", "export_msft_excel", "analyze_googl"])
            self.assertEqual(result.status, "partial_success")
            self.assertEqual(result.run.coverage.companies[1].unmet, ("excel:tool_limit",))
