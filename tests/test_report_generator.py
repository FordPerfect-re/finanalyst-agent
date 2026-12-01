import io
import unittest
from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from decimal import ROUND_DOWN, Decimal, localcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.chart import LineChart

from finanalyst_agent import edgar
from finanalyst_agent.__main__ import main
from finanalyst_agent.analysis import analyze_msft, analyze_msft_statements
from finanalyst_agent.report_generator import export_excel
from test_analysis import EXPECTED, MISSING_REASONS, sec_fixtures


class ReportTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.directory / "reports" / "MSFT analysis.xlsx"
        submissions, facts = sec_fixtures()
        self.fetch = self.enterContext(patch.object(edgar, "_fetch_json", side_effect=[
            submissions, {"facts": {"us-gaap": facts}},
        ]))

    def _offline_export(self):
        analysis = analyze_msft("Test contact")
        self.fetch.reset_mock()
        with localcontext(prec=3, rounding=ROUND_DOWN):
            export_excel(analysis, self.path)
        self.fetch.assert_not_called()
        return analysis, self._open_report()

    def _open_report(self):
        book = load_workbook(self.path)
        self.addCleanup(book.close)
        return book

    def _run_cli(self, *options):
        stdout, stderr = io.StringIO(), io.StringIO()
        status = 0
        with patch("sys.argv", ["finanalyst-agent", *options]), redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                main()
            except SystemExit as error:
                status = error.code
        return status, stdout.getvalue(), stderr.getvalue()

    def test_exports_statements_and_all_sec_fact_provenance(self):
        analysis, book = self._offline_export()
        self.assertEqual(book.sheetnames, [
            "Summary", "Income Statement", "Balance Sheet", "Cash Flow", "Financial Metrics", "Sources",
        ])
        self.assertEqual([sheet.freeze_panes for sheet in book], [None, "A7", "A6", "A7", "A5", "A8"])
        source = book["Sources"]
        self.assertIn("0000789019", source["A2"].value)
        self.assertEqual(source["B4"].hyperlink.target, edgar.SUBMISSIONS_URL)
        self.assertEqual(source["B5"].hyperlink.target, edgar.COMPANY_FACTS_URL)
        actual_facts = Counter()
        for row in source.iter_rows(min_row=8):
            statement, year, start, end, as_of, _, value, tag, accession, filing = row
            self.assertEqual(value.data_type, "n")
            self.assertIn("$", value.number_format)
            self.assertEqual(accession.data_type, "s")
            period = tuple(cell.value.date().isoformat() if cell.value else None for cell in (start, end, as_of))
            actual_facts[statement.value, year.value, period, value.value, tag.value, accession.value,
                         filing.hyperlink.target] += 1
        sheets = {"income_statement": "Income Statement", "balance_sheet": "Balance Sheet", "cash_flow": "Cash Flow"}
        expected_facts = Counter(
            (sheets[fact["statement"]], f'FY{fact["fiscal_year"]}',
             tuple(fact.get(key) for key in ("period_start", "period_end", "as_of_date")),
             fact["value"], fact["xbrl_tag"], fact["accession"], fact["filing_index_url"])
            for fact in analysis.to_dict()["facts"]
        )
        self.assertEqual(len(actual_facts), 45)
        self.assertEqual(actual_facts, expected_facts)
        for title, rows in (("Income Statement", analysis.statements.income_statement),
                            ("Balance Sheet", analysis.statements.balance_sheet),
                            ("Cash Flow", analysis.statements.cash_flow)):
            with self.subTest(sheet=title):
                sheet = book[title]
                balance_sheet = title == "Balance Sheet"
                row_start = 6 if balance_sheet else 7
                for column, row in enumerate(sorted(rows), 2):
                    *period, values, _ = row
                    for offset, day in enumerate(period):
                        self.assertEqual(sheet.cell(5 + offset, column).value.date(), date.fromisoformat(day))
                    for index, value in enumerate(values.values(), row_start):
                        self.assertEqual(sheet.cell(index, column).value, value)
                        self.assertEqual(sheet.cell(index, column).data_type, "n")

    def test_metrics_keep_numeric_types_missing_reasons_and_calculation_methods(self):
        analysis, book = self._offline_export()
        sheet = book["Financial Metrics"]
        payload = analysis.to_dict()
        for column, (year, expected) in enumerate(EXPECTED.items(), 2):
            self.assertEqual(sheet.cell(4, column).value, f"FY{year}")
            for row, benchmark in enumerate(expected, 5):
                with self.subTest(year=year, row=row):
                    cell = sheet.cell(row, column)
                    if benchmark is None:
                        self.assertIsNone(cell.value)
                        self.assertEqual(cell.fill.fgColor.rgb[-6:], "FFF1D6")
                    elif isinstance(benchmark, int):
                        self.assertEqual(cell.value, benchmark)
                        self.assertIn("$", cell.number_format)
                    else:
                        self.assertEqual(cell.data_type, "n")
                        self.assertAlmostEqual(cell.value, float(benchmark), places=8)
                        self.assertIn("×" if row in (12, 14, 16) else "%", cell.number_format)

        revenue_growth = payload["annual_metrics"][1]["metrics"]["revenue_growth"]["value"]
        self.assertEqual(Decimal(str(sheet["C5"].value)), Decimal(format(Decimal(revenue_growth), ".15g")))
        self.assertAlmostEqual(sheet["B20"].value, 0.16351656, places=8)
        self.assertIn("%", sheet["B20"].number_format)
        self.assertEqual((sheet["C20"].value.date(), sheet["D20"].value.date(), sheet["E20"].value),
                         (date(2024, 6, 30), date(2026, 6, 30), 2))
        reasons = [(column_b, column_c) for _, column_b, column_c, *_ in sheet.values if column_b == "FY2024"]
        self.assertEqual(reasons[1:], [("FY2024", reason) for reason in MISSING_REASONS.values()])
        for definition in payload["metric_definitions"].values():
            self.assertIn(definition["formula"], {row[1] for row in sheet.values})

    def test_native_excel_charts_track_the_correct_periods_and_values(self):
        _, book = self._offline_export()
        summary = book["Summary"]
        with ZipFile(self.path) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(len([name for name in archive.namelist() if name.startswith("xl/charts/chart")]), 3)
        charts = summary._charts
        self.assertEqual(len(charts), 3)
        for chart, rows in zip(charts, ((8, 9), (12, 13, 14), (10, 11)), strict=True):
            self.assertIsInstance(chart, LineChart)
            self.assertEqual(chart.display_blanks, "gap")
            for series, row in zip(chart.series, rows, strict=True):
                self.assertEqual(series.tx.strRef.strCache.pt[0].v, summary.cell(row, 1).value)
                self.assertEqual(series.cat.strRef.f, "'Summary'!$B$7:$D$7")
                self.assertEqual([point.v for point in series.cat.strRef.strCache.pt], ["FY2024", "FY2025", "FY2026"])
                self.assertEqual(series.val.numRef.f, f"'Summary'!$B${row}:$D${row}")
                self.assertEqual([point.v for point in series.val.numRef.numCache.pt],
                                 [cell.value for cell in summary[row][1:4]])

    def test_offline_inputs_keep_real_zero_and_explain_missing_statement_values(self):
        statements = analyze_msft("Test contact").statements
        start, end, values, accession = statements.cash_flow[-1]
        offline = edgar.AnnualStatements(
            statements.income_statement, [], [(start, end, {**values, "operating_cash_flow": 0, "capital_expenditures": 0}, accession)],
        )
        replay = analyze_msft_statements(offline)
        export_excel(replay, self.path)
        book = self._open_report()
        cash = book["Cash Flow"]
        fiscal_years = [result.period_end.isoformat() for result in replay.metrics.annual]
        column = fiscal_years.index(end) + 2
        self.assertEqual(cash.cell(7, column).value, 0)
        self.assertEqual(book["Financial Metrics"].cell(15, column).value, 0)
        self.assertIsNone(book["Balance Sheet"]["B6"].value)
        self.assertIn("missing_fact", {row[2] for row in book["Balance Sheet"].values})
        fcf = book["Summary"]._charts[2].series[1].val.numRef.numCache
        self.assertEqual([(point.idx, point.v) for point in fcf.pt], [(column - 2, 0)])

    def test_refuses_inexact_usd_and_preserves_previous_report_on_save_error(self):
        analysis = analyze_msft("Test contact")
        start, end, values, accession = analysis.statements.income_statement[0]
        analysis.statements.income_statement[0] = (start, end, {**values, "revenue": 10**15 + 1}, accession)
        with self.assertRaisesRegex(ValueError, "15-digit Excel precision limit"):
            export_excel(analysis, self.path)
        self.assertFalse(self.path.exists())
        analysis.statements.income_statement[0] = (start, end, values, accession)
        export_excel(analysis, self.path)
        previous = self.path.read_bytes()
        with patch("openpyxl.Workbook.save", side_effect=OSError("write failed")):
            with self.assertRaisesRegex(OSError, "write failed"):
                export_excel(analysis, self.path)
        self.assertEqual(self.path.read_bytes(), previous)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_cli_fetches_two_sec_endpoints_and_writes_requested_path(self):
        contact = "Test contact"
        self.assertEqual(self._run_cli("--export-excel", "--sec-user-agent", contact, "--output", str(self.path)),
                         (0, f"{self.path}\n", ""))
        self.assertEqual([call.args for call in self.fetch.call_args_list], [
            (edgar.SUBMISSIONS_URL, contact), (edgar.COMPANY_FACTS_URL, contact),
        ])
        self.assertEqual(self._open_report()["Summary"]["D8"].value, 331_839_000_000)

    def test_cli_validates_arguments_and_reports_fetch_failure(self):
        for options, message in (
            (("--export-excel",), "requires --sec-user-agent"),
            (("--output", str(self.path)), "requires --export-excel"),
            (("--export-excel", "--sec-user-agent", "Test contact", "--output", "invalid.csv"), ".xlsx extension"),
            (("--export-excel", "--analyze"), "not allowed with argument"),
        ):
            with self.subTest(options=options):
                status, stdout, stderr = self._run_cli(*options)
                self.assertEqual((status, stdout), (2, ""))
                self.assertIn(message, stderr)
        self.fetch.assert_not_called()
        self.fetch.side_effect = TimeoutError("SEC timed out")
        status, stdout, stderr = self._run_cli("--export-excel", "--sec-user-agent", "Test contact", "--output", str(self.path))
        self.assertEqual((status, stdout), (1, ""))
        self.assertIn("SEC timed out", stderr)
        self.assertFalse(self.path.exists())
