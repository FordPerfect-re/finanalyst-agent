"""Resolve a bounded financial request before any SEC or Excel side effect."""

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

from .issuers import remove_company_references, resolve_issuer


# Labels and recognized request terms for the annual fields exposed by the data engine.
METRICS = {
    "revenue": ("营业收入", "营收", "收入", "revenue", "sales", "总收入", "总营收", "total revenues",
                "total revenue", "consolidated revenues", "consolidated revenue"),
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
_GENERAL_REPORT = re.compile(r"财务|财报|数据|研究报告|同业研究|\b(?:financials|financial (?:data|report|research|analysis)|data|report)\b", re.I)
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

_SCOPE_ANCHOR = re.compile(
    rf"{_FISCAL_YEAR}|(?:最近|近|过去|最新)|\b(?:last|past|latest|most recent|fiscal year)\b|"
    rf"{_METRIC_PATTERN.pattern}|\b(?:net sales|financials|data|financial|report|HTML|Excel)\b|财务|财报|数据",
    re.IGNORECASE,
)
_SCOPE_WORDS = re.compile(
    r"\b(?:please|show|give|me|us|the|for|of|get|compare|analyze|analyse|export|generate|deliver|report|"
    r"research|review|what|is|was|were|how|much|and|or|with|vs|versus|to|about|between|against|inc|corp|company)\b|"
    r"请|给出|给我|帮我|看一下|看看|查看|查询|比较|对比|对照|分析|生成|交付|导出|研究|统计|告诉我|列出|把|"
    r"公司|集团|的|和|与|及|在|多少",
    re.IGNORECASE,
)
_SCOPE_JOIN = re.compile(r"\b(?:and|with|versus|vs\.?|compared (?:to|with)|against)\b|以及|和|与|、", re.I)
_COMPARISON_LINK = re.compile(r"\b(?:versus|vs\.?|compared (?:to|with)|against)\b|相较于|相比于", re.I)
_COMPARISON_REQUEST = re.compile(r"\b(?:compare|comparison)\b|比较|对比|同业", re.I)
_ADDED_SUBJECT = re.compile(r"(?:[,，;；]|\band\b|以及)\s*([^,，;；。.!?]+?)\s*(?:\btoo\b|\bas well\b|也一样|也要)\s*[。.!?]?$", re.I)
_NET_SALES = re.compile(r"\bnet sales\b|净销售(?:额|收入)?|销售净额", re.I)
_REVENUE_COMPONENT = re.compile(
    r"\b(?:contract revenues?|revenues? from (?:customer )?contracts|other (?:income|revenues?)|"
    r"membership (?:fees|income|revenues?)|membership and other income)\b|"
    r"合同收入|客户合同收入|其他收入|会员(?:费(?:收入)?|收入)", re.I,
)
_NON_CONSOLIDATED = re.compile(
    r"\b(?:segments?|business units?|subsidiar(?:y|ies)|standalone|parent[- ]only|"
    r"by (?:product|region|geography|country|business)|(?:regional|domestic|international|product) (?:revenue|sales))\b|"
    r"\b(?:non[- ]GAAP|adjusted)\b|业务线|分业务|分部|子公司|母公司口径|单体报表|分地区|分区域|分产品|按产品|按地区|分市场|非公认会计|非GAAP|调整后",
    re.I,
)
_FOREIGN_CURRENCY = re.compile(
    r"€|£|¥|欧元|英镑|日元|人民币|港[元币幣]|加元|澳元|新加坡元|瑞士法郎|韩元|印度卢比|"
    r"\b(?:euros?|sterling|pounds?|yen|yuan|renminbi|rupees?|"
    r"canadian dollars?|australian dollars?|hong kong dollars?|singapore dollars?|swiss francs?)\b|"
    r"(?<![A-Za-z0-9])(?:EUR|GBP|JPY|CNY|RMB|CNH|HKD|CAD|AUD|NZD|SGD|CHF|KRW|INR|MXN|BRL|"
    r"SEK|NOK|DKK|TWD|ZAR|AED|SAR|IDR|THB|VND|PLN|ILS|RUB|PHP|MYR|CLP|COP|ARS|"
    r"PKR|BDT|LKR|EGP|NGN|KES|UAH|CZK|HUF|RON|ISK|KWD|BHD|OMR|QAR|JOD|DZD|"
    r"BGN|KZT|UZS|RSD|CRC|UYU|PYG|DOP|JMD|TTD|GHS|ETB|TZS|UGX|XOF|XAF|"
    r"BTC|ETH|(?-i:TRY|PEN|MAD|GEL|BOB))(?![A-Za-z0-9])",
    re.I,
)
_CONVERSION = re.compile(r"\b(?:convert|translated?|denominated)\s+(?:the (?:amounts|figures)\s+)?(?:to|into|in)\b|"
                         r"换算|折算|兑换", re.I)
_REVENUE_WORD = re.compile(r"\b(?:revenue|sales)\b|营业收入|(?<!经)营收|收入", re.I)
_QUALIFIER_BOUNDARY = re.compile(rf"{_FISCAL_YEAR}|[,.，、。:：;；]|\b(?:and|or)\b|以及|及|与|和|并", re.I)
_REVENUE_FROM = re.compile(r"^\s*(?:from|of|for|attributable to)\s+([A-Za-z][\w -]*?)(?=[,.;?]|$)", re.I)
_REVENUE_WORDS = re.compile(
    r"\b(?:total|consolidated|reported|annual|historical|latest|full|complete|fiscal|year|"
    r"research|give|what|me|us|the|for|of|is|was|in|please|identify|list|show|compare|by|operating|"
    r"put|calculate|compute|check|checkable|output|their|company|its|just|only|report|financial|summary)\b|"
    r"年度|财年|披露|完整|已|合并|口径|历史|总|整体|本期|当年|各|近|历年|求|给|列|只|单看|并|分别|同比|"
    r"最近|过去|最新|对比|比较|分析|汇总|介绍|看|请|用|把|的|要|分别|[一二两三四五六七八九十]+年?|个|元|\bQ[1-4]\b",
    re.I,
)


def unresolved_company_scope(prompt: str, issuers) -> bool:
    """Reject unresolved subjects in the supported company/period/metric grammar."""
    masked = remove_company_references(prompt, issuers)

    def has_subject(text):
        return bool(re.search(r"[\w\u3400-\u9fff]", _SCOPE_WORDS.sub(" ", text)))

    if (first := _SCOPE_ANCHOR.search(masked)) and has_subject(masked[:first.start()]):
        return True
    if (added := _ADDED_SUBJECT.search(masked)) and not _METRIC_PATTERN.search(added[1]) and has_subject(added[1]):
        return True
    for join in _SCOPE_JOIN.finditer(masked):
        clause = masked[join.end():]
        anchor = _SCOPE_ANCHOR.search(clause)
        prefix = clause[:anchor.start()] if anchor else clause
        comparison_link = _COMPARISON_LINK.fullmatch(join.group()) or (
            _COMPARISON_REQUEST.search(masked) and join.group().lower() == "with"
        )
        if comparison_link and has_subject(prefix):
            return True
        if anchor and has_subject(prefix):
            if anchor.group().lower().startswith("fy") or "财年" in anchor.group():
                if not re.fullmatch(r"[\s,，、/…\d\-–—]+", prefix):
                    return True
            elif _METRIC_PATTERN.fullmatch(anchor.group()) and re.fullmatch(
                r"\s*(?:[A-Z][\w'’-]*(?:\s+[A-Z][\w'’-]*){0,3}|[\u3400-\u9fff]{2,8})\s*", prefix
            ):
                return True
    return False


def unsupported_financial_scope(prompt: str, issuers) -> tuple[str, str] | None:
    """Identify constraints the consolidated USD metric contract cannot satisfy."""
    text = remove_company_references(prompt, issuers)
    if _FOREIGN_CURRENCY.search(text) or _CONVERSION.search(text):
        return "unsupported_currency", "只支持申报的美元（USD）金额，不提供币种转换。"
    if _NET_SALES.search(text):
        return "unsupported_net_sales", "当前只支持合并营业收入，无法确认独立的净销售额口径。"
    if _REVENUE_COMPONENT.search(text):
        return "unsupported_statement_scope", "当前支持合并营业收入。合同收入、会员收入与其他收入不单独交付。"
    if _NON_CONSOLIDATED.search(text):
        return "unsupported_statement_scope", "只支持公司合并财务报表，不提供分部、产品或地区口径。"
    for match in _REVENUE_WORD.finditer(text):
        prefix = _QUALIFIER_BOUNDARY.split(text[:match.start()])[-1]
        prefix = _REVENUE_WORDS.sub(" ", _SCOPE_WORDS.sub(" ", prefix))
        suffix = _REVENUE_FROM.match(text[match.end():])
        if (re.search(r"[A-Za-z\u3400-\u9fff]", prefix) and not _METRIC_PATTERN.search(prefix)
                or suffix and not re.match(r"(?:the )?(?:last|past|latest|fiscal|FY\b)", suffix[1], re.I)):
            return "unsupported_statement_scope", "无法确认所请求的收入是合并营业收入，请明确使用合并报表口径。"
    return None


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
    general_research = bool(_RESEARCH.search(text) or report_scope and _GENERAL_REPORT.search(text))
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
