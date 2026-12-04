"""Self-contained, offline HTML presentation for a research bundle."""

from decimal import Decimal
from html import escape
from math import ceil, floor, log10

from .research_report import CHARTS, COMPARISON_METRICS, HIGHLIGHTS, display_value, missing_label


_STYLE = """
:root{color-scheme:light;--ink:#172d43;--muted:#4f657a;--line:#dce5ec;--paper:#f1f5f7;--accent:#086d73}
*{box-sizing:border-box} body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.55 system-ui,-apple-system,sans-serif}
main,.frame{width:min(1184px,calc(100% - 40px));margin:auto}
header{background:#142c43;border-top:6px solid #59c1b6;color:white;padding:28px 0 34px}
h1{font-size:clamp(26px,5vw,45px);line-height:1.12;margin:9px 0 14px;letter-spacing:-.028em}
h2{font-size:23px;margin:0 0 12px} h3{font-size:17px;margin:0 0 8px}
p{margin:0 0 12px} header p{color:#d9e5ed;margin:0}
nav{margin:0 0 18px;display:flex;flex-wrap:wrap;gap:8px 25px;padding:12px 0;border-bottom:1px solid var(--line)}
a{color:#05636c;text-underline-offset:3px} nav a{font-weight:650}
section{background:white;border:1px solid var(--line);border-radius:12px;padding:20px;margin:0 0 18px}
.eyebrow,.status{font-size:13px;font-weight:700;letter-spacing:.035em}
.eyebrow{color:#9fe0d8}.status{border-radius:6px;background:#e1f4ef;color:#085644;padding:3px 8px;display:inline-block}
.warn{background:#fff2dc;color:#794600}.muted,small{color:var(--muted)}
.company-grid,.charts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}
.company-grid:has(> :only-child){grid-template-columns:1fr}
.card,figure{background:#f8fafb;border:1px solid var(--line);border-radius:8px;padding:13px;margin:0;min-width:0}
.card .status{margin-left:10px} .card dl{margin:11px 0 0;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.card dt{font-size:13px;color:var(--muted)} .card dd{margin:2px 0 0;font-size:clamp(16px,2.2vw,25px);font-weight:700}
dd,td,.axis,.data{font-variant-numeric:tabular-nums}
.tablebox{overflow:auto;border:1px solid var(--line);border-radius:7px;margin:10px 0}
#metrics .tablebox{margin-bottom:16px}
table{border-collapse:collapse;width:100%;white-space:nowrap} th,td{padding:7px 10px;border-bottom:1px solid var(--line);text-align:left}
tbody tr:last-child>*{border-bottom:0} thead th{background:#e7eef3;color:#253f54} tr:nth-child(even) td,tr:nth-child(even) tbody th{background:#f8fafb}
td.data{text-align:right} td.missing{color:#76511e;background:#fffbf1}
figure h3{margin-bottom:0} svg{width:100%;height:auto;display:block}
.legend{display:flex;flex-wrap:wrap;gap:3px 12px;font-size:12px;margin-top:5px}
.legend i{display:inline-block;width:14px;height:3px;margin-right:5px;vertical-align:middle;background:var(--series)}
.legend .dash{background:repeating-linear-gradient(90deg,var(--series) 0 5px,transparent 5px 8px)}
.legend .dot{background:repeating-linear-gradient(90deg,var(--series) 0 2px,transparent 2px 5px)}
.axis{font:11px system-ui,sans-serif;fill:#4f657a}
li{margin:5px 0} ul{padding-left:21px;margin:0 0 8px} details{margin:12px 0 0} summary{cursor:pointer;font-weight:650}
footer{color:var(--muted);margin-bottom:20px} .method{max-width:70ch;white-space:normal}
@media(max-width:740px){main,.frame{width:calc(100% - 20px)}section{padding:13px}.company-grid,.charts{grid-template-columns:1fr}}
@media print{body,header{background:white;color:var(--ink)}header p,.eyebrow{color:var(--ink)}nav{display:none}section,figure{break-inside:avoid} main,.frame{width:100%}}
"""
_STATUS = {"complete": "已完成", "partial": "部分完成", "incomplete": "未完成"}
_ISSUER_COLORS = ("#087b80", "#3656a0", "#9f5021", "#7854a0", "#31643b", "#a23960",
                  "#3e6d86", "#766321", "#76443a", "#516d28", "#404e67", "#925233")
