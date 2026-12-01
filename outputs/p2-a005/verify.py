"""Verify a captured MSFT analysis payload and workbook against Phase 1."""

import argparse
import json
import sys
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.chart import LineChart


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    directory = parser.parse_args().evidence
    project = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(project))
    sys.path.insert(0, str(project / "tests"))
    from test_analysis import AnalysisTests

    payload = json.loads((directory / "analysis.json").read_text(encoding="utf-8"))
    AnalysisTests().assert_msft_payload(payload)
    print("Phase 1 JSON benchmark matched: 45 facts, 35 calculated results, 5 expected missing results.")

    path = directory / "MSFT_Financial_Analysis.xlsx"
    with ZipFile(path) as archive:
        assert archive.testzip() is None
        assert len([name for name in archive.namelist() if name.startswith("xl/charts/chart")]) == 3
    baseline = load_workbook(project / "outputs/p1-r001/MSFT_Financial_Analysis.xlsx")
    actual = load_workbook(path)
    try:
        assert actual.sheetnames == baseline.sheetnames == [
            "Summary", "Income Statement", "Balance Sheet", "Cash Flow", "Financial Metrics", "Sources",
        ]
        assert [sheet.freeze_panes for sheet in actual] == [None, "A7", "A6", "A7", "A5", "A8"]
        for name in actual.sheetnames:
            assert list(actual[name].values) == list(baseline[name].values), name
            assert [cell.number_format for row in actual[name] for cell in row] == [
                cell.number_format for row in baseline[name] for cell in row
            ], name
        links = [cell.hyperlink.target for row in actual["Sources"] for cell in row if cell.hyperlink]
        assert links == [cell.hyperlink.target for row in baseline["Sources"] for cell in row if cell.hyperlink]
        assert len(links) == 47 and all(link.startswith("https://") for link in links)
        summary = actual["Summary"]
        for chart, rows in zip(summary._charts, ((8, 9), (12, 13, 14), (10, 11)), strict=True):
            assert isinstance(chart, LineChart) and chart.display_blanks == "gap"
            for series, row in zip(chart.series, rows, strict=True):
                assert series.cat.strRef.f == "'Summary'!$B$7:$D$7"
                assert [point.v for point in series.cat.strRef.strCache.pt] == ["FY2024", "FY2025", "FY2026"]
                assert series.val.numRef.f == f"'Summary'!$B${row}:$D${row}"
                assert [point.v for point in series.val.numRef.numCache.pt] == [cell.value for cell in summary[row][1:4]]
    finally:
        actual.close()
        baseline.close()
    print("Excel matched: six sheets, three native charts, 47 source links, formats and freeze panes.")


if __name__ == "__main__":
    main()
