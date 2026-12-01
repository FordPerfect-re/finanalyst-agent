"""Native Excel comparison and chart sheets backed by verified report data."""

from datetime import date
from pathlib import Path

from openpyxl import Workbook
from openpyxl.utils import get_column_letter

from .report_generator import (
    _FORMATS, _MISSING, _add_trend, _excel_value, _header, _link, _note, _prepare, _row, _save_workbook,
    _value_row, _year_headers,
)
from .research_report import CHARTS, COMPARISON_METRICS, missing_label


_CHART_LABELS = {
    "operating_margin": "营业", "net_profit_margin": "净利", "gross_profit_margin": "毛利",
}


def write_excel(data: dict, path: Path) -> None:
    book = Workbook()
    book.active.title = "Comparison"
    _write_comparison(book.active, data)
    _write_charts(book, data)
    _write_metrics(book.create_sheet("Financial Metrics"), data)
    _write_sources(book.create_sheet("Sources"), data)
    _write_scope(book.create_sheet("Coverage"), data)
    _save_workbook(book, path)


def _date(text):
    return date.fromisoformat(text)


def _periods(data):
    for year in data["fiscal_years"]:
        for company in data["companies"]:
            period = next((item for item in company["periods"] if item["fiscal_year"] == year), None)
            yield company["ticker"], year, period


def _number_cell(sheet, row, column, unit, missing):
    cell = sheet.cell(row, column)
    cell.number_format = _FORMATS[unit]
    if missing:
        cell.fill = _MISSING


def _write_comparison(sheet, data):
    metrics = data["metrics"]
    widths = (12, 12, 16, 16, *(19 for _ in COMPARISON_METRICS))
    title = " / ".join(company["ticker"] for company in data["companies"])
    _prepare(sheet, f"{title} | 财务比较",
             "金额为整美元 USD。FY 为公司披露财年，按该公司实际起止日期列示。", widths)
    if "data_origin" in data:
        _note(sheet, 4, data["data_origin"]["label"], len(widths))
    _note(sheet, 3, "缺失数据保留为空。请查看 Financial Metrics 的原因及 Coverage 的任务覆盖。", len(widths))
    _header(sheet, 5, ("财年", "公司", "财年开始", "财年结束", *(metrics[key]["label"] for key in COMPARISON_METRICS)))
    for row, (ticker, year, period) in enumerate(_periods(data), 6):
        dates = (_date(period["period_start"]), _date(period["period_end"])) if period else (None, None)
        values = [period["metrics"][metric]["value"] if period else None for metric in COMPARISON_METRICS]
        units = [metrics[metric]["unit"] for metric in COMPARISON_METRICS]
        _row(sheet, row, (year, ticker, *dates, *(_excel_value(value, unit) for value, unit in zip(values, units, strict=True))))
        for column, (value, unit) in enumerate(zip(values, units, strict=True), 5):
            _number_cell(sheet, row, column, unit, value is None)
    sheet.freeze_panes = "A6"
    sheet.auto_filter.ref = f"A5:{get_column_letter(len(widths))}{sheet.max_row}"


def _write_charts(book, data):
    charts = book.create_sheet("Trends")
    chart_data = book.create_sheet("Chart Data")
    years = data["fiscal_years"]
    _prepare(charts, "财务趋势", "缺失值留空。金额坐标按十亿美元显示。FY 表示各公司独立披露财年。", (13,) * 17)
    _prepare(chart_data, "图表数据", "与 Comparison 使用同一核验快照。金额为整美元 USD。", (31, *(19 for _ in years)))
    if any(not company["periods"] for company in data["companies"]):
        _note(charts, 3, "只绘制已核验公司。未取得数据的公司见 Coverage。", 17)
    current = 5
    for index, (_, title, unit, metrics) in enumerate(CHARTS):
        header = current
        _header(chart_data, header, (title, *_year_headers(years)))
        current += 1
        for company in data["companies"]:
            periods = {period["fiscal_year"]: period["metrics"] for period in company["periods"]}
            for metric in metrics:
                values = [periods[year][metric]["value"] if year in periods else None for year in years]
                if not any(value is not None for value in values):
                    continue
                series = company["ticker"] if len(metrics) == 1 else f'{company["ticker"]} {_CHART_LABELS[metric]}'
                _value_row(chart_data, current, series, values, unit)
                current += 1
        column = "A" if index % 2 == 0 else "J"
        anchor_row = 5 + index // 2 * 19
        if current == header + 1:
            _row(charts, anchor_row, (f"{title} · 所选财年缺少可绘制数据",))
        else:
            axis_title, axis_format = ("%", "0%") if unit == "fraction" else ("USD 十亿美元", "0,,,")
            _add_trend(chart_data, title, tuple(range(header + 1, current)), axis_title, axis_format,
                       f"{column}{anchor_row}", len(years), period_row=header, chart_sheet=charts)
        current += 2


