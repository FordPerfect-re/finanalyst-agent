"""Local Streamlit interface for the FinAnalyst research service."""

import os
import re
from datetime import date
from decimal import Decimal
from html import escape
from pathlib import Path

import altair as alt
import streamlit as st

from finanalyst_agent import research_terminal as terminal
from finanalyst_agent.issuers import ALPHABET, APPLE, MSFT
from finanalyst_agent.research_report import COMPARISON_METRICS, display_value, missing_label


_ISSUERS = {issuer.ticker: issuer.display_name for issuer in (MSFT, ALPHABET, APPLE)}
_STATUS = {"completed": "研究完成", "partial_success": "研究部分完成", "incomplete": "研究未完成", "failed": "研究失败"}
_VERIFICATION = {"verified": "内部一致性核验通过", "unverified": "未通过", "data_unavailable": "数据不可用",
                 "not_applicable": "未执行"}
_ISSUES = {
    "sec_timeout": "SEC 请求超时",
    "sec_network": "SEC 网络连接中断",
    "sec_http": "SEC 返回错误响应",
    "sec_forbidden": "SEC 拒绝访问（HTTP 403）",
    "sec_rate_limited": "SEC 请求受限（HTTP 429）",
    "sec_service_error": "SEC 服务暂时不可用（HTTP 5xx）",
    "sec_response": "SEC 响应无法解析或缺少必需字段",
    "sec_not_found": "SEC 未找到申报数据（HTTP 404）",
    "revenue_tag_conflict": "申报收入标签口径冲突，无法确定合并营业收入",
    "sec_configuration": "缺少 SEC 联系信息",
    "Specify a SEC-listed company name, ticker or CIK.": "未识别到 SEC 公司或部分公司无法确认。请在研究问题中填写每家公司的股票代码或 CIK。",
    "archive_unavailable": "此公司归档文件无法读取",
    "scope_unavailable": "请求超出当前研究范围",
    "unsupported": "请求超出已适配的 SEC 年报与指标范围",
    "industry_not_supported": "行业需要专用会计口径，通用模型未执行",
    "annual_period_unavailable": "未找到可验证的完整财年",
    "fiscal_year_conflict": "原始 10-K 的财年标签冲突，无法确定对应财年",
    "annual_window_incomplete": "可核验财年少于所请求的数量",
    "reporting_basis_not_supported": "仅适配 USD 的 US GAAP 合并年报",
    "unsupported_delivery": "当前可交付 HTML、Excel 和 JSON",
    "peer_shared_scope": "同业比较需要共享财年和指标",
    "verification_failed": "财务数据未通过核验",
    "source_data": "财务数据或来源未通过核验",
    "execution_failed": "未取得可核验的财务数据",
    "tool_limit": "工具调用预算已用尽",
    "invalid_research_plan": "请求未形成受支持的研究计划",
    "request_coverage": "研究计划遗漏了请求内容",
}
_FINDINGS = {"trend": "趋势", "arithmetic": "算术关系", "peer_spread": "同业差异"}
_FILES = {"html": "下载 HTML", "excel": "下载 Excel", "json": "下载 JSON", "trace": "下载执行记录"}
_COLORS = ("#37688f", "#197568", "#9d581e", "#765e92", "#437447", "#a34f70",
           "#4c7180", "#86732c", "#6b5763", "#516d28", "#404e67", "#925233")
_METRIC_CARDS = ("revenue", "net_income", "operating_margin", "operating_cash_flow", "free_cash_flow")
_PRESETS = {
    "微软三年": "微软 FY2024–FY2026 的营收、营业利润率、经营现金流、现金资本支出和自由现金流。",
    "微软与 Alphabet": "比较微软与 Alphabet FY2024–FY2025 的营收和自由现金流。",
    "苹果 FY2025": "Apple FY2025 revenue, operating cash flow and free cash flow.",
}
_STYLES = Path(__file__).with_name("workbench.css")


def _load_preset(question):
    st.session_state.update(question=question, archive_example=question, first_year=None, last_year=None, topics=[])


def _sec_contact():
    return st.session_state.get("sec_contact") or os.environ.get("SEC_USER_AGENT", "").strip()


def _close_sec_contact():
    st.session_state.show_sec_contact = False


