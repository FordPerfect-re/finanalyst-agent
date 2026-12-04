"""Resolve a bounded financial request before any SEC or Excel side effect."""

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

from .issuers import resolve_issuer


# Labels and recognized request terms for the annual fields exposed by the data engine.
METRICS = {
    "revenue": ("营业收入", "营收", "收入", "revenue", "sales"),
    "revenue_growth": ("营业收入同比", "营收同比", "收入增长率", "营收增速", "revenue growth", "revenue yoy"),
    "net_income": ("净利润", "net income", "net profit"),
    "net_income_growth": ("净利润同比", "净利润增长率", "net income growth"),
    "gross_profit_margin": ("毛利率", "毛利润率", "gross margin", "gross profit margin"),
    "operating_margin": ("营业利润率", "经营利润率", "operating margin"),
    "net_profit_margin": ("净利率", "净利润率", "net profit margin", "net margin"),
    "operating_cash_flow": ("经营现金流", "经营活动现金流", "operating cash flow", "ocf"),
    "capital_expenditures": ("现金资本支出", "资本支出", "capital expenditure", "capital expenditures", "capex"),
    "free_cash_flow": ("自由现金流", "free cash flow", "fcf"),
    "operating_cash_flow_to_net_income": ("经营现金流/净利润", "经营现金流对净利润的覆盖", "ocf/net income",
                                          "operating cash flow/net income"),
    "capex_intensity": ("资本支出强度", "capex intensity"),
    "roe": ("ROE", "净资产收益率", "return on equity"),
    "roa": ("ROA", "资产收益率", "return on assets"),
    "current_ratio": ("流动比率", "current ratio"),
    "debt_ratio": ("资产负债率", "debt ratio"),
    "asset_turnover": ("资产周转率", "asset turnover"),
    "assets": ("资产总额", "总资产", "total assets"),
    "liabilities": ("负债总额", "总负债", "total liabilities"),
    "stockholders_equity": ("股东权益", "stockholders' equity"),
    "operating_income": ("营业利润", "经营利润", "operating income"),
    "gross_profit": ("毛利润", "毛利", "gross profit"),
}
_TERMS = {term.casefold(): metric for metric, terms in METRICS.items() for term in terms}
_METRIC_PATTERN = re.compile("|".join(
    (r"(?<![A-Za-z0-9_])" + re.escape(term) + r"(?![A-Za-z0-9_])") if term.isascii() else re.escape(term)
    for term in sorted(_TERMS, key=len, reverse=True)
), re.IGNORECASE)
_MSFT = re.compile(r"微软|(?<![A-Za-z0-9])(?:MSFT|Microsoft)(?![A-Za-z0-9])", re.IGNORECASE)
_OTHER = re.compile(
    r"(?:\(|\$|ticker\s*[:=]?\s*|股票代码\s*[:：]?\s*)([A-Z]{1,5})(?![A-Za-z0-9])"
    r"|苹果(?:公司)?|特斯拉|英伟达|亚马逊|谷歌"
    r"|(?<![A-Za-z0-9])(?i:Apple|AAPL|Tesla|TSLA|NVIDIA|NVDA|Amazon|AMZN|Alphabet|Google|GOOGL?)(?![A-Za-z0-9])",
)
_FISCAL_YEAR = r"(?:(?<![A-Za-z])FY\s*(20\d{2})|(20\d{2})\s*(?:财年|fiscal year))"
_FISCAL_RANGE = re.compile(
    r"(?:FY\s*)?(20\d{2})(?:\s*财年)?\s*(?:-|–|—|~|至|到|\bto\b)\s*"
    r"(?:FY\s*)?(20\d{2})(?:\s*财年)?", re.IGNORECASE,
)
_EXCEL = r"(?i)(?<![A-Za-z])(?:excel|xlsx)(?![A-Za-z])|工作簿"
_NEGATED_EXCEL = re.compile(
    r"(?:无需|不需要|不用|不(?:要|必|用)|不要)\s*(?:生成|导出|提供)?\s*(?:excel|xlsx|工作簿)"
    r"|\b(?:no|without|do not (?:export|generate))\s+(?:an?\s+)?(?:excel|xlsx|workbook)\b", re.IGNORECASE,
)
_RESEARCH = re.compile(r"综合|盈利能力|现金流质量|\b(?:research|profitability|cash flow quality)\b", re.IGNORECASE)
_NON_ANNUAL = re.compile(r"季度|滚动十二个月|\b(?:Q[1-4]|TTM|quarterly)\b", re.IGNORECASE)
_UNSUPPORTED_METRIC = re.compile(r"每股(?:收益|盈利)|市盈率|市值|股价|\b(?:EBITDA|EPS|CAGR|stock price|market cap)\b",
                                 re.IGNORECASE)
_NON_HISTORICAL = re.compile(r"预测|预估|目标价|\b(?:forecast|projected|price target)\b", re.IGNORECASE)
_COMPANY_CODES = {
    "苹果": "AAPL", "苹果公司": "AAPL", "apple": "AAPL",
    "特斯拉": "TSLA", "tesla": "TSLA", "英伟达": "NVDA", "nvidia": "NVDA",
    "亚马逊": "AMZN", "amazon": "AMZN", "谷歌": "GOOGL", "alphabet": "GOOGL", "google": "GOOGL",
}
_RECONCILE = ("net_income", "operating_cash_flow", "capital_expenditures", "free_cash_flow")
_GENERAL_RESEARCH = ("gross_profit_margin", "operating_margin", *_RECONCILE, "operating_cash_flow_to_net_income")