_MARGIN_COLORS = ("#0a7777", "#4258a6", "#9e581b")
_DASHES = ("", "7 4", "2 4", "9 3 2 3", "12 5", "5 2", "3 2 9 2", "8 6", "1 3",
           "6 2 1 2", "11 2 3 2", "3 6")


def _table(headers, rows):
    return ('<div class="tablebox" tabindex="0"><table><thead><tr>' +
            "".join(f'<th scope="col">{escape(label)}</th>' for label in headers) +
            '</tr></thead><tbody>' + "".join(f"<tr>{row}</tr>" for row in rows) + '</tbody></table></div>')


def _status(status):
    return f'<span class="status{" warn" if status != "complete" else ""}">{_STATUS.get(status, "未完成")}</span>'


def _text_cells(*values):
    return "".join(f"<td>{escape(str(value))}</td>" for value in values)


def _point(metric, point, year, unit):
    value = point["value"]
    if value is None:
        reason = escape(missing_label(metric, year, point["missing_reason"]))
        return f'<td class="data missing" data-metric="{metric}" title="{reason}" aria-label="{reason}">—</td>'
    return (f'<td class="data" data-metric="{metric}" data-value="{value}" data-unit="{unit}">'
            f'{display_value(value, unit)}</td>')


def _summary_cards(data):
    cards = []
    for company in data["companies"]:
        status = _status(company["coverage"]["status"])
        card = f'<article class="card"><h3>{escape(company["name"])}{status}</h3>'
        if not company["periods"]:
            cards.append(card + '<p>本次未取得已核验财务数据。</p></article>')
            continue
        latest = company["periods"][-1]
        card += (f'<small>最新展示 FY{latest["fiscal_year"]} · {latest["period_start"]} 至 {latest["period_end"]}</small><dl>')
        for metric in HIGHLIGHTS:
            label, unit = (data["metrics"][metric][key] for key in ("label", "unit"))
            suffix = " · 十亿美元" if unit == "USD" else ""
            value = latest["metrics"][metric]["value"]
            card += f"<div><dt>{label}{suffix}</dt><dd>{display_value(value, unit)}</dd></div>"
        cards.append(card + "</dl></article>")
    return '<div class="company-grid">' + "".join(cards) + "</div>"


def _matrix(data, selected):
    rows = []
    for year in data["fiscal_years"]:
        for company in data["companies"]:
            period = next((item for item in company["periods"] if item["fiscal_year"] == year), None)
            actual = f'{period["period_start"]} 至 {period["period_end"]}' if period else "未取得已核验财年"
            row = _text_cells(f"FY{year}", company["ticker"], actual)
            for metric in selected:
                point = (period["metrics"][metric] if period else
                         {"value": None, "missing_reason": "fiscal_year_unavailable"})
                row += _point(metric, point, year, data["metrics"][metric]["unit"])
            rows.append(row)
    return _table(("财年", "公司", "实际财务期间", *(data["metrics"][key]["label"] for key in selected)), rows)


def _nice_axis(all_values):
    bottom, top = min(0, min(all_values)), max(0, max(all_values))
    if bottom == top:
        return 0, 4, 1
    step = (top - bottom) / 4
    magnitude = 10 ** floor(log10(step))
    step = next(factor * magnitude for factor in (1, 2, 2.5, 5, 10) if factor * magnitude >= step)
    return floor(bottom / step) * step, ceil(top / step) * step, step