def _write_metrics(sheet, data):
    _prepare(sheet, "详细财务指标",
             "全部金额为整美元 USD。比例保留 Excel 可存的 15 位有效数字。完整精度见 JSON。",
             (11, 11, 24, 19, 14, 36, 53, 64))
    _header(sheet, 5, ("公司", "财年", "指标", "数值", "单位", "缺失原因", "SEC 申报编号", "计算口径"))
    row = 6
    for company in data["companies"]:
        for period in company["periods"]:
            year = period["fiscal_year"]
            for metric, point in period["metrics"].items():
                reason = missing_label(metric, year, point["missing_reason"]) if point["missing_reason"] else None
                unit = data["metrics"][metric]["unit"]
                _row(sheet, row, (company["ticker"], year, data["metrics"][metric]["label"],
                                  _excel_value(point["value"], unit), unit, reason, " · ".join(point["accessions"]),
                                  company["methodology"].get(metric, "SEC 10-K")), height=32)
                _number_cell(sheet, row, 4, unit, point["value"] is None)
                row += 1
    sheet.freeze_panes = "A6"
    sheet.auto_filter.ref = f"A5:H{sheet.max_row}"


def _write_sources(sheet, data):
    _prepare(sheet, "SEC 10-K 原始事实",
             "保留各公司独立的 XBRL 标签及 10-K 链接。为同比或期初余额引用的前期财年标为计算上下文。",
             (12, 11, 18, 15, 15, 15, 27, 24, 58, 28, 22))
    _header(sheet, 5, ("公司", "财年", "用途", "起始日期", "结束日期", "时点", "指标", "金额 · USD",
                       "原始 XBRL 标签", "申报编号", "SEC 10-K"))
    row = 6
    for company in data["companies"]:
        filings = {item["accession"]: item for item in company["filings"]}
        for fact in company["facts"]:
            dates = tuple(_date(fact[key]) if key in fact else None for key in ("period_start", "period_end", "as_of_date"))
            accession = fact["accession"]
            use = "计算上下文" if filings[accession]["context_only"] else "展示财年"
            _row(sheet, row, (company["ticker"], fact["fiscal_year"], use, *dates, fact["metric"],
                              _excel_value(fact["value"], "USD"), fact["xbrl_tag"], accession, "打开 SEC 10-K"), height=28)
            _number_cell(sheet, row, 8, "USD", False)
            _link(sheet, row, 11, fact["filing_index_url"])
            row += 1
    sheet.freeze_panes = "A6"
    sheet.auto_filter.ref = f"A5:K{sheet.max_row}"


def _write_scope(sheet, data):
    _prepare(sheet, "覆盖与比较限制", f'研究结果 · {data["coverage"]["status"]}', (13, 15, 27, 65))
    for row, limit in enumerate(data["comparison_limits"], 3):
        _note(sheet, row, limit, 4)
    _header(sheet, 7, ("公司", "状态", "已验证财年", "缺失原因或未满足要求"))
    row = 8
    for company in data["companies"]:
        coverage = company["coverage"]
        years = "、".join(f'FY{period["fiscal_year"]}' for period in company["periods"])
        issues = (*coverage["unmet"], *coverage["unavailable"])
        for index, issue in enumerate(issues or ("",)):
            labels = (company["ticker"], coverage["status"], years) if index == 0 else (None, None, None)
            _row(sheet, row, (*labels, issue))
            row += 1
    if data["observations"]:
        _header(sheet, row + 1, ("类型", "公司", "财年", "研究结论"))
        for index, item in enumerate(data["observations"], row + 2):
            span = f'FY{item["fiscal_year"]}' if "fiscal_year" in item else f'FY{item["from_year"]} 至 FY{item["to_year"]}'
            label = {"trend": "趋势", "arithmetic": "算术关系", "peer_spread": "同业比较"}[item["kind"]]
            _row(sheet, index, (label, item.get("ticker"), span, item["text"]), height=45)
