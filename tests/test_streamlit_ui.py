"""Exercise the real Streamlit script against archived and controlled SEC inputs."""

import json
import os
import unittest
from io import BytesIO
from pathlib import Path
from urllib.error import URLError
from unittest.mock import Mock, patch

from openpyxl import load_workbook
from pyarrow import ipc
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
CONTACT = "UI Research contact@example.test"


def _peer_responses():
    submissions, facts = sec_fixtures()
    google = json.loads(FIXTURE.read_text(encoding="utf-8"))["GOOGL"]
    return {MSFT.submissions_url: submissions, MSFT.company_facts_url: {"facts": {"us-gaap": facts}},
            ALPHABET.submissions_url: google["submissions"], ALPHABET.company_facts_url: google["company_facts"]}


class StreamlitResearchTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"SEC_USER_AGENT": "", "LLM_PROVIDER": "", "DEEPSEEK_API_KEY": ""}))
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

    def snapshot(self):
        return next(block.proto.body for block in self.app.get("html") if 'class="fa-snapshot"' in block.proto.body)

    def test_archived_single_uses_verified_source_and_all_three_downloads(self):
        with (patch.object(edgar, "_fetch_json") as fetch,
              patch("finanalyst_agent.research.create_text_model") as model):
            self.click("微软三年")
            self.submit()
        fetch.assert_not_called()
        model.assert_not_called()
        result = self.outcome()
        self.assertEqual((result.result.status, result.result.run.model_request_count), ("completed", 0))
        snapshot = self.snapshot()
        self.assertRegex(snapshot, r'营业收入</h3><span>USD 十亿</span></div>\s*<div><span>MSFT</span><strong>331\.839')
        self.assertIn("2025-07-01 至 2026-06-30", snapshot)
        charts = {json.loads(chart.proto.spec)["description"]: chart.proto
                  for chart in self.app.get("vega_lite_chart")}
        revenue = ipc.open_stream(charts["营业收入"].data.data).read_all().to_pylist()
        self.assertEqual([(point["FY"], point["value"]) for point in revenue],
                         [("FY2024", 245.122), ("FY2025", 281.724), ("FY2026", 331.839)])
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

    def test_peers_use_companies_from_the_question_and_configured_years_and_topics(self):
        self.app.selectbox(key="first_year").set_value(2024)
        self.app.selectbox(key="last_year").set_value(2025)
        self.app.multiselect(key="topics").set_value(["盈利能力", "现金流与资本支出"])
        responses = _peer_responses()
        with (patch.dict(os.environ, {"SEC_USER_AGENT": CONTACT}),
              patch.object(edgar, "_fetch_json", side_effect=lambda url, _: responses[url])):
            self.submit("比较微软与 Alphabet 的营收。")
        report = self.outcome().data
        self.assertEqual(report["fiscal_years"], [2024, 2025])
        self.assertEqual([company["ticker"] for company in report["companies"]], ["MSFT", "GOOGL"])
        left, right = (company["periods"][-1]["period_end"] for company in report["companies"])
        self.assertEqual((left, right), ("2025-06-30", "2025-12-31"))
        self.assertIn("capital_expenditures", self.outcome().result.run.coverage.delivered_metrics)
        self.assertTrue(any("https://www.sec.gov/Archives/" in str(table.value) for table in self.app.dataframe))

    def test_rerun_settings_changes_and_duplicate_submission_are_side_effect_free(self):
        with patch.object(research_terminal, "execute_request", wraps=research_terminal.execute_request) as execute:
            self.click("微软与 Alphabet")
            self.submit()
            original = self.outcome().result.run.run_id
            self.app.run()
            self.app.multiselect(key="topics").set_value(["盈利能力"]).run()
            self.app.multiselect(key="topics").set_value([]).run()
            self.submit(PEERS)
            self.assertIn("已显示这条问题的上次结果", self.app.info[0].value)
            self.assertEqual(self.outcome().result.run.run_id, original)
            self.assertEqual(execute.call_count, 1)
            self.assertEqual(self.app.success[0].value, "研究完成")
            self.assertNotIn("重新执行上次任务", [button.label for button in self.app.button])
            self.assertTrue(all("查看结果顶部" not in element.proto.body for element in self.app.get("html")))
            self.assertEqual(self.outcome().request.mode, research_terminal.ARCHIVED_MODE)

    def test_default_live_and_edited_example_prompt_for_contact_before_research(self):
        submissions, facts = sec_fixtures()
        with patch.object(edgar, "_fetch_json", side_effect=[submissions, {"facts": {"us-gaap": facts}}]) as fetch:
            self.assertFalse(self.app.radio)
            self.assertEqual([widget.label for widget in self.app.multiselect], ["分析主题"])
            self.assertNotIn("搜索公司", [button.label for button in self.app.button])
            self.assertNotIn("保存联系信息", [button.label for button in self.app.button])
            self.click("微软三年")
            self.submit(SINGLE)
            self.assertIn("保存联系信息", [button.label for button in self.app.button])
            self.click("保存联系信息")
            self.assertIn("英文或拼音姓名", self.app.error[0].value)
            fetch.assert_not_called()
            self.app.text_input(key="sec_contact_name").input("UI Research")
            self.app.text_input(key="sec_contact_email").input("contact@example.test")
            self.click("保存联系信息")
            fetch.assert_not_called()
            self.assertEqual(self.app.text_area(key="question").value, SINGLE)
            self.submit()
            self.assertEqual(self.outcome().result.status, "completed")
            self.assertEqual(self.outcome().request.mode, research_terminal.SEC_MODE)
            self.assertEqual([entry.args[1] for entry in fetch.call_args_list], [CONTACT] * 2)
            self.assertEqual(os.environ["SEC_USER_AGENT"], "")
            self.assertTrue(all(b"contact@example.test" not in download.content for download in self.outcome().downloads))

    def test_live_network_error_is_reported_without_archived_fallback(self):
        with (patch.dict(os.environ, {"SEC_USER_AGENT": CONTACT}),
              patch.object(edgar, "_fetch_json", side_effect=URLError("connection reset")) as fetch,
              patch("finanalyst_agent.research.read_archived_analysis") as archive):
            self.submit(SINGLE)
        self.assertEqual(fetch.call_count, 1)
        archive.assert_not_called()
        self.assertIn("实时 SEC 研究", self.app.error[0].value)
        self.assertTrue(any("SEC 网络连接中断" in item.value for item in self.app.text))
        self.assertEqual([item.format for item in self.outcome().downloads], ["trace"])

    def test_live_assisted_planning_reports_tool_and_actual_token_telemetry(self):
        submissions, facts = sec_fixtures()
        model = Mock(spec=DeepSeekTextModel, model="fixture-deepseek")
        plan = {"decision": "execute", "company": "MSFT", "fiscal_years": [2025], "metrics": ["revenue"],
                "delivery": "answer", "money_unit": "USD", "reconcile": False}
        model.plan_json.return_value = AssistantTurn(json.dumps(plan), (), "fixture-deepseek", TokenUsage(80, 20, 100))
        with (patch.dict(os.environ, {"SEC_USER_AGENT": CONTACT}),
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
        responses = _peer_responses()
        with (patch.dict(os.environ, {"SEC_USER_AGENT": CONTACT}),
              patch.object(edgar, "_fetch_json", side_effect=lambda url, _: responses[url])):
            self.submit("比较微软与 Alphabet FY2025–FY2026 的营收和自由现金流。")
        self.assertIn("研究部分完成", self.app.warning[0].value)
        self.assertTrue(any("GOOGL · 未取得 FY2026" in item.value for item in self.app.text))
        self.assertRegex(self.snapshot(), r'GOOGL</span><strong[^>]*>—</strong>')
        cash = self.app.get("vega_lite_chart")[1].proto
        self.assertEqual(json.loads(cash.spec)["mark"]["type"], "bar")
        points = ipc.open_stream(cash.data.data).read_all().to_pylist()
        self.assertEqual([(point["ticker"], point["FY"], point["value"]) for point in points],
                         [("MSFT", "FY2025", 71.611), ("GOOGL", "FY2025", 73.266)])
        self.assertEqual([period["fiscal_year"] for period in self.outcome().data["companies"][1]["periods"]], [2025])
        self.assertEqual(len(self.app.get("download_button")), 4)

    def test_unsupported_request_does_not_load_data_or_generate_reports(self):
        with (patch.dict(os.environ, {"SEC_USER_AGENT": CONTACT}),
              patch("finanalyst_agent.research.read_archived_analysis") as archive,
              patch.object(edgar, "_fetch_json") as fetch):
            self.submit("微软 FY2025 Q2 的营业收入。")
        archive.assert_not_called()
        fetch.assert_not_called()
        self.assertIn("研究未完成", self.app.error[0].value)
        self.assertIn("未支持", self.outcome().result.run.text)
        self.assertEqual([item.format for item in self.outcome().downloads], ["trace"])

    def test_conflicting_widget_scope_does_not_execute(self):
        self.app.selectbox(key="first_year").set_value(2025)
        with patch.object(research_terminal, "execute_request", wraps=research_terminal.execute_request) as execute:
            self.submit(SINGLE)
            self.assertIn("问题中的财年与所选区间不同", self.app.error[0].value)
        execute.assert_not_called()

    def test_live_peer_research_fetches_each_endpoint_once_even_after_reruns(self):
        responses = _peer_responses()
        with (patch.dict(os.environ, {"SEC_USER_AGENT": CONTACT}),
              patch.object(edgar, "_fetch_json", side_effect=lambda url, _: responses[url]) as fetch):
            self.submit(PEERS)
            self.app.run()
            self.submit(PEERS)
        self.assertEqual([call.args[0] for call in fetch.call_args_list], list(responses))
        self.assertEqual(self.outcome().result.status, "completed")
        self.assertEqual(self.outcome().request.mode, research_terminal.SEC_MODE)
