"""Local Streamlit interface for the FinAnalyst research service."""

import os
import re
from datetime import date
from decimal import Decimal

import altair as alt
import streamlit as st

from finanalyst_agent import research_terminal as terminal
from finanalyst_agent.edgar import SECRequestError
from finanalyst_agent.issuers import ALPHABET, APPLE, MSFT, load_directory
from finanalyst_agent.research_archive import ARCHIVE_LABEL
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
    "Specify a SEC-listed company name, ticker or CIK.": "未识别到 SEC 公司或部分公司无法确认。请核对每家公司的 ticker/CIK，或在侧栏搜索并添加。",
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
_COLORS = ("#16716a", "#405caf", "#a85b23", "#6a4ba0", "#4a794e", "#ad526f",
           "#4c7180", "#86732c", "#6b5763", "#516d28", "#404e67", "#925233")
_PRESETS = {
    "微软三年": "微软 FY2024–FY2026 的营收、营业利润率、经营现金流、现金资本支出和自由现金流。",
    "微软与 Alphabet": "比较微软与 Alphabet FY2024–FY2025 的营收、营业利润率和自由现金流。",
}
_HERO = """
<style>
  .stMainBlockContainer {max-width: 1320px; padding-top: 4.5rem;}
  .terminal-hero {
    background: #142b36; color: #edf7f5; border-left: 5px solid #65b4a2;
    border-radius: 9px; padding: 1.2rem 1.5rem 1.35rem;
  }
  .terminal-hero p {margin: 0; color: #a9d4c9; font-weight: 650; letter-spacing: .04em;}
  .terminal-hero h1 {margin: .2rem 0 0; padding: 0; color: #fff; font-size: clamp(1.7rem, 4vw, 2.5rem);}
</style>
<header class="terminal-hero"><p>FinAnalyst</p><h1>财务研究终端</h1></header>
"""


def _load_preset(question):
    st.session_state.update(question=question, companies=[], first_year=None, last_year=None, topics=[])


def _sec_contact():
    return st.session_state.get("sec_contact") or os.environ.get("SEC_USER_AGENT", "").strip()


def _close_sec_contact():
    st.session_state.show_sec_contact = False


def _mode_changed():
    st.session_state.show_sec_contact = st.session_state.mode == terminal.SEC_MODE and not _sec_contact()


@st.dialog("SEC 联系信息", on_dismiss=_close_sec_contact)
def _edit_sec_contact():
    st.caption("仅在当前会话使用。搜索或研究时，姓名和邮箱会随请求发送给 SEC。")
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


def _search_companies():
    query = st.session_state.company_search.strip()
    st.session_state.company_search_results = ()
    st.session_state.company_search_error = ""
    if not query:
        return
    contact = _sec_contact()
    if not contact:
        st.session_state.show_sec_contact = True
        return
    try:
        directory = load_directory(contact)
        st.session_state.company_search_results = directory.search(query)
        if not st.session_state.company_search_results:
            st.session_state.company_search_error = "SEC 目录未找到匹配的公司。"
    except SECRequestError as error:
        st.session_state.company_search_error = str(error)
    except (ValueError, OSError, KeyError):
        st.session_state.company_search_error = "无法查询 SEC 公司目录，请检查联系信息或网络。"


def _add_company(issuer):
    st.session_state.setdefault("dynamic_companies", {})[issuer.ticker] = issuer
    st.session_state.companies = list(dict.fromkeys((*st.session_state.get("companies", ()), issuer.ticker)))


def _local_company_options(mode):
    options = dict(_ISSUERS)
    if mode == terminal.SEC_MODE:
        st.text_input("搜索 SEC 公司", placeholder="公司名称、Ticker 或 CIK", key="company_search")
        st.button("搜索公司", on_click=_search_companies)
        if problem := st.session_state.get("company_search_error"):
            st.caption(problem)
        for issuer in st.session_state.get("company_search_results", ()):
            st.button(f"添加 {issuer.display_name}", key=f"add_{issuer.ticker}", on_click=_add_company,
                      args=(issuer,))
        options.update({ticker: issuer.display_name for ticker, issuer in st.session_state.get("dynamic_companies", {}).items()})
    return options


