"""Render a FinancialAnalysis snapshot as a native Excel workbook."""

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, localcontext
from math import isfinite
from pathlib import Path
from sys import float_info
from tempfile import NamedTemporaryFile

from openpyxl import Workbook
from openpyxl.chart import LineChart, Reference
from openpyxl.chart.data_source import AxDataSource, NumData, NumVal, StrData, StrRef, StrVal
from openpyxl.chart.layout import Layout, ManualLayout
from openpyxl.chart.shapes import GraphicalProperties
from openpyxl.drawing.line import LineProperties
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from .analysis import FinancialAnalysis
from .issuers import ALPHABET, resolve_issuer


_STATEMENTS = {
    "income_statement": ("Income Statement", {
        "revenue": "Revenue",
        "cost_of_revenue": "Cost of revenue",
        "gross_profit": "Gross profit",
        "operating_income": "Operating income",
        "net_income": "Net income",
    }),
    "balance_sheet": ("Balance Sheet", {
        "assets": "Total assets",
        "liabilities": "Total liabilities",
        "stockholders_equity": "Stockholders’ equity",
        "current_assets": "Current assets",
        "current_liabilities": "Current liabilities",
        "cash_and_cash_equivalents": "Cash and cash equivalents",
    }),
    "cash_flow": ("Cash Flow", {
        "operating_cash_flow": "Operating cash flow",
        "investing_cash_flow": "Investing cash flow",
        "financing_cash_flow": "Financing cash flow",
        "capital_expenditures": "Cash capex (payment amount)",
    }),
}
_METRIC_LABELS = {
    "revenue_growth": "Revenue growth",
    "net_income_growth": "Net income growth",
    "gross_profit_margin": "Gross margin",
    "operating_margin": "Operating margin",
    "net_profit_margin": "Net profit margin",
    "roe": "Return on equity (ROE)",
    "roa": "Return on assets (ROA)",
    "current_ratio": "Current ratio",
    "debt_ratio": "Debt ratio",
    "asset_turnover": "Asset turnover",
    "free_cash_flow": "Free cash flow (FCF)",
    "operating_cash_flow_to_net_income": "Operating cash flow / net income",
    "capex_intensity": "Capex intensity",
    "revenue_cagr": "Revenue CAGR",
}
_REASONS = {
    "missing_fact": "No SEC fact for this line and period in the supplied analysis.",
    "missing_input": "A required financial input is unavailable.",
    "missing_prior_year": "The preceding full fiscal year is outside the supplied data or missing.",
    "missing_opening_balance": "The required balance at the preceding fiscal year end is unavailable.",
    "missing_closing_balance": "The required balance at the current fiscal year end is unavailable.",
    "zero_denominator": "The denominator is zero.",
    "negative_base": "The prior-year value is negative.",
    "negative_capex": "Cash capex has a negative payment amount.",
    "negative_net_income": "Net income is negative.",
    "insufficient_years": "At least two full fiscal years are required.",
    "incomparable_periods": "The first and last fiscal years are not comparable.",
    "negative_revenue_endpoint": "A revenue endpoint is negative.",
}
_FORMATS = {
    "USD": '"$"#,##0;("$"#,##0);"$"0',
    "fraction": "0.00%;(0.00%);0.00%",
    "multiple": '0.000"×";(0.000"×");0.000"×"',
}
_DATE_FORMAT = "yyyy-mm-dd"
_NAVY = "18304B"
_TEXT = "24374B"
_MUTED = "4A6177"
_STRIPE = PatternFill("solid", fgColor="F1F5F9")
_MISSING = PatternFill("solid", fgColor="FFF1D6")


def export_excel(analysis: FinancialAnalysis, output: str | Path) -> Path:
    """Save an Excel report from a validated analysis. Return the output path."""
    return export_excel_payload(analysis.to_dict(), output, issuer=analysis.issuer)