def _chart(data, spec):
    chart_id, title, unit, metrics = spec
    years = data["fiscal_years"]
    axis_multiplier = 100 if unit == "fraction" else 1e-9
    unit_label = "%" if unit == "fraction" else "十亿美元"
    series = []
    for index, company in enumerate(data["companies"]):
        periods = {period["fiscal_year"]: period["metrics"] for period in company["periods"]}
        for metric_index, metric in enumerate(metrics):
            values = [periods[year][metric]["value"] if year in periods else None for year in years]
            if not any(value is not None for value in values):
                continue
            label = company["ticker"] if len(metrics) == 1 else f'{company["ticker"]} {data["metrics"][metric]["label"]}'
            color = _ISSUER_COLORS[index % len(_ISSUER_COLORS)] if len(metrics) == 1 else _MARGIN_COLORS[metric_index]
            series.append((company["ticker"], metric, label, color, _DASHES[index % len(_DASHES)], values))
    beginning = f'<figure id="{chart_id}"><h3>{title}</h3><small>{unit_label} · FY 为各公司独立财年</small>'
    if not series:
        return beginning + "<p>所选财年缺少可绘制数据。</p></figure>"
    bounds = [float(value) * axis_multiplier for *_, values in series for value in values if value is not None]
    bottom, top, step = _nice_axis(bounds)
    y = lambda value: 165 - (value - bottom) * 141 / (top - bottom)
    x = lambda index: 60 + (index / (len(years) - 1) if len(years) > 1 else 0.5) * 410
    chart = [f'<svg viewBox="0 0 500 200" role="img" aria-label="{title}，单位{unit_label}">']
    for index in range(round((top - bottom) / step) + 1):
        tick = bottom + index * step
        ordinate = y(tick)
        chart.append(f'<path d="M52 {ordinate:.2f}H476" stroke="#d6e2ea"/>'
                     f'<text class="axis" x="47" y="{ordinate + 4:.2f}" text-anchor="end">{tick:g}</text>')
    for index, year in enumerate(years):
        chart.append(f'<text class="axis" x="{x(index):.2f}" y="188" text-anchor="middle">FY{year}</text>')
    legends = []
    for ticker, metric, label, color, dash, values in series:
        lines, markers, previous = [], [], False
        for index, value in enumerate(values):
            if value is None:
                previous = False
                continue
            px, py = x(index), y(float(value) * axis_multiplier)
            lines.append(f'{"L" if previous else "M"}{px:.2f} {py:.2f}')
            previous = True
            marker = f'r="5" fill="none" stroke="{color}" stroke-width="1.8"' if dash else f'r="3.8" fill="{color}"'
            markers.append(f'<circle data-series="{ticker}" data-metric="{metric}" data-year="{years[index]}" '
                           f'data-value="{value}" cx="{px:.2f}" cy="{py:.2f}" {marker}>'
                           f'<title>{escape(label)} FY{years[index]} · {display_value(value, unit)}</title></circle>')
        chart.append(f'<path d="{" ".join(lines)}" stroke="{color}" stroke-width="2.4" '
                     f'stroke-dasharray="{dash or "none"}" fill="none"/>')
        chart.extend(markers)
        line_class = {"7 4": "dash", "2 4": "dot"}.get(dash, "")
        legends.append(f'<span><i class="{line_class}" style="--series:{color}"></i>{escape(label)}</span>')
    return beginning + "".join(chart) + '</svg><figcaption class="legend">' + "".join(legends) + "</figcaption></figure>"


def _sources(data):
    filings, methods, facts = [], [], []
    for company in data["companies"]:
        ticker = company["ticker"]
        for item in company["filings"]:
            label = "计算所用前期数据" if item["context_only"] else "展示财年"
            filings.append(_text_cells(ticker, f'FY{item["fiscal_year"]}', item["period_start"], item["period_end"], label) +
                           f'<td><a href="{escape(item["url"], quote=True)}">{escape(item["accession"])}</a></td>')
        for key, method in company["methodology"].items():
            methods.append(_text_cells(ticker, data["metrics"][key]["label"]) +
                           f'<td class="method" lang="en">{escape(method)}</td>')
        for fact in company["facts"]:
            period = fact.get("as_of_date") or f'{fact.get("period_start")} 至 {fact.get("period_end")}'
            facts.append(_text_cells(ticker, f'FY{fact["fiscal_year"]}', period, fact["metric"], f'{fact["value"]:,}',
                                     fact["xbrl_tag"]) +
                         f'<td><a href="{escape(fact["filing_index_url"], quote=True)}">{fact["accession"]}</a></td>')
    return (_table(("公司", "财年", "开始", "结束", "用途", "SEC 10-K 申报编号"), filings) +
            '<details><summary>查看计算口径</summary>' + _table(("公司", "指标", "计算口径"), methods) + '</details>' +
            '<details><summary>查看原始 SEC 事实与 XBRL 标签</summary>' +
            _table(("公司", "财年", "事实期间", "指标", "金额 · USD", "XBRL", "SEC 10-K"), facts) + '</details>')