@st.dialog("SEC 联系信息", on_dismiss=_close_sec_contact)
def _edit_sec_contact():
    st.caption("仅在当前会话使用。实时研究时，姓名和邮箱会随请求发送给 SEC。")
    saved_name, _, saved_email = _sec_contact().rpartition(" ")
    with st.form("sec_contact_form", border=False):
        name = st.text_input("姓名或机构（英文或拼音）", value=saved_name, key="sec_contact_name",
                             autocomplete="name", max_chars=100).strip()
        email = st.text_input("联系邮箱", value=saved_email, key="sec_contact_email", type="email",
                              autocomplete="email", max_chars=254).strip()
        submitted = st.form_submit_button("保存联系信息", type="primary")
    if not submitted:
        return
    if not name or not name.isascii() or not name.isprintable():
        st.error("请输入英文或拼音姓名，也可以填写机构英文名称。")
    elif not email.isascii() or not email.isprintable() or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        st.error("请输入有效的联系邮箱。")
    else:
        st.session_state.sec_contact = f"{name} {email}"
        _close_sec_contact()
        st.rerun()


def _controls():
    with st.sidebar:
        st.html('<div class="fa-brand"><span aria-hidden="true">F</span><strong>FinAnalyst</strong></div>')
        with st.form("research", border=False):
            question = st.text_area("研究问题", placeholder="例如：比较 MSFT 与 GOOGL FY2025 的营收和自由现金流。",
                                    key="question", height=110)
            submitted = st.form_submit_button("执行研究", type="primary", width="stretch")
        use_archive = question.strip() == st.session_state.get("archive_example")
        if use_archive:
            st.caption("已载入归档示例。修改问题后将使用实时 SEC。")
        elif submitted:
            st.session_state.pop("archive_example", None)
        with st.expander("财年、分析主题与配置"):
            upper = 2026 if use_archive else date.today().year
            years = (None, *range(upper - 3, upper + 1))
            columns = st.columns(2)
            first = columns[0].selectbox("起始财年", years, format_func=_format_year, key="first_year")
            last = columns[1].selectbox("结束财年", years, format_func=_format_year, key="last_year")
            topics = st.multiselect("分析主题", tuple(terminal.TOPICS), placeholder="选填", key="topics")
            st.button("修改 SEC 联系信息" if _sec_contact() else "填写 SEC 联系信息", type="tertiary",
                      on_click=lambda: st.session_state.update(show_sec_contact=True))
        with st.expander("归档研究示例"):
            for label, prompt in _PRESETS.items():
                st.button(label, on_click=_load_preset, args=(prompt,), width="stretch")
    mode = terminal.ARCHIVED_MODE if use_archive else terminal.SEC_MODE
    return mode, first, last, topics, submitted, question


def _format_year(year):
    return f"FY{year}" if year else "默认"


def _run(session, request, *, force=False):
    previous = session["run"]
    if (not force and previous is not None and previous.request == request
            and previous.result is not None and previous.result.status == "completed"):
        st.info("已显示这条问题的上次结果。需要重新取数时，点击「重新执行上次任务」。")
        return
    contact = _sec_contact() if request.mode == terminal.SEC_MODE else ""
    with st.spinner(f"正在执行 · {request.mode}", show_time=True):
        # Store the result before Streamlit reaches its next rerun boundary.
        session["run"] = terminal.execute_request(request, sec_user_agent=contact)


def _component_issues(code):
    words = code.split(":")
    if words[0] in _ISSUERS and len(words) > 1:
        return f"{words[0]} · {_component_issues(':'.join(words[1:]))}"
    if words[0] == "fiscal_year" and len(words) == 2:
        return f"未取得 {words[1]} 的已核验值"
    if words[0] == "report" and len(words) == 3:
        return f"{words[1].upper()} 报告未生成"
    if words[0].startswith("FY") and len(words) == 3 and words[0][2:].isdigit():
        return f"{words[0]} {words[1]} · {missing_label(words[1], int(words[0][2:]), words[2])}"
    return _ISSUES.get(code, code)


