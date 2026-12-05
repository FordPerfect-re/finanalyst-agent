"""Exercise the real Streamlit script against archived and controlled SEC inputs."""

import json
import os
import unittest
from io import BytesIO
from pathlib import Path
from urllib.error import URLError
from unittest.mock import Mock, patch

from openpyxl import load_workbook
from streamlit.testing.v1 import AppTest

from finanalyst_agent import edgar, research_terminal
from finanalyst_agent.deepseek_adapter import DeepSeekTextModel
from finanalyst_agent.issuers import ALPHABET, MSFT
from finanalyst_agent.llm import AssistantTurn, TokenUsage
from test_analysis import sec_fixtures
from test_peer_research import FIXTURE


APP = Path(__file__).resolve().parents[1] / "streamlit_app.py"
SINGLE = "微软 FY2024–FY2026 的营收、营业利润率和自由现金流。"
PEERS = "比较微软与 Alphabet FY2024–FY2025 的营收和自由现金流。"


class StreamlitResearchTests(unittest.TestCase):
    def setUp(self):
        self.app = AppTest.from_file(str(APP), default_timeout=25).run()

    def click(self, label):
        next(button for button in self.app.button if button.label == label).click().run()
        self.assertFalse(self.app.exception)

    def submit(self, question=None):
        if question is not None:
            self.app.text_area(key="question").input(question)
        self.click("执行研究")

    def outcome(self):
        return self.app.session_state["terminal_session"]["run"]

    def test_archived_single_uses_verified_source_and_all_three_downloads(self):
        with (patch.object(edgar, "_fetch_json") as fetch,
              patch("finanalyst_agent.research.create_text_model") as model):
            self.click("微软三年")
            self.submit()
        fetch.assert_not_called()
        model.assert_not_called()
        result = self.outcome()
        self.assertEqual((result.result.status, result.result.run.model_request_count), ("completed", 0))
        self.assertIn("331.839", [metric.value for metric in self.app.metric])
        self.assertEqual(len(self.app.get("vega_lite_chart")), 5)
        self.assertEqual(result.data["fiscal_years"], [2024, 2025, 2026])
        downloads = {item.format: item.content for item in result.downloads}
        self.assertEqual(set(downloads), {"html", "excel", "json", "trace"})
        self.assertIn("归档数据演示", downloads["html"].decode())
        self.assertEqual(json.loads(downloads["json"])["data_origin"]["mode"], "archived")
        trace = json.loads(downloads["trace"])
        self.assertEqual((trace["verification"]["status"], trace["planning"]["data_mode"]), ("verified", "archived"))
        workbook = load_workbook(BytesIO(downloads["excel"]))
        self.addCleanup(workbook.close)
        self.assertIn("归档数据演示", workbook["Comparison"]["A4"].value)

    def test_peers_use_selected_companies_years_and_topics_in_one_run(self):
        self.app.multiselect(key="companies").set_value(["MSFT", "GOOGL"])
        self.app.selectbox(key="first_year").set_value(2024)
        self.app.selectbox(key="last_year").set_value(2025)
        self.app.multiselect(key="topics").set_value(["盈利能力", "现金流与资本支出"])
        self.submit("比较营收。")
        report = self.outcome().data
        self.assertEqual(report["fiscal_years"], [2024, 2025])
        self.assertEqual([company["ticker"] for company in report["companies"]], ["MSFT", "GOOGL"])
        left, right = (company["periods"][-1]["period_end"] for company in report["companies"])
        self.assertEqual((left, right), ("2025-06-30", "2025-12-31"))
        self.assertIn("capital_expenditures", self.outcome().result.run.coverage.delivered_metrics)
        self.assertTrue(any("https://www.sec.gov/Archives/" in str(table.value) for table in self.app.dataframe))

    def test_rerun_settings_changes_and_duplicate_submission_are_side_effect_free(self):
        with patch.object(research_terminal, "execute_request", wraps=research_terminal.execute_request) as execute:
            self.submit(PEERS)
            original = self.outcome().result.run.run_id
            self.app.run()
            self.app.multiselect(key="topics").set_value(["盈利能力"]).run()
            self.app.multiselect(key="topics").set_value([]).run()
            self.submit(PEERS)
            self.assertIn("已显示这条问题的上次结果", self.app.info[0].value)
            self.app.radio(key="mode").set_value(research_terminal.SEC_MODE).run()
            self.assertEqual(self.outcome().result.run.run_id, original)
            self.assertEqual(execute.call_count, 1)
            self.assertIn("归档数据演示", self.app.success[0].value)
            self.assertNotIn("重新执行上次任务", [button.label for button in self.app.button])
            self.app.radio(key="mode").set_value(research_terminal.ARCHIVED_MODE).run()
            self.click("重新执行上次任务")
            self.assertEqual(execute.call_count, 2)
            self.assertNotEqual(self.outcome().result.run.run_id, original)

    def test_live_mode_prompts_for_session_contact_before_search_or_research(self):
        contact = "UI Research contact@example.test"
        submissions, facts = sec_fixtures()
        directory = {"0": {"cik_str": 789019, "ticker": "MSFT", "title": "MICROSOFT CORP"}}
        with (patch.dict(os.environ, {"SEC_USER_AGENT": ""}),
              patch.object(edgar, "_fetch_json", side_effect=[directory, submissions, {"facts": {"us-gaap": facts}}]) as fetch):
            self.app.radio(key="mode").set_value(research_terminal.SEC_MODE).run()
            self.assertIn("保存联系信息", [button.label for button in self.app.button])
            self.submit(SINGLE)
            self.click("保存联系信息")
            self.assertIn("英文或拼音姓名", self.app.error[0].value)
            fetch.assert_not_called()
            self.app.text_input(key="sec_contact_name").input("UI Research")
            self.app.text_input(key="sec_contact_email").input("contact@example.test")
            self.click("保存联系信息")
            fetch.assert_not_called()
            self.assertEqual(self.app.text_area(key="question").value, SINGLE)
            self.app.text_input(key="company_search").input("MSFT")
            self.click("搜索公司")
            self.assertEqual(self.app.button(key="add_MSFT").label, "添加 微软（MSFT）")
            self.submit()
            self.assertEqual(self.outcome().result.status, "completed")
            self.assertEqual([entry.args[1] for entry in fetch.call_args_list], [contact] * 3)
            self.assertEqual(os.environ["SEC_USER_AGENT"], "")
            self.assertTrue(all(b"contact@example.test" not in download.content for download in self.outcome().downloads))

    def test_live_network_error_is_reported_without_archived_fallback(self):
        self.app.radio(key="mode").set_value(research_terminal.SEC_MODE).run()
        with (patch.dict(os.environ, {"SEC_USER_AGENT": "UI test fixture"}),
              patch.object(edgar, "_fetch_json", side_effect=URLError("connection reset")) as fetch,
              patch("finanalyst_agent.research.read_archived_analysis") as archive):
            self.submit(SINGLE)
        self.assertEqual(fetch.call_count, 1)
        archive.assert_not_called()
        self.assertIn("实时 SEC 研究", self.app.error[0].value)
        self.assertTrue(any("SEC 网络连接中断" in item.value for item in self.app.text))
        self.assertEqual([item.format for item in self.outcome().downloads], ["trace"])

    def test_live_assisted_planning_reports_tool_and_actual_token_telemetry(self):
        self.app.radio(key="mode").set_value(research_terminal.SEC_MODE).run()
        submissions, facts = sec_fixtures()
        model = Mock(spec=DeepSeekTextModel, model="fixture-deepseek")
        plan = {"decision": "execute", "company": "MSFT", "fiscal_years": [2025], "metrics": ["revenue"],
                "delivery": "answer", "money_unit": "USD", "reconcile": False}
        model.plan_json.return_value = AssistantTurn(json.dumps(plan), (), "fixture-deepseek", TokenUsage(80, 20, 100))
        with (patch.dict(os.environ, {"SEC_USER_AGENT": "UI test fixture"}),
              patch("finanalyst_agent.research.create_text_model", return_value=model),
              patch.object(edgar, "_fetch_json", side_effect=[submissions, {"facts": {"us-gaap": facts}}]) as fetch):
            self.submit("请对照微软 FY2025 的营收。")
        self.assertIn("实时 SEC 研究", self.app.success[0].value)
        model.plan_json.assert_called_once()
        self.assertEqual(fetch.call_count, 2)
        metrics = {item.label: item.value for item in self.app.metric}
        self.assertEqual((metrics["数据验证"], metrics["模型请求"], metrics["已报告 Token"]), ("内部一致性核验通过", "1", "100"))
        self.assertEqual(self.outcome().data["data_origin"]["mode"], "sec")

    def test_partial_peer_results_retain_available_periods_and_downloads(self):
        self.submit("比较微软与 Alphabet FY2025–FY2026 的营收和自由现金流。")
        self.assertIn("研究部分完成", self.app.warning[0].value)
        self.assertTrue(any("GOOGL · 未取得 FY2026" in item.value for item in self.app.text))
        self.assertEqual([period["fiscal_year"] for period in self.outcome().data["companies"][1]["periods"]], [2025])
        self.assertEqual(len(self.app.get("download_button")), 4)

    def test_unsupported_request_does_not_load_data_or_generate_reports(self):
        with patch("finanalyst_agent.research.read_archived_analysis") as archive:
            self.submit("微软 FY2025 Q2 的营业收入。")
        archive.assert_not_called()
        self.assertIn("研究未完成", self.app.error[0].value)
        self.assertIn("未支持", self.outcome().result.run.text)
        self.assertEqual([item.format for item in self.outcome().downloads], ["trace"])

    def test_conflicting_widget_scope_does_not_execute(self):
        self.app.multiselect(key="companies").set_value(["GOOGL"])
        with patch.object(research_terminal, "execute_request", wraps=research_terminal.execute_request) as execute:
            self.submit(SINGLE)
            self.assertIn("问题中的公司与所选公司不同", self.app.error[0].value)
            self.submit("Alphabet FY2025 的营收。")
        execute.assert_called_once()

    def test_live_peer_research_fetches_each_endpoint_once_even_after_reruns(self):
        self.app.radio(key="mode").set_value(research_terminal.SEC_MODE).run()
        submissions, facts = sec_fixtures()
        google = json.loads(FIXTURE.read_text(encoding="utf-8"))["GOOGL"]
        responses = {MSFT.submissions_url: submissions, MSFT.company_facts_url: {"facts": {"us-gaap": facts}},
                     ALPHABET.submissions_url: google["submissions"], ALPHABET.company_facts_url: google["company_facts"]}
        with (patch.dict(os.environ, {"SEC_USER_AGENT": "UI test fixture"}),
              patch.object(edgar, "_fetch_json", side_effect=lambda url, _: responses[url]) as fetch):
            self.submit(PEERS)
            self.app.run()
            self.submit(PEERS)
        self.assertEqual([call.args[0] for call in fetch.call_args_list], list(responses))
        self.assertEqual(self.outcome().result.status, "completed")
