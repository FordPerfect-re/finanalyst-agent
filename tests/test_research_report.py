"""Production-entry regressions for the versioned financial reporting bundle."""

import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from openpyxl import load_workbook

from finanalyst_agent import edgar
from finanalyst_agent.__main__ import main
from finanalyst_agent.issuers import ALPHABET, MSFT
from finanalyst_agent.research import run_research
from finanalyst_agent.research_report import COMPARISON_METRICS
from test_analysis import sec_fixtures
from test_peer_research import FIXTURE


class HtmlPoints(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.points = {}
        self.feed(markup)

    def handle_starttag(self, tag, attrs):
        if tag == "circle":
            data = dict(attrs)
            self.points[(data["data-series"], int(data["data-year"]), data["data-metric"])] = Decimal(data["data-value"])


class ResearchReportTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory())).resolve()
        submissions, facts = sec_fixtures()
        alphabet = json.loads(FIXTURE.read_text(encoding="utf-8"))["GOOGL"]
        self.payloads = {
            MSFT.submissions_url: submissions, MSFT.company_facts_url: {"facts": {"us-gaap": facts}},
            ALPHABET.submissions_url: alphabet["submissions"], ALPHABET.company_facts_url: alphabet["company_facts"],
        }
        self.sec = self.enterContext(patch.object(edgar, "_fetch_json", side_effect=lambda url, _: self.payloads[url]))
        self.model = Mock(model="reports-test-model")

    def task(self, prompt, **kwargs):
        return run_research(prompt, sec_user_agent="fixture", model=self.model, report_root=self.directory, **kwargs)

    def artifacts(self, result):
        self.assertIsNotNone(result.bundle)
        self.assertEqual(result.bundle.schema_version, 1)
        return {item.format: item.path for item in result.bundle.artifacts}

    def test_single_report_is_standalone_and_uses_verified_sources(self):
        result = self.task("生成微软 FY2024–FY2026 的 HTML 研究报告。")
        paths = self.artifacts(result)
        self.assertEqual(set(paths), {"html", "json"})
        self.assertEqual((result.status, result.run.model_request_count, len(result.run.executions)), ("completed", 0, 1))
        html = paths["html"].read_text(encoding="utf-8")
        for text in ("核心摘要", "核心财务指标", "盈利能力", "经营现金流", "现金资本支出", "研究结论",
                     "数据来源", "算术关系", "2025-07-01", "331.839", "缺少 FY2023"):
            self.assertIn(text, html)
        self.assertNotIn("<script", html)
        self.assertNotIn("<link", html)
        data = json.loads(paths["json"].read_text(encoding="utf-8"))
        self.assertEqual(data["fiscal_years"], [2024, 2025, 2026])
        self.assertEqual(data["companies"][0]["periods"][0]["metrics"]["revenue_growth"]["value"], None)
        self.assertEqual(HtmlPoints(html).points.get(("MSFT", 2024, "revenue_growth")), None)
        self.model.plan_json.assert_not_called()

    def test_comparison_exports_one_workbook_with_selected_years_and_native_links(self):
        result = self.task("比较微软与 Alphabet FY2024–FY2025 并交付 HTML 报告和 Excel。")
        paths = self.artifacts(result)
        self.assertEqual((result.status, set(paths)), ("completed", {"excel", "json", "html"}))
        self.assertEqual(result.reports, (paths["excel"],))
        self.assertEqual(self.sec.call_count, 4)
        data = json.loads(paths["json"].read_text(encoding="utf-8"))
        self.assertEqual(data["fiscal_years"], [2024, 2025])
        self.assertEqual([company["ticker"] for company in data["companies"]], ["MSFT", "GOOGL"])
        with paths["excel"].open("rb") as source:
            book = load_workbook(source)
        self.addCleanup(book.close)
        self.assertEqual(book.sheetnames, ["Comparison", "Trends", "Chart Data", "Financial Metrics", "Sources", "Coverage"])
        sheet = book["Comparison"]
        self.assertEqual(sheet.max_row, 9)
        self.assertIsNone(sheet["F6"].value)
        self.assertEqual(sheet["C8"].value.date(), date(2024, 7, 1))
        self.assertEqual(sheet["C9"].value.date(), date(2025, 1, 1))
        self.assertIn("%", sheet["F8"].number_format)
        self.assertIn("$", sheet["E8"].number_format)
        self.assertEqual(sheet.freeze_panes, "A6")
        accession = next(row for row in book["Sources"].iter_rows(min_row=6)
                         if [row[i].value for i in (0, 1, 6)] == ["GOOGL", 2025, "revenue"])
        self.assertEqual(accession[8].value, "us-gaap:Revenues")
        self.assertIn("/1652044/", accession[10].hyperlink.target)
        self.assertEqual(len(book["Trends"]._charts), 5)

    def test_chart_points_html_workbook_and_raw_facts_reconcile_to_json(self):
        paths = self.artifacts(self.task("微软与 Alphabet FY2024–FY2025 同业研究", report_formats=("html", "excel")))
        data = json.loads(paths["json"].read_text(encoding="utf-8"))
        markup = paths["html"].read_text(encoding="utf-8")
        metrics = {key for chart in data["charts"] for key in chart["metrics"]}
        chart_points = {}
        rows = {}
        for company in data["companies"]:
            for period in company["periods"]:
                key = (company["ticker"], period["fiscal_year"])
                rows[key] = period["metrics"]
                by_fact = {fact["metric"]: fact["value"] for fact in company["facts"]
                           if fact["fiscal_year"] == period["fiscal_year"]}
                self.assertEqual(period["metrics"]["revenue"]["value"], by_fact["revenue"])
                self.assertEqual(period["metrics"]["free_cash_flow"]["value"],
                                 by_fact["operating_cash_flow"] - by_fact["capital_expenditures"])
                chart_points.update({(*key, metric): Decimal(point["value"]) for metric, point in period["metrics"].items()
                                     if metric in metrics and point["value"] is not None})
        self.assertEqual(HtmlPoints(markup).points, chart_points)
        book = load_workbook(paths["excel"])
        self.addCleanup(book.close)
        for row in book["Comparison"].iter_rows(min_row=6, values_only=True):
            year, ticker = row[:2]
            for metric, value in zip(COMPARISON_METRICS, row[4:], strict=True):
                exact = rows[ticker, year][metric]["value"]
                if exact is None or data["metrics"][metric]["unit"] == "USD":
                    self.assertEqual(value, exact)
                else:
                    self.assertAlmostEqual(value, float(exact), places=14)
        series_keys = {"营业": "operating_margin", "毛利": "gross_profit_margin", "净利": "net_profit_margin"}
        cached_count = 0
        chart_metrics = {chart["title"]: chart["metrics"] for chart in data["charts"]}
        for chart in book["Trends"]._charts:
            title = chart.title.tx.rich.p[0].r[0].t
            for series in chart.series:
                self.assertIn("'Chart Data'!", series.val.numRef.f)
                company, _, label = series.tx.strRef.strCache.pt[0].v.partition(" ")
                metric = series_keys[label] if label else chart_metrics[title][0]
                years = [int(value.v[2:]) for value in series.cat.strRef.strCache.pt]
                for point in series.val.numRef.numCache.pt:
                    self.assertAlmostEqual(point.v, float(chart_points[company, years[point.idx], metric]), places=14)
                    cached_count += 1
        self.assertEqual(cached_count, len(chart_points))

    def test_outside_requested_window_is_used_as_context_only_when_needed(self):
        result = self.task("交付微软 FY2025 的 Excel 比较工作簿。")
        self.assertEqual(result.status, "completed")
        paths = self.artifacts(result)
        data = json.loads(paths["json"].read_text(encoding="utf-8"))
        company, = data["companies"]
        period, = company["periods"]
        self.assertEqual(data["fiscal_years"], [2025])
        self.assertEqual(period["fiscal_year"], 2025)
        self.assertEqual([(item["fiscal_year"], item["context_only"]) for item in company["filings"]],
                         [(2024, True), (2025, False)])
        self.assertEqual(len(period["metrics"]["revenue_growth"]["accessions"]), 2)
        self.assertEqual(len(result.run.executions), 1)

    def test_partial_coverage_keeps_missing_company_year_blank_and_charts_gap(self):
        result = self.task("比较微软与 Alphabet FY2025–FY2026 营收并交付 HTML 和 Excel。")
        self.assertEqual(result.status, "partial_success")
        paths = self.artifacts(result)
        data = json.loads(paths["json"].read_text(encoding="utf-8"))
        self.assertEqual(data["coverage"]["unmet"], ["GOOGL:fiscal_year:FY2026"])
        self.assertNotIn(("GOOGL", 2026, "free_cash_flow"), HtmlPoints(paths["html"].read_text(encoding="utf-8")).points)
        self.assertIn("部分完成", paths["html"].read_text(encoding="utf-8"))
        book = load_workbook(paths["excel"])
        self.addCleanup(book.close)
        self.assertEqual((book["Comparison"]["A9"].value, book["Comparison"]["B9"].value), (2026, "GOOGL"))
        self.assertIsNone(book["Comparison"]["E9"].value)

    def test_no_export_from_an_unverified_source(self):
        with patch("finanalyst_agent.pev_harness.read_evidence", side_effect=ValueError):
            result = self.task("导出微软 FY2025 HTML 报告。")
        self.assertEqual(result.status, "incomplete")
        self.assertEqual(result.bundle.missing_formats, ("html", "json"))
        self.assertEqual(result.bundle.artifacts, ())
        self.assertEqual(list(self.directory.iterdir()), [])

    def test_report_file_failure_marks_coverage_and_keeps_successful_formats(self):
        with patch("finanalyst_agent.research_report_excel.write_excel", side_effect=OSError):
            result = self.task("微软 FY2025 HTML 和 Excel 财务研究报告。")
        self.assertEqual((result.status, result.bundle.missing_formats), ("partial_success", ("excel",)))
        paths = self.artifacts(result)
        data = json.loads(paths["json"].read_text(encoding="utf-8"))
        self.assertIn("report:excel:unavailable", data["coverage"]["unmet"])
        self.assertEqual(set(paths), {"html", "json"})
        self.assertEqual(result.reports, ())

    def test_cli_saves_artifacts_and_trace_without_a_configured_model_for_fast_reports(self):
        output = io.StringIO()
        with (patch("finanalyst_agent.research.create_text_model", return_value=object()),
              patch("sys.argv", ["finanalyst-agent", "--llm-agent-prompt", "微软 FY2025 财务研究",
                                 "--report-format", "html", "--report-format", "excel",
                                 "--report-dir", str(self.directory), "--sec-user-agent", "fixture"]),
              redirect_stdout(output)):
            main()
        data = json.loads(output.getvalue())
        self.assertEqual((data["status"], data["model_request_count"]), ("completed", 0))
        self.assertTrue(Path(data["trace_path"]).is_file())
        self.assertEqual([item["format"] for item in data["report_bundle"]["artifacts"]], ["html", "excel", "json"])
        self.assertTrue(all(Path(item["path"]).is_file() for item in data["report_bundle"]["artifacts"]))

    def test_archived_cli_uses_checked_in_snapshots_and_labels_output_offline(self):
        output = io.StringIO()
        with (patch("finanalyst_agent.research.create_text_model") as create_model,
              patch("sys.argv", ["finanalyst-agent", "--llm-agent-prompt", "比较微软与 Alphabet FY2024–FY2025 的营收。",
                                 "--archived", "--report-format", "html", "--report-format", "excel",
                                 "--report-dir", str(self.directory)]), redirect_stdout(output)):
            main()
        self.sec.assert_not_called()
        create_model.assert_not_called()
        run = json.loads(output.getvalue())
        self.assertEqual((run["status"], run["model_request_count"], run["planning"]["data_mode"]),
                         ("completed", 0, "archived"))
        data = next(item for item in run["report_bundle"]["artifacts"] if item["format"] == "json")
        self.assertEqual(json.loads(Path(data["path"]).read_text(encoding="utf-8"))["data_origin"]["mode"], "archived")