def render_html(data: dict) -> str:
    companies = data["companies"]
    title = "与".join(company["name"] for company in companies) + ("同业研究" if len(companies) > 1 else "财务研究")
    years = "、".join(f"FY{year}" for year in data["fiscal_years"])
    source_status = data["coverage"]["status"]
    origin = escape(data["data_origin"]["label"]) if "data_origin" in data else "SEC 10-K"
    missing = []
    for company in companies:
        for issue in (*company["coverage"]["unmet"], *company["coverage"]["unavailable"]):
            parts = issue.split(":")
            label = (f"{parts[0]} {data['metrics'][parts[1]]['label']} · "
                     f"{missing_label(parts[1], int(parts[0][2:]), parts[2])}"
                     if len(parts) == 3 and parts[0].startswith("FY") and parts[1] in data["metrics"] else
                     f"未取得 {parts[1]} 财年数据" if len(parts) == 2 and parts[0] == "fiscal_year" else issue)
            missing.append(f'<li>{company["ticker"]} · {escape(label)}</li>')
    issues = "<ul>" + "".join(missing) + "</ul>" if missing else ""
    observations = "".join(f"<li><strong>{dict(trend='趋势', arithmetic='算术关系', peer_spread='同业对照')[item['kind']]}</strong> · "
                           f"{escape(item['text'])}</li>" for item in data["observations"])
    if not any(item["kind"] == "trend" for item in data["observations"]):
        observations += "<li>当前各公司最多有一个已核验期间，无法描述跨年趋势。</li>"
    limits = "".join(f"<li>{item}</li>" for item in data["comparison_limits"])
    remaining = tuple(metric for metric in data["metrics"] if metric not in COMPARISON_METRICS)
    tables = "".join(f"<h3>{label}</h3>" + _matrix(data, COMPARISON_METRICS[start:start + 3])
                     for label, start in (("规模与增长", 0), ("盈利能力", 3), ("现金流与资本支出", 6)))
    comparison = "同业比较" if len(companies) > 1 else "核心财务指标"
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title><style>{_STYLE}</style></head>
<body><header><div class="frame"><div class="eyebrow">{origin} · 财务研究</div>
<h1>{escape(title)}</h1><p>{years} · USD · 研究覆盖 {_status(source_status)}</p></div></header>
<main><nav aria-label="报告目录"><a href="#summary">核心摘要</a><a href="#metrics">{comparison}</a>
<a href="#trends">趋势图表</a><a href="#findings">研究结论</a><a href="#sources">数据来源</a></nav>
<section id="summary"><h2>核心摘要</h2>{_summary_cards(data)}{issues}</section>
<section id="metrics"><h2>{comparison}</h2><p class="muted">金额为十亿美元，精确值以报告 JSON 为准。— 表示数据不可用。</p>
{tables}<details><summary>查看其他财务指标</summary>{_matrix(data, remaining)}</details></section>
<section id="trends"><h2>趋势图表</h2><p class="muted">缺失值在图表中留空。完整财年仅按 FY 标签并列。</p>
<div class="charts">{''.join(_chart(data, spec) for spec in CHARTS)}</div></section>
<section id="findings"><h2>研究结论</h2><ul>{observations}</ul><h3>口径与比较限制</h3><ul>{limits}</ul>
<p class="muted">经营驱动因素与其他因果解释需要额外证据，本报告仅核验历史财务数值及算术关系。</p></section>
<section id="sources"><h2>数据来源</h2>{_sources(data)}</section>
<footer>随附报告数据保留原始 USD 金额、完整比率精度与样本覆盖记录。</footer>
</main></body></html>
"""