def export_excel_payload(payload: dict, output: str | Path, *, issuer=None) -> Path:
    """Save an Excel report from the validated, versioned analysis payload."""
    path = Path(output)
    if path.suffix.lower() != ".xlsx":
        raise ValueError("Excel output path must have an .xlsx extension")

    annual = payload["annual_metrics"]
    years = [row["fiscal_year"] for row in annual]
    facts = payload["facts"]
    amounts = {
        (fact["statement"], fact["metric"], fact["fiscal_year"]): fact["value"]
        for fact in facts
    }
    issuer = issuer or resolve_issuer(payload["company"]["ticker"])
    if issuer == ALPHABET:
        for year in years:
            amounts["income_statement", "gross_profit", year] = (
                amounts["income_statement", "revenue", year] - amounts["income_statement", "cost_of_revenue", year]
            )

    book = Workbook()
    summary = book.active
    summary.title = "Summary"
    for statement, (title, labels) in _STATEMENTS.items():
        sheet = book.create_sheet(title)
        if issuer == ALPHABET and statement == "income_statement":
            labels = {**labels, "gross_profit": "Gross profit (revenue less cost)"}
        _write_statement(sheet, statement, labels, annual, amounts)
    _write_metrics(book.create_sheet("Financial Metrics"), payload, years)
    _write_sources(book.create_sheet("Sources"), payload)
    _write_summary(summary, payload, years, amounts, issuer)

    _save_workbook(book, path)
    return path


def _save_workbook(book: Workbook, path: Path) -> None:
    # Stage the ZIP on the same filesystem so a save failure preserves any prior report.
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".xlsx", delete=False) as staged:
        temporary_path = Path(staged.name)
    try:
        book.save(temporary_path)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def _excel_value(value: int | str | None, unit: str) -> int | float | None:
    if value is None:
        return None
    if unit == "USD":
        if abs(value) >= 10**15:
            raise ValueError(f"USD amount exceeds the report's 15-digit Excel precision limit: {value}")
        return value

    decimal = Decimal(value)
    with localcontext(rounding=ROUND_HALF_EVEN):
        number = float(format(decimal, ".15g"))
    if (
        not isfinite(number)
        or abs(number) > 9.99999999999999e307
        or (decimal and abs(number) < float_info.min)
    ):
        raise ValueError(f"Ratio is outside Excel's numeric range: {value}")
    return number


def _prepare(sheet: Worksheet, title: str, subtitle: str, widths: tuple[int, ...]) -> None:
    sheet.sheet_view.showGridLines = False
    for index, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    _banner(sheet, 1, title, len(widths), size=21)
    _note(sheet, 2, subtitle, len(widths))


def _banner(sheet: Worksheet, row: int, title: str, columns: int, *, size: int = 12) -> None:
    sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=columns)
    cell = sheet.cell(row, 1, title)
    cell.fill = PatternFill("solid", fgColor=_NAVY)
    cell.font = Font(name="Calibri", size=size, bold=True, color="FFFFFF")
    cell.alignment = Alignment(vertical="center", indent=1)
    sheet.row_dimensions[row].height = size + 12


def _note(sheet: Worksheet, row: int, text: str, columns: int) -> None:
    sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=columns)
    cell = sheet.cell(row, 1, text)
    cell.font = Font(name="Calibri", size=11, color=_MUTED)
    cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
    sheet.row_dimensions[row].height = 30


def _header(sheet: Worksheet, row: int, labels: tuple) -> None:
    for column, label in enumerate(labels, 1):
        cell = sheet.cell(row, column, label)
        cell.fill = PatternFill("solid", fgColor="DCE7F1")
        cell.font = Font(name="Calibri", size=11, bold=True, color=_NAVY)
        cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
    sheet.row_dimensions[row].height = 24