def _status_panel(view):
    run = view.result.run
    status = view.result.status
    label = f"{_STATUS.get(status, status)} · {view.request.mode}"
    alert = st.success if status == "completed" else st.warning if status == "partial_success" else st.error
    alert(label)
    reasons = (*run.coverage.unmet, *run.coverage.unavailable) if run.coverage is not None else ()
    diagnostic = run.error if run.termination == "configuration_error" else None
    for reason in dict.fromkeys(reasons):
        if diagnostic and reason.startswith(("issuer_scope", "unsupported_")):
            continue
        st.text(_component_issues(reason))
    if diagnostic:
        st.text(_component_issues(diagnostic))
    if view.request.mode == terminal.ARCHIVED_MODE and run.termination == "model_error":
        st.warning("此问题需要辅助规划。归档演示支持明确的公司、完整财年和指标。")
    elif run.error and not diagnostic and status != "completed" and not reasons:
        st.text(_component_issues(run.error))
    if view.problem:
        st.warning(view.problem)


def _downloads(view):
    downloadable = [item for item in view.downloads if item.format in ("html", "excel", "json")]
    if downloadable:
        st.subheader("研究报告", anchor=False)
        columns = st.columns(len(downloadable))
        for column, item in zip(columns, downloadable, strict=True):
            with column:
                _download(item, view.result.run.run_id)


def _download(item, run_id):
    st.download_button(_FILES[item.format], item.content, file_name=item.filename, mime=item.media_type,
                       on_click="ignore", key=f"download-{run_id}-{item.format}", width="stretch")


def _welcome():
    st.html("""
        <header class="fa-page-title" id="research-result">
          <p>FinAnalyst Agent</p>
          <h1>财务研究工作台</h1>
          <p>研读 SEC EDGAR 原始年报，查看财务趋势与同业表现。</p>
        </header>
        <section class="fa-welcome">
          <h2>开始一项研究</h2>
          <p>直接在问题中写明公司名称、股票代码或 CIK。默认使用实时 SEC，也可从侧栏载入离线归档示例。</p>
          <dl>
            <div><dt>研究范围</dt><dd>最多三个完整财年 · US GAAP 合并 10-K · USD</dd></div>
            <div><dt>研究交付</dt><dd>财务图表、原始申报链接及 HTML、Excel、JSON 报告</dd></div>
          </dl>
        </section>
    """)


def _result_title(data):
    companies = data["companies"]
    names = [re.sub(r"（[A-Z.]+(?:\s*/\s*[A-Z.]+)*）$", "", company["name"]) for company in companies]
    title = " 与 ".join(names) if len(names) <= 2 else f"{names[0]} 等 {len(names)} 家公司"
    years = data["fiscal_years"]
    scope = f"FY{years[0]}–FY{years[-1]}" if len(years) > 1 else f"FY{years[0]}"
    if years != list(range(years[0], years[-1] + 1)):
        scope = "、".join(f"FY{year}" for year in years)
    st.html(f"""
        <header class="fa-page-title" id="research-result">
          <p>财务研究工作台</p><h1>{escape(title)}</h1>
          <p>{escape(scope)} · {escape(data['currency'])} · 合并 10-K</p>
        </header>
    """)


def _financial_snapshot(data):
    # Put every issuer on the same labeled FY, even when one issuer is missing it.
    year = max(period["fiscal_year"] for company in data["companies"] for period in company["periods"])
    periods = [(company["ticker"], next((p for p in company["periods"] if p["fiscal_year"] == year), None))
               for company in data["companies"]]
    period_items = []
    for ticker, period in periods:
        dates = f"{period['period_start']} 至 {period['period_end']}" if period else "该财年未取得已核验数据"
        period_items.append(f"<li><strong>{escape(ticker)}</strong> {escape(dates)}</li>")
    cards = []
    for metric in _METRIC_CARDS:
        definition = data["metrics"][metric]
        unit = definition["unit"]
        unit_label = "USD 十亿" if unit == "USD" else "%"
        values = []
        for ticker, period in periods:
            point = period["metrics"][metric] if period else None
            value = display_value(point["value"] if point else None, unit)
            detail = ("该财年无数据" if point is None else
                      missing_label(metric, year, point["missing_reason"]) if point["missing_reason"] else "")
            hint = f' title="{escape(detail)}" aria-label="{escape(detail)}"' if detail else ""
            values.append(f"<div><span>{escape(ticker)}</span><strong{hint}>{escape(value)}</strong></div>")
        cards.append(f"""
            <div class="fa-metric">
              <div class="fa-metric-heading"><h3>{escape(definition['label'])}</h3><span>{unit_label}</span></div>
              {''.join(values)}
            </div>
        """)
    st.html(f"""
        <section class="fa-snapshot" aria-label="核心财务指标">
          <div class="fa-section-heading"><h2>核心财务指标</h2><span>FY{year}</span></div>
          <ul class="fa-periods" aria-label="实际财务期间">{''.join(period_items)}</ul>
          <div class="fa-metrics">{''.join(cards)}</div>
        </section>
    """)