@dataclass(frozen=True)
class ResearchPlan:
    task_type: Literal["chat", "unsupported", "clarify", "query", "research", "report"]
    company: str | None = None
    fiscal_years: tuple[int, ...] = ()
    metrics: tuple[str, ...] = ()
    delivery: Literal["answer", "excel", "excel_path"] = "answer"
    response_format: Literal["markdown", "revenue_json"] = "markdown"
    money_unit: Literal["USD", "USD_thousand", "USD_million", "USD_100m", "USD_billion"] = "USD"
    reconcile: bool = False


def plan_research(prompt: str, *, company_scope: str | None = None, report_scope: bool = False,
                  dynamic_scope: bool = False) -> ResearchPlan:
    text = unicodedata.normalize("NFKC", prompt)
    lowered = text.casefold()
    metrics = tuple(dict.fromkeys(_TERMS[match.group().casefold()] for match in _METRIC_PATTERN.finditer(text)))
    json_revenue = "json" in lowered and all(key in lowered for key in ("fiscal_year", "revenue_usd", "accession"))
    if json_revenue and "revenue" not in metrics:
        metrics = (*metrics, "revenue")
    export = bool(re.search(_EXCEL, _NEGATED_EXCEL.sub("", text)))
    general_research = report_scope or bool(_RESEARCH.search(text))
    unsupported_metric = _UNSUPPORTED_METRIC.search(text)
    company = company_scope or ("MSFT" if _MSFT.search(text) else None)
    explicit_period = re.search(_FISCAL_YEAR, text, re.IGNORECASE) or _NON_ANNUAL.search(text)
    evidence_request = (export or metrics or general_research or unsupported_metric or (company and explicit_period)
                        or re.search(r"财务|财报|\bSEC\b|10-K", text, re.IGNORECASE))
    if not evidence_request:
        return ResearchPlan("chat")

    other = next((match.group(1) or match.group() for match in _OTHER.finditer(text)
                  if match.group(1) not in ("MSFT", "SEC", "USD", "ROE", "ROA", "OCF", "FCF", "PP", "CAGR")
                  and not (company_scope and (
                      _known_issuer(match.group(1) or match.group())
                      or dynamic_scope
                  ))), None)
    if other:
        return ResearchPlan("unsupported", company=_COMPANY_CODES.get(other.casefold(), other.upper()))
    if not company:
        if not export and re.search(r"什么是|定义|\bwhat (?:is|does)\b", text, re.IGNORECASE):
            return ResearchPlan("chat")
        return ResearchPlan("clarify")

    years = {int(first or second) for first, second in re.findall(_FISCAL_YEAR, text, re.IGNORECASE)}
    for span in _FISCAL_RANGE.finditer(text):
        if years.intersection(map(int, span.groups())):
            start, end = map(int, span.groups())
            if start > end or end - start > 10:
                return ResearchPlan("clarify", company=company)
            years.update(range(start, end + 1))
    if _NON_ANNUAL.search(text) or unsupported_metric or _NON_HISTORICAL.search(text):
        return ResearchPlan("clarify", company=company)
    if not years and re.search(r"(?<![A-Za-z0-9])20\d{2}(?![A-Za-z0-9])", text):
        return ResearchPlan("clarify", company=company)

    reconcile = ("net_income" in metrics and "free_cash_flow" in metrics
                 and bool(re.search(r"解释|为何|为什么|\bexplain\b|\bwhy\b", text, re.IGNORECASE)))
    if general_research and not metrics:
        metrics = _GENERAL_RESEARCH
    if reconcile:
        metrics = tuple(dict.fromkeys((*metrics, *_RECONCILE)))

    path_only = export and (not metrics or bool(re.search(r"只(?:回复|返回|给).*路径|\b(?:only|just)\b.*\bpath\b", text)))
    if not (metrics or export):
        return ResearchPlan("clarify", company=company)
    task = "report" if path_only else "research" if general_research or reconcile else "query"
    if json_revenue and (metrics != ("revenue",) or task != "query" or len(years) > 1 or export):
        return ResearchPlan("clarify", company=company)
    return ResearchPlan(
        task, company, tuple(sorted(years)), metrics,
        "excel_path" if path_only else "excel" if export else "answer",
        "revenue_json" if json_revenue else "markdown",
        "USD" if json_revenue else money_unit_for(text), reconcile,
    )


def _known_issuer(name: str) -> bool:
    try:
        resolve_issuer(name.removesuffix("公司"))
    except ValueError:
        return False
    return True


def money_unit_for(text: str) -> str:
    if re.search(r"十亿\s*(?:美元|USD)|\bbillions?\s+(?:of\s+)?(?:USD|dollars)\b", text, re.IGNORECASE):
        return "USD_billion"
    if re.search(r"亿\s*(?:美元|USD)", text, re.IGNORECASE):
        return "USD_100m"
    if re.search(r"百万\s*(?:美元|USD)|\bmillions?\s+(?:of\s+)?(?:USD|dollars)\b", text, re.IGNORECASE):
        return "USD_million"
    if re.search(r"千\s*(?:美元|USD)|\bthousands?\s+(?:of\s+)?(?:USD|dollars)\b", text, re.IGNORECASE):
        return "USD_thousand"
    return "USD"