def _row(sheet: Worksheet, row: int, values: tuple, *, height: int = 21) -> None:
    for column, value in enumerate(values, 1):
        cell = sheet.cell(row, column, value)
        cell.font = Font(name="Calibri", size=11, color=_TEXT)
        cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
        if row % 2:
            cell.fill = _STRIPE
        if isinstance(value, date):
            cell.number_format = _DATE_FORMAT
    sheet.row_dimensions[row].height = height


def _value_row(sheet: Worksheet, row: int, label: str, values: list, unit: str) -> None:
    _row(sheet, row, (label, *(_excel_value(value, unit) for value in values)))
    for column, value in enumerate(values, 2):
        cell = sheet.cell(row, column)
        cell.number_format = _FORMATS[unit]
        if value is None:
            cell.fill = _MISSING


def _year_headers(years: list) -> tuple:
    return tuple(f"FY{year}" for year in years)


def _write_statement(sheet: Worksheet, statement: str, labels: dict, annual: list, amounts: dict) -> None:
    years = [row["fiscal_year"] for row in annual]
    subtitle = "Whole USD · Original SEC facts and 10-K links are listed on Sources."
    if statement == "cash_flow":
        subtitle += " Cash capex is shown as a positive payment."
    _prepare(sheet, sheet.title, subtitle, (39, *(21 for _ in years), 42))
    _header(sheet, 4, ("Reported line item", *_year_headers(years)))
    if statement == "balance_sheet":
        _row(sheet, 5, ("As of", *(date.fromisoformat(row["period_end"]) for row in annual)))
        first_fact_row = 6
    else:
        for row, (label, key) in enumerate((("Period start", "period_start"), ("Period end", "period_end")), 5):
            _row(sheet, row, (label, *(date.fromisoformat(info[key]) for info in annual)))
        first_fact_row = 7
    sheet.freeze_panes = f"A{first_fact_row}"

    missing = []
    for row, (metric, label) in enumerate(labels.items(), first_fact_row):
        values = [amounts.get((statement, metric, year)) for year in years]
        _value_row(sheet, row, label, values, "USD")
        missing.extend(
            (label, f"FY{year}", "missing_fact") for year, value in zip(years, values) if value is None
        )
    _write_missing(sheet, first_fact_row + len(labels) + 1, missing)


def _write_metrics(sheet: Worksheet, payload: dict, years: list) -> None:
    _prepare(sheet, "Financial Metrics", "Annual ratios and cash flow metrics · Methods and missing values below.",
             (39, *(21 for _ in years), 44))
    _header(sheet, 4, ("Annual metric", *_year_headers(years)))
    sheet.freeze_panes = "A5"
    definitions = payload["metric_definitions"]
    missing = []
    annual_metrics = [name for name in definitions if name != "revenue_cagr"]
    for row, metric in enumerate(annual_metrics, 5):
        label = _METRIC_LABELS[metric]
        results = [year["metrics"][metric] for year in payload["annual_metrics"]]
        _value_row(sheet, row, label, [result["value"] for result in results], definitions[metric]["unit"])
        missing.extend(
            (label, f"FY{year}", result["unavailable_reason"])
            for year, result in zip(years, results)
            if result["value"] is None
        )

    cagr_row = 6 + len(annual_metrics)
    cagr = payload["revenue_cagr"]
    _header(sheet, cagr_row, ("Interval metric", "Value", "First fiscal year end", "Last fiscal year end", "Elapsed years"))
    _value_row(sheet, cagr_row + 1, _METRIC_LABELS["revenue_cagr"], [cagr["value"]], definitions["revenue_cagr"]["unit"])
    for column, key in ((3, "first_period_end"), (4, "last_period_end")):
        if cagr[key]:
            cell = sheet.cell(cagr_row + 1, column, date.fromisoformat(cagr[key]))
            cell.number_format = _DATE_FORMAT
    sheet.cell(cagr_row + 1, 5, cagr["years"])
    if cagr["value"] is None:
        missing.append((_METRIC_LABELS["revenue_cagr"], "Interval", cagr["unavailable_reason"]))
    next_row = _write_missing(sheet, cagr_row + 3, missing)

    _banner(sheet, next_row, "Calculation methods", max(5, len(years) + 1))
    _note(sheet, next_row + 1, "Opening balances use the day before period start. Closing balances use period end.",
          max(5, len(years) + 1))
    for row, (metric, definition) in enumerate(definitions.items(), next_row + 2):
        sheet.merge_cells(start_row=row, start_column=2, end_row=row, end_column=max(5, len(years) + 1))
        _row(sheet, row, (_METRIC_LABELS[metric], definition["formula"]), height=34)