def _financial_details(data):
    st.subheader("财务指标明细", anchor=False)
    st.dataframe(_comparison(data, COMPARISON_METRICS), hide_index=True, width="stretch")
    with st.expander("比较口径、指标定义与缺失数据"):
        for note in data["comparison_limits"]:
            st.write(note)
        definitions = {key: value["label"] for key, value in data["metrics"].items()}
        for company in data["companies"]:
            missing = [(period["fiscal_year"], metric, point["missing_reason"])
                       for period in company["periods"] for metric, point in period["metrics"].items()
                       if point["missing_reason"]]
            for year, metric, reason in missing:
                st.text(f"{company['ticker']} FY{year} {definitions[metric]} · {missing_label(metric, year, reason)}")
        st.markdown("[财务指标定义](https://github.com/FordPerfect-re/finanalyst-agent/blob/main/docs/financial-metrics.md)")


def _comparison(data, metrics):
    rows = []
    for year in data["fiscal_years"]:
        for company in data["companies"]:
            period = next((item for item in company["periods"] if item["fiscal_year"] == year), None)
            actual = f"{period['period_start']} 至 {period['period_end']}" if period else "未取得已核验财年"
            row = {"公司": company["ticker"], "财年": f"FY{year}", "实际财务期间": actual}
            for metric in metrics:
                definition = data["metrics"][metric]
                unit = definition["unit"]
                label = definition["label"] + ("（十亿美元）" if unit == "USD" else "")
                row[label] = display_value(period["metrics"][metric]["value"] if period else None, unit)
            rows.append(row)
    return rows


def _chart_points(data, spec):
    unit = spec["unit"]
    scale = Decimal("0.000000001") if unit == "USD" else Decimal(100)
    points = []
    for company in data["companies"]:
        periods = {item["fiscal_year"]: item for item in company["periods"]}
        for metric in spec["metrics"]:
            series = company["ticker"]
            if len(spec["metrics"]) > 1:
                series += f" {data['metrics'][metric]['label']}"
            segment = 0
            for year in data["fiscal_years"]:
                period = periods.get(year)
                value = period["metrics"][metric]["value"] if period else None
                if value is None:
                    segment += 1
                    continue
                points.append({"ticker": company["ticker"], "company": company["name"], "series": series,
                               "metric": data["metrics"][metric]["label"], "segment": segment, "FY": f"FY{year}",
                               "value": float(Decimal(value) * scale), "period": f"{period['period_start']} 至 {period['period_end']}",
                               "exact": display_value(value, unit)})
    return points


