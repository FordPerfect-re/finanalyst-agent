"""Explicit request requirements for the MSFT product path."""

import re
import unicodedata
from dataclasses import dataclass

from .research_plan import ResearchPlan, _EXCEL, _NEGATED_EXCEL, _RECONCILE, plan_research
from .issuers import ARCHIVED_ISSUERS, company_reference_only, remove_company_references


_PARAPHRASES = {
    "revenue": r"销售(?:额|收入)(?!扣除)|销售(?=和|与|及)|净销售|\bnet sales\b",
    "net_income": r"账面(?:赚|利润|盈利)|账上(?:赚|利润)|净收益|\b(?:accrual|book) (?:earnings|profit)\b",
    "operating_cash_flow": r"经营(?:收回|带回|赚回|活动真正带回|产生.{0,5}现金)|日常经营.{0,8}(?:现金|流入)|\bcash generated (?:by|from) operations\b",
    "capital_expenditures": r"(?:买|购置|购建)(?:厂房和)?设备|(?:设备|固定资产).{0,6}现金付款|\bcash (?:spent|paid) (?:on|for) (?:equipment|property)\b",
    "free_cash_flow": r"(?:扣掉|扣除|减去).{0,10}(?:设备|资本支出).{0,8}(?:余钱|剩下|剩余)|\bcash left after (?:capex|equipment spending)\b",
}
_BODY = re.compile(r"在.{0,5}(?:对话|正文|回复|消息).{0,10}(?:看到|列|给|写|呈现)|(?:正文|文字答复)|"
                   r"\b(?:in (?:the )?(?:reply|chat|answer)|written (?:answer|summary))\b", re.I)
_ONLY_PATH = re.compile(r"只(?:回复|返回|给).*路径|\b(?:only|just)\b[^。.!?]*\bpath\b", re.I)
_OTHER_DELIVERY = re.compile(r"(?:(?:导出|提供|生成|附上|另存为)\s*(?:一份\s*)?(?:PDF|CSV|PPTX)|"
                             r"\b(?:export|attach|generate|provide)\s+(?:an?\s+)?(?:PDF|CSV|PPTX)\b)", re.I)
_HTML = r"(?i)(?<![A-Za-z])(?:html|网页报告)(?![A-Za-z])"
_NEGATED_HTML = re.compile(
    r"(?:无需|不需要|不用|不要)\s*(?:生成|导出|提供)?\s*(?:HTML|网页报告)"
    r"|\b(?:no|without|do not (?:export|generate))\s+(?:an?\s+)?HTML\b", re.I,
)


def report_formats_for(prompt: str, *, bundle: bool = False) -> tuple[str, ...]:
    """Opt into research bundles through an HTML or comparison-workbook request."""
    text = unicodedata.normalize("NFKC", prompt)
    html = bool(re.search(_HTML, _NEGATED_HTML.sub("", text)))
    excel_text = _NEGATED_EXCEL.sub("", text)
    excel = bool(re.search(_EXCEL, excel_text)) or bool(re.search(r"\bworkbook\b", excel_text, re.I))
    comparison_book = re.search(
        r"(?:同业比较|同业对比|比较|对比)(?:\s*Excel)?\s*工作簿|\b(?:peer|comparison)\s+(?:Excel\s+)?workbook\b",
        excel_text, re.I,
    )
    return tuple(kind for kind, requested in (("html", html), ("excel", bool(comparison_book) or (html or bundle) and excel))
                 if requested)
_RECENT = re.compile(r"(?:最近|近|过去|最新)\s*([一二两三四五六七八九十1-9]|\d{2,})\s*(?:个)?\s*(?:已披露的?|完整的?)*\s*(?:财年|年度)"
                     r"|\b(?:last|latest|past|most recent)\s+(one|two|three|four|five|\d+)\s+(?:completed\s+|full\s+)*fiscal years?\b", re.I)
_COUNTS = dict(zip("一二两三四五六七八九十", (1, 2, 2, 3, 4, 5, 6, 7, 8, 9, 10))) | {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
}
_ADDITIONS = re.compile(r"另外|还要|还有|此外|顺便|以及|\b(?:and|also include|in addition|along with|as well as)\b", re.I)