def _write_missing(sheet: Worksheet, start: int, missing: list) -> int:
    if not missing:
        return start
    _banner(sheet, start, "Unavailable values", max(sheet.max_column, 4))
    _header(sheet, start + 1, ("Line item", "Period", "Reason code", "Explanation"))
    for row, (label, period, reason) in enumerate(missing, start + 2):
        sheet.merge_cells(start_row=row, start_column=4, end_row=row, end_column=max(5, sheet.max_column))
        _row(sheet, row, (label, period, reason, _REASONS.get(reason, reason)), height=34)
        sheet.cell(row, 3).fill = _MISSING
    return start + len(missing) + 3


def _link(sheet: Worksheet, row: int, column: int, url: str) -> None:
    cell = sheet.cell(row, column)
    cell.hyperlink = url
    cell.font = Font(name="Calibri", size=11, color="125C8B", underline="single")


def _write_sources(sheet: Worksheet, payload: dict) -> None:
    company = payload["company"]
    _prepare(sheet, "SEC Sources", f"{company['ticker']} · CIK {company['cik']} · Consolidated 10-K facts",
             (20, 13, 14, 15, 14, 34, 20, 57, 24, 17))
    for row, (label, key) in enumerate((("SEC Submissions", "submissions_url"), ("SEC Company Facts", "company_facts_url")), 4):
        url = payload["sources"][key]
        sheet.merge_cells(start_row=row, start_column=2, end_row=row, end_column=8)
        _row(sheet, row, (label, url))
        _link(sheet, row, 2, url)
    _header(sheet, 7, ("Statement", "Fiscal year", "Period start", "Period end", "As of date", "Reported line item",
                       "Whole USD", "XBRL tag", "Accession", "Original filing"))
    sheet.freeze_panes = "A8"
    facts = sorted(payload["facts"], key=lambda fact: fact["fiscal_year"])
    for row, fact in enumerate(facts, 8):
        title, labels = _STATEMENTS[fact["statement"]]
        dates = tuple(date.fromisoformat(fact[key]) if key in fact else None
                      for key in ("period_start", "period_end", "as_of_date"))
        _row(sheet, row, (title, f"FY{fact['fiscal_year']}", *dates, labels[fact["metric"]],
                          _excel_value(fact["value"], fact["unit"]), fact["xbrl_tag"], fact["accession"], "SEC 10-K index"),
             height=32)
        sheet.cell(row, 7).number_format = _FORMATS[fact["unit"]]
        _link(sheet, row, 10, fact["filing_index_url"])
    sheet.auto_filter.ref = f"A7:J{sheet.max_row}"