def _chart(data, spec, *, peer_year=None):
    if peer_year is not None:
        data = {**data, "fiscal_years": [peer_year]}
    points = _chart_points(data, spec)
    if not points:
        st.caption("所选财年无可绘制的已核验数据。")
        return
    unit = "USD 十亿" if spec["unit"] == "USD" else "%"
    years = [f"FY{year}" for year in data["fiscal_years"]]
    use_bars = len(years) == 1
    series = (list(dict.fromkeys(point["series"] for point in points)) if len(spec["metrics"]) > 1
              else [company["ticker"] for company in data["companies"]])
    chart = alt.Chart(alt.Data(values=points))
    if use_bars:
        chart = chart.mark_bar(size=28, cornerRadiusEnd=3).encode(
            x=alt.X("series:N", title=None, sort=series, axis=alt.Axis(labelAngle=0)),
        )
    else:
        chart = chart.mark_line(strokeWidth=2.6, point=alt.OverlayMarkDef(filled=True, size=58)).encode(
            x=alt.X("FY:O", title=None, axis=alt.Axis(labelAngle=0),
                    scale=alt.Scale(domain=years)),
            detail="segment:N",
        )
    chart = (chart.encode(
        y=alt.Y("value:Q", title=unit, scale=alt.Scale(zero=use_bars),
                axis=alt.Axis(tickCount=5, format="~s")),
        color=alt.Color("series:N", title=None, scale=alt.Scale(domain=series, range=list(_COLORS)),
                        legend=alt.Legend(orient="bottom", columns=2, labelLimit=155) if not use_bars else None),
        tooltip=[alt.Tooltip("company:N", title="公司"), alt.Tooltip("metric:N", title="指标"),
                 alt.Tooltip("FY:O", title="财年"), alt.Tooltip("period:N", title="实际财务期间"),
                 alt.Tooltip("exact:N", title=unit)],
    ).properties(height=190, description=spec["title"])
        .configure(background="white")
        .configure_view(stroke=None)
        .configure_axis(gridColor="#e5edf4", domainColor="#c9d5e1", tickColor="#c9d5e1",
                        labelColor="#4d6278", titleColor="#4d6278", labelPadding=7,
                        titlePadding=10, labelFontSize=11, titleFontSize=11)
        .configure_legend(labelColor="#344b61", labelFontSize=11, symbolStrokeWidth=2.5))
    st.altair_chart(chart, width="stretch", theme=None)


def _trends(data):
    revenue = {"title": "营业收入", "unit": "USD", "metrics": ("revenue",)}
    net_income = {"title": "净利润", "unit": "USD", "metrics": ("net_income",)}
    fcf = next(spec for spec in data["charts"] if spec["id"] == "fcf")
    specs = [*data["charts"], net_income]
    fcf_points = _chart_points(data, fcf)
    peer_year = next((year for year in reversed(data["fiscal_years"])
                      if sum(point["FY"] == f"FY{year}" for point in fcf_points) > 1), None)
    multi_year = len(data["fiscal_years"]) > 1
    title = "财务趋势与同业比较" if peer_year else "财务趋势" if multi_year else "年度财务表现"
    st.html(f'<div class="fa-section-heading"><h2>{title}</h2></div>')
    with st.container(key="fa_primary_charts"):
        left, right = st.columns(2)
        with left, st.container(border=True, key="fa_chart_revenue"):
            st.html('<h3 class="fa-chart-title">营业收入</h3>')
            _chart(data, revenue)
        with right, st.container(border=True, key="fa_chart_cash"):
            heading = f"自由现金流 · FY{peer_year} 同业比较" if peer_year else "自由现金流"
            st.html(f'<h3 class="fa-chart-title">{heading}</h3>')
            _chart(data, fcf, peer_year=peer_year)
    extra_specs = specs if peer_year else [spec for spec in specs if spec is not fcf]
    with st.expander("更多财务图表"), st.container(key="fa_secondary_charts"):
        for index in range(0, len(extra_specs), 2):
            group = extra_specs[index:index + 2]
            for column, spec in zip(st.columns(len(group)), group, strict=True):
                with column, st.container(border=True):
                    st.markdown(f"#### {spec['title']}", anchors=False)
                    _chart(data, spec)


def _sources(data):
    if not data:
        st.caption("本次没有已核验的来源。")
        return
    st.subheader("原始申报与证据", anchor=False)
    filings = [{"公司": company["ticker"], "财年": item["fiscal_year"], "开始": item["period_start"],
                "结束": item["period_end"], "申报编号": item["accession"],
                "用途": "计算上下文" if item["context_only"] else "报告财年", "SEC 10-K": item["url"]}
               for company in data["companies"] for item in company["filings"]]
    link = {"SEC 10-K": st.column_config.LinkColumn(display_text="打开 10-K")}
    st.dataframe(filings, column_config=link, hide_index=True, width="stretch")
    with st.expander("原始事实与 XBRL 标签"):
        facts = [{"公司": company["ticker"], "财年": item["fiscal_year"], "指标": item["metric"],
                  "金额（整美元）": f"{item['value']:,}", "标签": item["xbrl_tag"],
                  "申报编号": item["accession"], "SEC 10-K": item["filing_index_url"]}
                 for company in data["companies"] for item in company["facts"]]
        st.dataframe(facts, column_config=link, hide_index=True, width="stretch")


