import io
import json
import os
import re
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import URLError
from unittest.mock import Mock, call, patch

from openpyxl import load_workbook

from finanalyst_agent import agent_loop, deepseek_adapter, edgar, financial_tools, pev_harness
from finanalyst_agent.__main__ import main
from finanalyst_agent.analysis import analyze_msft
from finanalyst_agent.deepseek_adapter import DeepSeekTextModel
from finanalyst_agent.finance_verification import build_claims, matches_value, read_evidence, select_years, verify_claims
from finanalyst_agent.llm import AssistantTurn
from finanalyst_agent.research_plan import plan_research
from finanalyst_agent.run_trace import persist_run, report_relative_path
from test_agent_loop import calls
from test_analysis import sec_fixtures
from test_tool_calling import function, reply


ROOT = Path(__file__).resolve().parents[1]
TASKS = {case["id"]: case["prompt"] for case in json.loads((ROOT / "benchmark/tasks.json").read_text(encoding="utf-8"))["cases"]}
CONTACT = "Fixture analyst contact@example.test"
E001 = ROOT / "outputs/p3-e001/live-v1-network"
E002 = ROOT / "outputs/p3-e002/langgraph-live"


class ResearchPlanTests(unittest.TestCase):
    def test_standard_research_plan_preserves_requested_fields_and_years(self):
        plan = plan_research(TASKS["research"])
        self.assertEqual((plan.task_type, plan.company, plan.fiscal_years, plan.delivery),
                         ("research", "MSFT", (2024, 2025, 2026), "answer"))
        self.assertEqual(set(plan.metrics), {"gross_profit_margin", "operating_margin", "net_income",
                         "operating_cash_flow", "capital_expenditures", "free_cash_flow", "operating_cash_flow_to_net_income"})
        self.assertTrue(plan.reconcile)
        self.assertEqual(plan.money_unit, "USD_million")

    def test_scope_and_report_fast_paths(self):
        for prompt, outcome in ((TASKS["chat"], "chat"), (TASKS["unsupported"], "unsupported"),
                                ("MSFT vs NVDA FY2026 revenue", "unsupported"),
                                ("微软 FY2026 Q2 收入", "clarify"),
                                ("Microsoft FY2026 EBITDA", "clarify"),
                                ("微软 2026 营业收入", "clarify")):
            with self.subTest(prompt=prompt):
                self.assertEqual(plan_research(prompt).task_type, outcome)
        self.assertEqual(plan_research(TASKS["excel"]).delivery, "excel_path")
        self.assertEqual(plan_research(TASKS["unsupported"]).company, "AAPL")
        self.assertEqual(plan_research(TASKS["revenue"]).response_format, "revenue_json")
        self.assertEqual(plan_research(TASKS["missing"]).metrics, ("roe", "revenue_growth"))


class PEVTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.report_root = self.root / "excel"
        self.registry = financial_tools.create_financial_tools(CONTACT, report_root=self.report_root)
        submissions, facts = sec_fixtures()
        self.responses = {edgar.SUBMISSIONS_URL: submissions, edgar.COMPANY_FACTS_URL: {"facts": {"us-gaap": facts}}}
        self.sec = self.enterContext(patch.object(edgar, "_fetch_json", side_effect=self._sec_response))
        self.model = Mock(spec_set=["model", "next_turn"])
        self.model.model = "mock"
        self.model.next_turn.side_effect = AssertionError("Financial planning must not request a model turn")

    def _sec_response(self, url, user_agent):
        return self.responses[url]

    def _run(self, prompt, **limits):
        return pev_harness.run_pev_agent(self.model, self.registry, prompt, **limits)

    def _persist(self, result):
        return persist_run(result, self.root / "agent-runs", registered_tools=frozenset(
            tool.name for tool in self.registry.definitions()
        ), sec_user_agent=CONTACT)

    def _claims(self, prompt):
        plan = plan_research(prompt)
        evidence = read_evidence(analyze_msft(CONTACT).to_dict())
        years = select_years(plan, evidence)
        return plan, years, evidence, build_claims(plan, years, evidence)

    def test_chat_uses_single_budgeted_no_tool_request_and_unsupported_skips_model(self):
        self.model.next_turn.side_effect = None
        self.model.next_turn.return_value = AssistantTurn("Hello!", (), "mock")
        chat = self._run(TASKS["chat"])
        self.assertEqual((chat.text, chat.model_request_count, chat.verification.status), ("Hello!", 1, "not_applicable"))
        self.model.next_turn.assert_called_once_with(TASKS["chat"], (), ())
        unsupported = self._run(TASKS["unsupported"])
        self.assertIn("只支持微软（MSFT）", unsupported.text)
        self.assertEqual((unsupported.model_request_count, unsupported.executions), (0, ()))
        self.sec.assert_not_called()

    def test_model_retry_and_exhaustion_keep_original_request_budget(self):
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-key"}), patch.object(agent_loop, "sleep") as sleep:
            with patch.object(deepseek_adapter, "urlopen", side_effect=[TimeoutError(), reply("stop", content="Done.")]) as http:
                result = pev_harness.run_pev_agent(DeepSeekTextModel(), self.registry, TASKS["chat"], max_model_requests=2)
            self.assertEqual((result.termination, result.model_request_count), ("completed", 2))
            sleep.assert_called_once_with(0.5)
            self.assertEqual(http.call_args_list[0].args[0].data, http.call_args_list[1].args[0].data)
            self.assertNotIn("tools", json.loads(http.call_args.args[0].data))
            with patch.object(deepseek_adapter, "urlopen", side_effect=TimeoutError()) as http:
                result = pev_harness.run_pev_agent(DeepSeekTextModel(), self.registry, TASKS["chat"], max_model_requests=1)
            self.assertEqual((result.termination, result.model_request_count), ("model_request_limit", 1))
            http.assert_called_once()
        self.sec.assert_not_called()

    def test_unsolicited_chat_tool_request_never_executes(self):
        with patch.dict(os.environ, {"DEEPSEEK_API_KEY": "test-key"}), patch.object(
            deepseek_adapter, "urlopen", return_value=calls(function()),
        ):
            outcome = pev_harness.run_pev_agent(DeepSeekTextModel(), self.registry, TASKS["chat"])
        self.assertEqual((outcome.termination, outcome.executions, outcome.verification.status),
                         ("invalid_tool_call", (), "unverified"))
        self.sec.assert_not_called()

    def test_financial_query_uses_one_verified_tool_no_model_and_typed_json(self):
        result = self._run(TASKS["revenue"])
        self.assertEqual(json.loads(result.text), {
            "fiscal_year": 2026, "revenue_usd": 331_839_000_000, "accession": "0001193125-26-323660",
        })
        self.assertEqual((result.status, result.verification.status, result.model_request_count), ("completed", "verified", 0))
        self.assertEqual(self.sec.call_args_list, [call(edgar.SUBMISSIONS_URL, CONTACT), call(edgar.COMPANY_FACTS_URL, CONTACT)])
        self.model.next_turn.assert_not_called()

    def test_verifier_accepts_legitimate_amount_and_ratio_rounding_and_rejects_off_by_one(self):
        amount = Decimal(331_839_000_000)
        for value, unit in (("331839000000", "USD"), ("331839", "USD_million"),
                            ("331.839", "USD_billion"), ("331.84", "USD_billion"), ("3318.39", "USD_100m")):
            with self.subTest(value=value, unit=unit):
                self.assertTrue(matches_value(Decimal(value), unit, amount, "USD"))
        self.assertFalse(matches_value(Decimal("331838999999"), "USD", amount, "USD"))
        self.assertFalse(matches_value(Decimal("331.83"), "USD_billion", amount, "USD"))
        self.assertFalse(matches_value(Decimal("NaN"), "USD_billion", amount, "USD"))
        self.assertTrue(matches_value(Decimal("67.94"), "percent", Decimal("0.67944"), "fraction"))
        self.assertTrue(matches_value(Decimal("1.37"), "multiple", Decimal("1.36774854"), "multiple"))
        self.assertFalse(matches_value(Decimal("1.37"), "percent", Decimal("1.36774854"), "multiple"))
        self.assertTrue(matches_value(Decimal("12.34"), "percent", Decimal("0.12345"), "fraction"))
        self.assertTrue(matches_value(Decimal("12.35"), "percent", Decimal("0.12345"), "fraction"))

    def test_missing_indicators_remain_unavailable_and_cannot_be_zero_filled(self):
        plan, years, evidence, claims = self._claims(TASKS["missing"])
        self.assertEqual([claim.missing_reason for claim in claims], ["missing_opening_balance", "missing_prior_year"])
        self.assertEqual(verify_claims(plan, years, evidence, claims), ())
        zero_filled = (replace(claims[0], value=Decimal(0)), claims[1])
        self.assertIn("claim_missing", verify_claims(plan, years, evidence, zero_filled))
        result = self._run(TASKS["missing"])
        self.assertIn("缺少期初股东权益余额", result.text)
        self.assertRegex(result.text, r"缺少\s*FY2023\s*营业收入")

    def test_historical_units_sources_and_year_misattribution_are_rejected(self):
        plan, years, evidence, claims = self._claims(TASKS["research"])
        first = (E001 / "research-01/answer.md").read_text(encoding="utf-8")
        third = (E001 / "research-03/answer.md").read_text(encoding="utf-8")
        self.assertIn("FY2024 → FY2026，美元", first)
        self.assertFalse(any(accession in first for accession in evidence.filings.values()))
        delta = next(claim for claim in claims if claim.from_year and claim.metric == "operating_cash_flow")
        delta_pattern = re.search(r"FY(\d{4}) 经营现金流增加 ([\d,]+)", third)
        self.assertIsNotNone(delta_pattern)
        value = Decimal(delta_pattern[2].replace(",", ""))
        wrong_unit = replace(delta, value=value, unit="USD")
        wrong_period = replace(delta, from_year=int(delta_pattern[1]) - 1)
        for bad, reasons in ((wrong_unit, ("claim_unit", "claim_amount")), (wrong_period, ("claim_coverage",)),
                             (replace(delta, accessions=()), ("claim_source",))):
            with self.subTest(reasons=reasons):
                draft = tuple(bad if item == delta else item for item in claims)
                self.assertTrue(set(reasons) <= set(verify_claims(plan, years, evidence, draft)))

    def test_historical_investment_cycle_statement_is_outside_verification_contract(self):
        plan, years, evidence, claims = self._claims(TASKS["research"])
        original = (E002 / "research-01/answer.md").read_text(encoding="utf-8")
        sentence = next(line for line in original.splitlines() if "同一个扩张性投资周期" in line)
        self.assertEqual(verify_claims(plan, years, evidence, (*claims, sentence)), ("unsupported_claim",))
        result = self._run(TASKS["research"])
        self.assertNotIn("投资周期", result.text)
        self.assertIn("自由现金流等于经营现金流减现金资本支出", result.text)
        self.assertEqual(result.verification.status, "verified")

    def test_invalid_provenance_and_fcf_are_rejected_before_delivery(self):
        for mutation in (
            lambda data: data["facts"][0].update(filing_index_url="https://example.invalid/unverified"),
            lambda data: data["annual_metrics"][-1]["metrics"]["free_cash_flow"].update(value=66_987_000_001),
        ):
            payload = analyze_msft(CONTACT).to_dict()
            mutation(payload)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                read_evidence(payload)

    def test_invalid_source_data_is_not_persisted_as_a_valid_partial_artifact(self):
        payload = analyze_msft(CONTACT).to_dict()
        payload["annual_metrics"][-1]["metrics"]["gross_profit_margin"]["value"] = "0.9999"
        self.registry = financial_tools.ToolRegistry()
        self.registry.register("analyze_msft", "analysis", lambda: payload)
        result = self._run(TASKS["revenue"])
        self.assertEqual((result.status, result.termination, result.verification.status),
                         ("failed", "verification_failed", "unverified"))
        self.assertIsNone(self._persist(result).partial_analysis)

    def test_old_sec_timeout_failures_stop_after_first_attempt_and_keep_reason(self):
        for root, case in ((E001, "sec-timeout-03"), (E002, "sec-timeout-02")):
            results = json.loads((root / "results.json").read_text(encoding="utf-8"))
            old = next(item for item in results if item["directory"] == case)
            self.assertGreater(old["sec_request_count"], 2)

        def timeout(url, contact):
            if url == edgar.COMPANY_FACTS_URL:
                raise URLError(TimeoutError("private upstream detail"))
            return self.responses[url]

        self.sec.side_effect = timeout
        result = self._run(TASKS["sec-timeout"])
        self.assertIn("SEC 取数超时", result.text)
        self.assertEqual((result.error, result.verification.status, result.model_request_count),
                         ("sec_timeout", "data_unavailable", 0))
        self.assertEqual(self.sec.call_count, 2)
        self.assertEqual([item.error_code for item in result.executions], ["execution_failed"])
        trace = self._persist(result).trace.read_text(encoding="utf-8")
        self.assertEqual(json.loads(trace)["tools"][0]["detail_code"], "sec_timeout")
        self.assertNotIn("private upstream detail", trace)
        self.assertFalse(self.report_root.exists())

    def test_repair_uses_existing_data_once_and_keeps_safe_findings(self):
        def initial_then_clean(plan, years, evidence):
            values = build_claims(plan, years, evidence)
            return (replace(values[0], value=Decimal(123)),) if proposer.call_count == 1 else values

        with patch.object(pev_harness, "build_claims", side_effect=initial_then_clean) as proposer:
            result = self._run(TASKS["revenue"])
        self.assertEqual((result.status, result.verification.checks, result.verification.corrections), ("completed", 2, 1))
        self.assertEqual(result.verification.issues, ("claim_amount",))
        self.assertEqual(json.loads(result.text)["revenue_usd"], 331_839_000_000)
        self.assertEqual(self.sec.call_count, 2)
        self.model.next_turn.assert_not_called()

    def test_repair_exhaustion_preserves_analysis_and_does_not_report_complete(self):
        with patch.object(pev_harness, "build_claims", return_value=()) as proposer:
            result = self._run(TASKS["revenue"])
        self.assertEqual(proposer.call_count, 2)
        self.assertEqual((result.status, result.termination, result.verification.status, result.verification.corrections),
                         ("partial_success", "verification_failed", "unverified", 1))
        self.assertTrue(result.text.startswith("未验证"))
        self.assertNotIn("331839000000", result.text)
        self.assertTrue(self._persist(result).partial_analysis.is_file())
        self.assertEqual(self.sec.call_count, 2)

    def test_requested_fiscal_year_outside_scope_stays_unverified(self):
        result = self._run("查询微软 FY2022 营业收入")
        self.assertEqual((result.status, result.error, result.verification.status),
                         ("partial_success", "fiscal_year", "unverified"))
        self.assertNotRegex(result.text, r"\d{6}")

    def test_verified_excel_is_exported_once_and_cli_writes_trace(self):
        argv = ["finanalyst-agent", "--agent-harness", "pev", "--sec-user-agent", CONTACT, "--llm-agent-prompt", TASKS["excel"]]
        stdout = io.StringIO()
        with (patch.dict(os.environ, {"LLM_PROVIDER": "deepseek"}), patch("sys.argv", argv),
              patch("finanalyst_agent.__main__.AGENT_REPORT_ROOT", self.report_root), redirect_stdout(stdout)):
            main()
        result = json.loads(stdout.getvalue())
        self.assertEqual((result["verification"]["status"], result["model_request_count"], result["tool_call_count"]),
                         ("verified", 0, 2))
        report = self.report_root / result["text"]
        self.assertEqual(list(self.report_root.glob("*/*.xlsx")), [report])
        workbook = load_workbook(report, read_only=True)
        self.addCleanup(workbook.close)
        self.assertEqual(workbook["Income Statement"]["D7"].value, 331_839_000_000)
        self.assertEqual(self.sec.call_count, 2)

    def test_tool_budget_exhaustion_never_exports_and_preserves_completed_analysis(self):
        result = self._run(TASKS["excel"], max_tool_calls=1)
        self.assertEqual((result.status, result.termination, result.verification.status),
                         ("partial_success", "tool_limit", "unverified"))
        self.assertEqual(len(result.executions), 1)
        self.assertIsNone(report_relative_path(result.executions[0]))
        self.assertTrue(self._persist(result).partial_analysis.is_file())
        self.assertFalse(self.report_root.exists())