def _write_summary(sheet: Worksheet, payload: dict, years: list, amounts: dict, issuer) -> None:
    columns = max(4, len(years) + 1)
    _prepare(sheet, f"{issuer.name} | Financial Analysis", f"{issuer.ticker} · Complete fiscal years · USD unless stated",
             (36, *(22 for _ in range(columns - 1))))
    _note(sheet, 3, "Excel stores up to 15 significant digits. USD amounts are whole dollars and must fit within 15 digits.",
          columns)
    _note(sheet, 4, "Ratios are rounded to 15 significant digits. JSON export retains full Decimal precision.", columns)
    _note(sheet, 5, "Shaded blanks indicate unavailable values. See the statement or Financial Metrics for reasons.", columns)
    _header(sheet, 7, ("Key figures", *_year_headers(years)))

    for row, (statement, metric) in enumerate((
        ("income_statement", "revenue"), ("income_statement", "net_income"), ("cash_flow", "operating_cash_flow"),
    ), 8):
        _value_row(sheet, row, _STATEMENTS[statement][1][metric],
                   [amounts.get((statement, metric, year)) for year in years], "USD")
    for row, metric in enumerate(("free_cash_flow", "gross_profit_margin", "operating_margin", "net_profit_margin"), 11):
        _value_row(sheet, row, _METRIC_LABELS[metric],
                   [year["metrics"][metric]["value"] for year in payload["annual_metrics"]],
                   payload["metric_definitions"][metric]["unit"])

    if years:
        _add_trend(sheet, "Revenue and net income", (8, 9), "USD billions", "0,,,", "A17", len(years))
        _add_trend(sheet, "Profitability", (12, 13, 14), "Margin", "0%", "A34", len(years))
        _add_trend(sheet, "Operating cash flow and FCF", (10, 11), "USD billions", "0,,,", "A51", len(years))


def _add_trend(sheet: Worksheet, title: str, rows: tuple[int, ...], axis_title: str,
               axis_format: str, anchor: str, years: int, *, period_row: int = 7,
               chart_sheet: Worksheet | None = None) -> None:
    chart = LineChart()
    chart.title = title
    chart.y_axis.title = axis_title
    chart.y_axis.numFmt = axis_format
    values_by_row = {row: [cell.value for cell in sheet[row][1:years + 1]] for row in rows}
    if all(value >= 0 for values in values_by_row.values() for value in values if value is not None):
        chart.y_axis.scaling.min = 0
    chart.width = 17.8
    chart.height = 8.1
    chart.legend.position = "b"
    chart.display_blanks = "gap"
    if chart_sheet is not None:
        chart.y_axis.title = None
        chart.x_axis.axPos = "b"
        for axis in (chart.x_axis, chart.y_axis):
            axis.tickLblPos = "low"
            axis.delete = False
        chart.y_axis.majorGridlines.spPr = GraphicalProperties(ln=LineProperties(solidFill="D7E3EA"))
        chart.layout = Layout(manualLayout=ManualLayout(
            layoutTarget="inner", xMode="edge", yMode="edge", x=0.12, y=0.15, w=0.83, h=0.62,
        ))
        chart.legend.overlay = False
    categories = Reference(sheet, min_col=2, max_col=years + 1, min_row=period_row)
    periods = [cell.value for cell in sheet[period_row][1:years + 1]]
    colors = ("176C83", "315BA1", "A86219", "6E488D", "3C7546", "A13F64", "655119", "5647B5", "214E71")
    for row, color in zip(rows, colors, strict=False):
        chart.add_data(Reference(sheet, min_col=1, max_col=years + 1, min_row=row), from_rows=True, titles_from_data=True)
        series = chart.series[-1]
        series.tx.strRef.strCache = StrData(ptCount=1, pt=[StrVal(idx=0, v=sheet.cell(row, 1).value)])
        series.cat = AxDataSource(strRef=StrRef(
            f=str(categories),
            strCache=StrData(ptCount=years, pt=[StrVal(idx=i, v=value) for i, value in enumerate(periods)]),
        ))
        series.val.numRef.numCache = NumData(
            formatCode="General",
            ptCount=years,
            pt=[NumVal(idx=i, v=value) for i, value in enumerate(values_by_row[row]) if value is not None],
        )
        series.graphicalProperties.line.solidFill = color
        series.graphicalProperties.line.width = 28575
        series.smooth = False
        series.marker.symbol = "circle"
        series.marker.size = 6
        series.marker.graphicalProperties.solidFill = color
        series.marker.graphicalProperties.line.solidFill = color
    (chart_sheet if chart_sheet is not None else sheet).add_chart(chart, anchor)