def _execution(view):
    run = view.result.run
    record = run.verification
    verification = _VERIFICATION.get(record.status, record.status) if record else "未执行"
    checks, attempts, usage, elapsed = st.columns(4)
    checks.metric("数据验证", verification)
    st.caption("内部核验检查申报来源、期间、单位和计算一致性。逐项与原始 10‑K 对账需另行完成。")
    attempts.metric("模型请求", run.model_request_count)
    usage.metric("已报告 Token", f"{run.usage.total_tokens:,}" if run.usage else "—")
    elapsed.metric("执行耗时", f"{run.elapsed_seconds:.2f} 秒")
    if run.requests_with_unknown_usage:
        st.caption(f"{run.requests_with_unknown_usage} 次模型请求未返回 Token 用量。")
    elif not run.model_request_count:
        st.caption("本次未调用模型。")
    elif run.usage:
        st.caption(f"输入 {run.usage.input_tokens:,} · 输出 {run.usage.output_tokens:,}")
    if record:
        st.caption(f"核验 {record.checks} 次 · 修正 {record.corrections} 次")
    route = (run.planning or {}).get("route")
    st.caption(f"运行编号 {run.run_id} · {view.result.harness} · {route or run.termination}")
    if run.executions:
        st.dataframe([{"工具": item.call.name, "状态": "完成" if item.error_code is None else "失败",
                       "耗时（秒）": round(item.elapsed_seconds, 3),
                       "详情": _component_issues(item.result.detail_code or item.error_code or "—")}
                      for item in run.executions], hide_index=True, width="stretch")
    if run.attempts:
        st.caption("模型尝试详情")
        st.dataframe([{"轮次": item.round_number, "尝试": item.attempt_number, "发送请求": item.request_attempted,
                       "模型": item.model, "状态": item.error_code or "完成",
                       "Token": item.usage.total_tokens if item.usage else None}
                      for item in run.attempts], hide_index=True, width="stretch")
    if trace := next((item for item in view.downloads if item.format == "trace"), None):
        _download(trace, run.run_id)


def main():
    st.set_page_config(page_title="FinAnalyst · 财务研究工作台", layout="wide")
    session = st.session_state.setdefault("terminal_session", {"run": None})
    st.html(_STYLES)
    mode, first, last, topics, submitted, question = _controls()
    if submitted and not question.strip():
        st.error("请输入研究问题，并写明要分析的公司。")
    elif submitted:
        try:
            request = terminal.formulate_request(mode, question, (), first, last, topics)
        except ValueError as error:
            st.error(str(error))
            if session["run"] is not None:
                st.caption("下方保留上次研究结果。")
        else:
            if mode == terminal.SEC_MODE and not _sec_contact():
                st.session_state.show_sec_contact = True
            else:
                _run(session, request)
    view = session["run"]
    if view is not None:
        with st.sidebar:
            if view.data:
                st.html('<a class="fa-result-link" href="#research-result" target="_self">查看结果顶部 ↑</a>')
            reuse = st.button("重新执行上次任务", help="沿用上次执行的研究设置。", type="tertiary", width="stretch")
        if reuse:
            if view.request.mode == terminal.SEC_MODE and not _sec_contact():
                st.session_state.show_sec_contact = True
            else:
                _run(session, view.request, force=True)
                view = session["run"]
    if st.session_state.get("show_sec_contact"):
        _edit_sec_contact()
    if view is None:
        _welcome()
        return
    if view.result is None:
        st.error(view.problem)
        return
    if view.data:
        _result_title(view.data)
    else:
        st.title("财务研究工作台", anchor=False)
    _status_panel(view)
    if view.data:
        _financial_snapshot(view.data)
        _trends(view.data)
        _financial_details(view.data)
        if view.data["observations"]:
            st.subheader("研究结论", anchor=False)
            for note in view.data["observations"]:
                st.markdown(f"**{_FINDINGS[note['kind']]}** · {note['text']}")
        _sources(view.data)
        _downloads(view)
        if view.result.run.text:
            with st.expander("查看完整研究答复"):
                st.markdown(view.result.run.text)
    elif view.result.run.text:
        st.markdown(view.result.run.text)
    with st.expander("运行细节与内部核验"):
        st.caption(f"研究问题 · {view.request.prompt}")
        if view.data:
            st.caption(view.data["data_origin"]["label"])
        _execution(view)


main()