def _controls():
    with st.sidebar:
        st.header("研究设置")
        mode = st.radio("数据模式", (terminal.ARCHIVED_MODE, terminal.SEC_MODE), key="mode", on_change=_mode_changed)
        if mode == terminal.ARCHIVED_MODE:
            st.caption(f"{ARCHIVE_LABEL}。离线执行，使用已归档财年。")
        else:
            st.caption("每次执行从 SEC 获取当时已申报的完整财年。")
            st.button("修改 SEC 联系信息" if _sec_contact() else "填写 SEC 联系信息", type="tertiary",
                      on_click=lambda: st.session_state.update(show_sec_contact=True))
        options = _local_company_options(mode)
        companies = st.multiselect("公司", tuple(options), format_func=options.__getitem__,
                                   placeholder="留空时从问题识别", key="companies")
        upper = 2026 if mode == terminal.ARCHIVED_MODE else date.today().year
        years = (None, *range(upper - 3, upper + 1))
        columns = st.columns(2)
        first = columns[0].selectbox("起始财年", years, format_func=_format_year, placeholder="默认", key="first_year")
        last = columns[1].selectbox("结束财年", years, format_func=_format_year, placeholder="默认", key="last_year")
        topics = st.multiselect("分析主题", tuple(terminal.TOPICS), placeholder="选填", key="topics")
        if mode == terminal.ARCHIVED_MODE:
            st.write("示例问题")
            for label, question in _PRESETS.items():
                st.button(label, on_click=_load_preset, args=(question,), width="stretch")
    selected = st.session_state.get("dynamic_companies", {}) if mode == terminal.SEC_MODE else {}
    return mode, [selected.get(ticker, ticker) for ticker in companies], first, last, topics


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
    st.caption(f"本次任务 · {view.request.prompt}")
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
        columns = st.columns(len(downloadable))
        for column, item in zip(columns, downloadable, strict=True):
            with column:
                _download(item, view.result.run.run_id)


def _download(item, run_id):
    st.download_button(_FILES[item.format], item.content, file_name=item.filename, mime=item.media_type,
                       on_click="ignore", key=f"download-{run_id}-{item.format}", width="stretch")


def _overview(view):
    data = view.data
    if data is None:
        if view.result.run.text:
            st.markdown(view.result.run.text)
        return
    st.caption(data["data_origin"]["label"])
    companies = data["companies"]
    for column, company in zip(st.columns(len(companies)), companies, strict=True):
        with column:
            with st.container(border=True):
                st.markdown(f"**{company['name']}**")
                if not company["periods"]:
                    st.caption("本次未取得已核验财年。")
                    continue
                latest = company["periods"][-1]
                st.caption(f"FY{latest['fiscal_year']} · {latest['period_start']} 至 {latest['period_end']}")
                st.metric("营业收入 · 十亿美元", display_value(latest["metrics"]["revenue"]["value"], "USD"))
                st.text(f"营业利润率 {display_value(latest['metrics']['operating_margin']['value'], 'fraction')}  ·  "
                        f"FCF {display_value(latest['metrics']['free_cash_flow']['value'], 'USD')} 十亿美元")
    for start, title in ((0, "规模与增长"), (3, "盈利能力"), (6, "现金流与资本支出")):
        st.subheader(title)
        st.dataframe(_comparison(data, COMPARISON_METRICS[start:start + 3]), hide_index=True, width="stretch")
    st.subheader("研究结论")
    for note in data["observations"]:
        st.markdown(f"**{_FINDINGS[note['kind']]}** · {note['text']}")
    with st.expander("比较口径与缺失数据"):
        for note in data["comparison_limits"]:
            st.write(note)
        for company in companies:
            for period in company["periods"]:
                for metric, point in period["metrics"].items():
                    if point["missing_reason"]:
                        label = data["metrics"][metric]["label"]
                        year = period["fiscal_year"]
                        st.text(f"{company['ticker']} FY{year} {label} · {missing_label(metric, year, point['missing_reason'])}")
    if view.result.run.text:
        with st.expander("查看完整研究答复"):
            st.markdown(view.result.run.text)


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
                points.append({"series": series, "segment": segment, "FY": f"FY{year}", "value": float(Decimal(value) * scale),
                               "period": f"{period['period_start']} 至 {period['period_end']}",
                               "exact": display_value(value, unit)})
    return points


