"""Render a static comparison chart from a saved E006 summary."""

import argparse
from html import escape
from pathlib import Path

from benchmark.evaluate import read_json
from finanalyst_agent.agent_harness import HARNESSES


def chart(summary):
    colors = ("#637894", "#3969a9", "#226f5b", "#8d4c85")
    v1 = summary["v1_live"]
    v2 = {harness: results["overall"]["common"] for harness, results in summary["v2_live"].items()}
    panels = (
        ("v1 真实矩阵通过率", v1, lambda row: row["pass_rate"], 1, lambda row: f'{row["passed"]}/{row["runs"]}'),
        ("v2 共同结果通过率", v2, lambda row: row["pass_rate"], 1, lambda row: f'{row["passed"]}/{row["runs"]}'),
        ("v1 p95（秒）", v1, lambda row: row["elapsed_seconds"]["p95_nearest_rank"], None, None),
        ("v2 p95（秒）", v2, lambda row: row["elapsed_seconds"]["p95_nearest_rank"], None, None),
        ("v1 真实请求量（Token）", v1, lambda row: row["reported_usage_sum"]["total_tokens"], None, None),
        ("v2 真实请求量（Token）", v2, lambda row: row["reported_usage_sum"]["total_tokens"], None, None),
    )
    shapes = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 706" role="img" aria-labelledby="title">',
              '<title id="title">FinAnalyst Agent 四架构真实模型评测</title>',
              '<rect width="1000" height="706" fill="#f5f7fa"/>',
              '<g font-family="system-ui, sans-serif" fill="#172a42">']

    def label(x, y, value, size=14):
        shapes.append(f'<text x="{x}" y="{y}" font-size="{size}">{escape(value)}</text>')

    label(28, 45, "四种 Harness 的真实模型对照", 27)
    label(29, 72, "同一固定 SEC 数据。v1 每架构 7 项，v2 每架构 16 项。", 15)
    for index, (title, data, measure, maximum, format_value) in enumerate(panels):
        x, y = 24 + index % 2 * 486, 94 + index // 2 * 189
        shapes.append(f'<rect x="{x}" y="{y}" width="466" height="173" rx="10" fill="white"/>')
        label(x + 16, y + 29, title, 18)
        values = [measure(data[harness]) for harness in HARNESSES]
        scale = maximum or max(values) or 1
        for row_number, (harness, value, color) in enumerate(zip(HARNESSES, values, colors)):
            top = y + 44 + row_number * 28
            label(x + 16, top + 13, harness)
            shapes.append(f'<rect x="{x + 126}" y="{top}" width="220" height="15" rx="3" fill="#e8edf2"/>')
            shapes.append(f'<rect x="{x + 126}" y="{top}" width="{220 * value / scale:.3f}" height="15" rx="3" fill="{color}"/>')
            display = format_value(data[harness]) if format_value else (
                f"{value:,.0f}" if isinstance(value, int) else f"{value:.3f}")
            label(x + 359, top + 13, display)
    label(29, 682, "Token 按服务端上报求和。时延含模型网络往返，各面板独立刻度。", 14)
    return "\n".join([*shapes, "</g>", "</svg>", ""])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    (args.directory / "comparison.svg").write_text(chart(read_json(args.directory / "summary.json")), encoding="utf-8")


if __name__ == "__main__":
    main()
