"""Reproduce and reconcile report examples from the accepted P4-E002 SEC evidence."""

import argparse
import json
from dataclasses import asdict
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook

from finanalyst_agent.issuers import ALPHABET, MSFT
from finanalyst_agent.research import run_research
from finanalyst_agent.research_report import COMPARISON_METRICS
from finanalyst_agent.run_trace import persist_run


ARCHIVE = Path(__file__).resolve().parents[1] / "p4-e002/real-sec-capture/msft-alphabet-fy2025"
CASES = {
    "microsoft": "生成微软 FY2024–FY2026 的 HTML 研究报告和 Excel。",
    "microsoft-alphabet": "生成微软与 Alphabet FY2024–FY2025 的同业比较 HTML 研究报告和 Excel。",
}
MARGIN_SERIES = {"营业": "operating_margin", "毛利": "gross_profit_margin", "净利": "net_profit_margin"}


class Markers(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values = {}

    def handle_starttag(self, tag, attrs):
        if tag == "circle":
            point = dict(attrs)
            key = point["data-series"], int(point["data-year"]), point["data-metric"]
            assert key not in self.values
            self.values[key] = Decimal(point["data-value"])


def verify(folder, snapshots):
    data = json.loads((folder / "report-data.json").read_text(encoding="utf-8"))
    assert data["coverage"]["status"] == "complete"
    chart_metrics = {metric for chart in data["charts"] for metric in chart["metrics"]}
    points, expected_rows = {}, {}
    checked = {"sec_facts": 0, "report_values": 0, "chart_points_per_format": 0, "workbook_comparison_values": 0}
    for company in data["companies"]:
        ticker = company["ticker"]
        source = snapshots[ticker]
        annual = {row["fiscal_year"]: row for row in source["annual_metrics"]}
        facts = {(fact["fiscal_year"], fact["metric"]): fact for fact in source["facts"]}
        for fact in company["facts"]:
            assert fact == facts[fact["fiscal_year"], fact["metric"]]
            checked["sec_facts"] += 1
        for period in company["periods"]:
            year = period["fiscal_year"]
            expected_rows[ticker, year] = period
            assert (period["period_start"], period["period_end"]) == (annual[year]["period_start"], annual[year]["period_end"])
            for metric, point in period["metrics"].items():
                if metric in annual[year]["metrics"]:
                    expected = annual[year]["metrics"][metric]
                    assert (point["value"], point["missing_reason"]) == (expected["value"], expected["unavailable_reason"])
                elif metric == "gross_profit" and ticker == "GOOGL":
                    assert point["value"] == facts[year, "revenue"]["value"] - facts[year, "cost_of_revenue"]["value"]
                else:
                    assert point["value"] == facts[year, metric]["value"]
                if metric in chart_metrics and point["value"] is not None:
                    points[ticker, year, metric] = Decimal(point["value"])
                checked["report_values"] += 1
    parser = Markers()
    parser.feed((folder / "research-report.html").read_text(encoding="utf-8"))
    assert parser.values == points
    book_path = folder / "financial-comparison.xlsx"
    with ZipFile(book_path) as archive:
        assert archive.testzip() is None
    book = load_workbook(book_path)
    try:
        for row in book["Comparison"].iter_rows(min_row=6, values_only=True):
            year, ticker, start, end, *amounts = row
            period = expected_rows[ticker, year]
            assert (start.date().isoformat(), end.date().isoformat()) == (period["period_start"], period["period_end"])
            for metric, exported in zip(COMPARISON_METRICS, amounts, strict=True):
                exact = period["metrics"][metric]["value"]
                check_excel_value(exported, exact, data["metrics"][metric]["unit"])
                checked["workbook_comparison_values"] += 1
        for row in book["Sources"].iter_rows(min_row=6):
            ticker, year, _, _, _, _, metric, amount, tag, accession, link = row
            fact = next(item for item in snapshots[ticker.value]["facts"]
                        if (item["fiscal_year"], item["metric"]) == (year.value, metric.value))
            assert (amount.value, tag.value, accession.value, link.hyperlink.target) == (
                fact["value"], fact["xbrl_tag"], fact["accession"], fact["filing_index_url"],
            )
        chart_specs = {chart["title"]: chart for chart in data["charts"]}
        assert len(book["Trends"]._charts) == len(chart_specs)
        found = set()
        for chart in book["Trends"]._charts:
            spec = chart_specs[chart.title.tx.rich.p[0].r[0].t]
            for series in chart.series:
                assert series.val.numRef.f.startswith("'Chart Data'!")
                ticker, _, label = series.tx.strRef.strCache.pt[0].v.partition(" ")
                metric = MARGIN_SERIES[label] if label else spec["metrics"][0]
                years = [int(year.v[2:]) for year in series.cat.strRef.strCache.pt]
                for value in series.val.numRef.numCache.pt:
                    key = ticker, years[value.idx], metric
                    check_excel_value(value.v, points[key], spec["unit"])
                    found.add(key)
        assert found == points.keys()
        checked["chart_points_per_format"] = len(found)
    finally:
        book.close()
    return checked


def check_excel_value(exported, exact, unit):
    if exact is None or unit == "USD":
        assert exported == exact
    else:
        assert abs(Decimal(str(exported)) - Decimal(exact)) < Decimal("1e-14")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output_root", type=Path, help="An unused directory for regenerated examples.")
    args = parser.parse_args()
    destination = args.output_root.resolve()
    destination.mkdir(parents=True)
    snapshots = {
        issuer.ticker: json.loads((ARCHIVE / f"{issuer.ticker}-analysis.json").read_text(encoding="utf-8"))
        for issuer in (MSFT, ALPHABET)
    }

    verification = {}
    for case, prompt in CASES.items():
        directory = destination / case
        result = run_research(prompt, archived=True, report_root=directory)
        assert result.status == "completed" and result.run.model_request_count == 0
        assert len(result.bundle.artifacts) == 3 and not result.bundle.missing_formats
        report = directory / "report"
        result.bundle.artifacts[0].path.parent.rename(report)
        files = persist_run(result.run, directory / "runs", registered_tools=result.registered_tools,
                            sec_user_agent="")
        counts = verify(report, snapshots)
        verification[case] = {
            "prompt": prompt, "research_status": result.status, "requested_and_delivered": asdict(result.run.coverage),
            "source": str(ARCHIVE.relative_to(ARCHIVE.parents[2])),
            "verification": asdict(result.run.verification), "model_requests": result.run.model_request_count,
            "trace": str(files.trace.relative_to(destination)), "checks": counts,
        }
        print(case, counts, flush=True)
    (destination / "verification.json").write_text(json.dumps(verification, ensure_ascii=False, indent=2) + "\n",
                                                   encoding="utf-8")


if __name__ == "__main__":
    main()
