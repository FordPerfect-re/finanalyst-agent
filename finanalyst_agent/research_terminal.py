"""Form scope and per-run presentation data for the local research terminal."""

import json
import os
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory

from .assisted_planner import requested_years
from .issuers import Issuer, known_issuer, mentioned_issuers
from .research import ResearchResult, run_research
from .research_plan import METRICS
from .research_report import mark_delivery_gaps
from .run_trace import persist_run


ARCHIVED_MODE = "归档数据演示"
SEC_MODE = "实时 SEC 研究"
TOPICS = {
    "营收与增长": ("revenue", "revenue_growth", "net_income"),
    "盈利能力": ("operating_margin", "gross_profit_margin", "net_profit_margin"),
    "现金流与资本支出": ("operating_cash_flow", "capital_expenditures", "free_cash_flow"),
    "财务稳健性": ("current_ratio", "debt_ratio"),
}


@dataclass(frozen=True)
class Request:
    mode: str
    prompt: str
    companies: tuple[str | Issuer, ...] = ()


@dataclass(frozen=True)
class Download:
    format: str
    filename: str
    media_type: str
    content: bytes


@dataclass(frozen=True)
class TerminalRun:
    request: Request
    result: ResearchResult | None = None
    data: dict | None = None
    downloads: tuple[Download, ...] = ()
    problem: str | None = None


def formulate_request(mode, question, companies, first, last, topics) -> Request:
    scope = []
    question = question.strip()
    if not (question or companies):
        raise ValueError("请输入研究问题，或选择至少一家公司。")
    if companies:
        labels = tuple(item.ticker if isinstance(item, Issuer) else item for item in companies)
        picked_tickers = {issuer.ticker if (issuer := known_issuer(label)) else label for label in labels}
        mentioned = {issuer.ticker for issuer in mentioned_issuers(question)}
        if mentioned - picked_tickers:
            raise ValueError("问题中的公司与所选公司不同，请统一研究范围。")
        if not mentioned:
            scope.append("、".join(labels))
    if first is not None or last is not None:
        first, last = first or last, last or first
        if last < first:
            raise ValueError("结束财年需要晚于或等于起始财年。")
        picked = tuple(range(first, last + 1))
        explicit = requested_years(question)
        if explicit and explicit != picked:
            raise ValueError("问题中的财年与所选区间不同，请统一研究范围。")
        if not explicit:
            scope.append(f"FY{first}" if first == last else f"FY{first}–FY{last}")
    metrics = dict.fromkeys(key for topic in topics for key in TOPICS[topic])
    theme = "、".join(METRICS[metric][0] for metric in metrics)
    return Request(mode, " ".join(part for part in (*scope, question, theme) if part), tuple(companies))


def execute_request(request: Request, *, sec_user_agent: str | None = None) -> TerminalRun:
    archived = request.mode == ARCHIVED_MODE
    contact = "" if archived else (os.environ.get("SEC_USER_AGENT", "") if sec_user_agent is None else sec_user_agent).strip()
    if not archived and not contact:
        return TerminalRun(request, problem="实时研究需要填写 SEC 联系姓名和邮箱。")
    with TemporaryDirectory(prefix="finanalyst-terminal-") as output:
        root = Path(output).resolve()
        result = run_research(request.prompt, archived=archived, sec_user_agent=contact, report_root=root / "reports",
                              report_formats=("html", "excel"), companies=request.companies)
        downloads = []
        data = None
        problem = None
        unreadable = []
        for artifact in result.bundle.artifacts if result.bundle is not None else ():
            try:
                content = artifact.path.read_bytes()
                if artifact.format == "json":
                    data = json.loads(content)
                downloads.append(Download(artifact.format, artifact.path.name, artifact.media_type, content))
            except (OSError, ValueError):
                problem = "部分已生成文件无法读取。"
                unreadable.append(artifact.format)
        if unreadable:
            coverage = mark_delivery_gaps(result.run.coverage, tuple(unreadable), has_data=True)
            result = replace(result, run=replace(result.run, coverage=coverage, error=result.run.error or "report_delivery"))
        try:
            trace = persist_run(result.run, root / "runs", registered_tools=result.registered_tools, sec_user_agent=contact)
            downloads.append(Download("trace", "execution-trace.json", "application/json", trace.trace.read_bytes()))
        except (OSError, ValueError):
            problem = problem or "本次执行记录无法保存。"
        return TerminalRun(request, result, data, tuple(downloads), problem)