def _trends(data):
    if not data:
        st.caption("取得核验数据后显示趋势。")
        return
    st.caption("横轴为各公司披露的财年标签。缺失点留空，实际起止日期见图表提示。")
    for index in range(0, len(data["charts"]), 2):
        specs = data["charts"][index:index + 2]
        for column, spec in zip(st.columns(len(specs)), specs, strict=True):
            with column:
                st.subheader(spec["title"])
                points = _chart_points(data, spec)
                if not points:
                    st.caption("所选财年无可绘制的已核验数据。")
                    continue
                axis = "十亿美元" if spec["unit"] == "USD" else "%"
                chart = (alt.Chart(alt.Data(values=points)).mark_line(point=True)
                         .encode(x=alt.X("FY:O", title="财年", axis=alt.Axis(labelAngle=0),
                                         scale=alt.Scale(domain=[f"FY{year}" for year in data["fiscal_years"]])),
                                 y=alt.Y("value:Q", title=axis), detail="segment:N",
                                 color=alt.Color("series:N", title=None, scale=alt.Scale(range=list(_COLORS)),
                                                 legend=alt.Legend(orient="bottom", columns=2, labelLimit=145)),
                                 tooltip=[alt.Tooltip("series:N", title="公司与指标"), alt.Tooltip("FY:O", title="财年"),
                                          alt.Tooltip("period:N", title="实际期间"), alt.Tooltip("exact:N", title=axis)])
                         .properties(height=235))
                st.altair_chart(chart, width="stretch", theme=None)


def _sources(data):
    if not data:
        st.caption("本次没有已核验的来源。")
        return
    st.caption(data["data_origin"]["label"])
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
        with st.expander("模型尝试详情"):
            st.dataframe([{"轮次": item.round_number, "尝试": item.attempt_number, "发送请求": item.request_attempted,
                           "模型": item.model, "状态": item.error_code or "完成",
                           "Token": item.usage.total_tokens if item.usage else None}
                          for item in run.attempts], hide_index=True, width="stretch")
    if trace := next((item for item in view.downloads if item.format == "trace"), None):
        _download(trace, run.run_id)


def main():
    st.set_page_config(page_title="FinAnalyst · 财务研究终端", page_icon="📊", layout="wide")
    session = st.session_state.setdefault("terminal_session", {"run": None})
    st.html(_HERO)
    mode, companies, first, last, topics = _controls()
    with st.form("research", border=False):
        question = st.text_area("研究问题", placeholder="例如：比较微软与 Alphabet FY2024–FY2025 的营收和自由现金流。",
                                key="question", height=92)
        submitted = st.form_submit_button("执行研究", type="primary")
    if submitted and mode == terminal.SEC_MODE and not _sec_contact():
        st.session_state.show_sec_contact = True
    elif submitted:
        try:
            request = terminal.formulate_request(mode, question, companies, first, last, topics)
        except ValueError as error:
            st.error(str(error))
        else:
            _run(session, request)
    if mode == terminal.SEC_MODE and st.session_state.get("show_sec_contact"):
        _edit_sec_contact()
    view = session["run"]
    if view is None:
        return
    if view.request.mode == mode and st.button("重新执行上次任务", help="沿用上次执行的研究设置。", type="tertiary"):
        _run(session, view.request, force=True)
        view = session["run"]
    if view.result is None:
        st.error(view.problem)
        return
    _status_panel(view)
    _downloads(view)
    overview, charts, sources, execution = st.tabs(("概览", "趋势图表", "数据来源", "执行记录"))
    with overview:
        _overview(view)
    with charts:
        _trends(view.data)
    with sources:
        _sources(view.data)
    with execution:
        _execution(view)


main()