@dataclass(frozen=True)
class Requirements:
    fiscal_years: tuple[int, ...]
    recent_count: int | None
    metrics: tuple[str, ...]
    delivery: str
    reconcile: bool
    unsupported_delivery: bool
    conflicting: bool
    unresolved_addition: bool

    def plan_gaps(self, plan: ResearchPlan) -> tuple[str, ...]:
        gaps = [f"metric:{metric}" for metric in self.metrics if metric not in plan.metrics]
        if self.fiscal_years and self.fiscal_years != plan.fiscal_years:
            gaps.append("fiscal_years")
        if self.delivery != plan.delivery:
            gaps.append("delivery")
        if self.reconcile and not plan.reconcile:
            gaps.append("reconciliation")
        if self.unresolved_addition:
            gaps.append("unresolved_addition")
        return tuple(gaps)


@dataclass(frozen=True)
class CompanyCoverage:
    ticker: str
    status: str
    fiscal_periods: tuple[tuple[int, str, str], ...] = ()
    delivered_metrics: tuple[str, ...] = ()
    unavailable: tuple[str, ...] = ()
    unmet: tuple[str, ...] = ()


@dataclass(frozen=True)
class TaskCoverage:
    status: str
    requested: Requirements | None = None
    delivered_years: tuple[int, ...] = ()
    delivered_metrics: tuple[str, ...] = ()
    unavailable: tuple[str, ...] = ()
    unmet: tuple[str, ...] = ()
    companies: tuple[CompanyCoverage, ...] = ()


def extract_requirements(prompt: str, rule_plan: ResearchPlan, years: tuple[int, ...], *,
                         report_scope: bool = False, issuers=ARCHIVED_ISSUERS) -> Requirements:
    text = unicodedata.normalize("NFKC", prompt)
    aliases = tuple(metric for metric, pattern in _PARAPHRASES.items() if re.search(pattern, text, re.I))
    only_path = bool(_ONLY_PATH.search(text))
    explicit_body = bool(_BODY.search(text))
    excel = bool(re.search(_EXCEL, _NEGATED_EXCEL.sub("", text)))
    metrics = tuple(dict.fromkeys((*rule_plan.metrics, *aliases)))
    body = explicit_body or bool(metrics and not only_path)
    delivery = ("excel" if body else "excel_path") if excel else "answer"
    compare = bool(re.search(r"解释|为什么|为何|说明.{0,12}(?:差|不同)|\b(?:explain|why|reconcile)\b", text, re.I))
    counts = {int(value) if value.isdecimal() else _COUNTS[value.casefold()]
              for match in _RECENT.finditer(text) for value in (match.group(1) or match.group(2),)}
    count = next(iter(counts)) if len(counts) == 1 else None
    reconcile = rule_plan.reconcile or (max(len(years), count or 0) >= 2 and compare and set(_RECONCILE) <= set(metrics))
    unresolved = any(
        clause.strip(" ，。！,.!?")
        and not company_reference_only(clause, issuers)
        and not plan_research(remove_company_references(clause, issuers), company_scope=rule_plan.company or "MSFT").metrics
        and not any(re.search(pattern, clause, re.I) for pattern in _PARAPHRASES.values())
        and not re.search(_EXCEL, clause) and not _BODY.search(clause)
        and not (report_scope and re.fullmatch(
            r"[\s,，。]*(?:(?:输出|生成|导出|提供|附上|交付)\s*(?:一份)?\s*)?(?:HTML(?:\s*(?:研究)?报告)?|网页报告)"
            r"[\s,，。.!?]*|\s*(?:(?:generate|export|include|attach|provide)\s+)?(?:an?\s+)?"
            r"HTML(?:\s+(?:research\s+)?report)?[\s,.!?]*", clause, re.I))
        and not (reconcile and re.search(r"解释|\bexplain\b", clause, re.I))
        for clause in _ADDITIONS.split(text)[1:]
    )
    return Requirements(years, count, metrics, delivery, reconcile, bool(_OTHER_DELIVERY.search(text)),
                        (only_path and explicit_body) or len(counts) > 1 or
                        (count is not None and bool(years) and count != len(years)), unresolved)
