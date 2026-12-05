"""A versioned reporting projection of the evidence handed off by PEV."""

import json
from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile, mkdtemp

from .edgar import filing_index_url
from .finance_verification import VerifiedAnalysis, _OTHER_REASONS, _expected
from .issuers import resolve_issuer
from .research_archive import ARCHIVE_DATE, ARCHIVE_LABEL
from .research_plan import METRICS
from .task_coverage import TaskCoverage


CHARTS = (
    ("revenue-growth", "营收同比", "fraction", ("revenue_growth",)),
    ("margins", "盈利能力", "fraction", ("gross_profit_margin", "operating_margin", "net_profit_margin")),
    ("operating-cash", "经营现金流", "USD", ("operating_cash_flow",)),
    ("capex", "现金资本支出", "USD", ("capital_expenditures",)),
    ("fcf", "自由现金流", "USD", ("free_cash_flow",)),
)
HIGHLIGHTS = ("revenue", "operating_margin", "free_cash_flow")
COMPARISON_METRICS = (
    "revenue", "revenue_growth", "net_income", "gross_profit_margin", "operating_margin", "net_profit_margin",
    "operating_cash_flow", "capital_expenditures", "free_cash_flow",
)
LIMITS = (
    "按公司披露的完整财年对照。同一 FY 标签的实际起止日期可以不同；金额未作日历年、周数或汇率调整。",
    "资本支出指现金购建不动产、厂房和设备的付款额。自由现金流为经营现金流减现金资本支出，未包含非现金租赁取得的资产。",
    "同比沿用已核验的完整财年数据，必要时引用展示区间前一财年。缺失值保留为空，不按零处理。",
    "内部核验检查申报来源、期间、单位和计算一致性。逐项与原始 10-K 对账需另行完成。",
)
_MEDIA_TYPES = {"html": "text/html", "excel": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "json": "application/json"}
_FILENAMES = {"html": "research-report.html", "excel": "financial-comparison.xlsx", "json": "report-data.json"}


@dataclass(frozen=True)
class ReportArtifact:
    format: str
    media_type: str
    path: Path


@dataclass(frozen=True)
class ReportBundle:
    schema_version: int
    artifacts: tuple[ReportArtifact, ...]
    missing_formats: tuple[str, ...] = ()


def _encode(value, unit):
    if value is None:
        return None
    return int(value) if unit == "USD" else str(value)


def display_value(value, unit: str, *, signed: bool = False) -> str:
    if value is None:
        return "—"
    sign = "+" if signed and Decimal(value) > 0 else ""
    number = Decimal(value)
    if unit == "USD":
        return sign + f"{number / Decimal(10**9):,.3f}"
    if unit == "fraction":
        return sign + f"{number:.2%}"
    return sign + f"{number:.2f}×"


def missing_label(metric, year, reason):
    if reason == "fiscal_year_unavailable":
        return "该公司未取得所请求财年的已核验数据"
    if reason == "missing_prior_year":
        return f"缺少 FY{year - 1} 完整财年数据"
    if reason == "missing_opening_balance":
        return "缺少已核验的期初余额"
    return _OTHER_REASONS.get(reason, "缺少所需的已核验数据")


def build_report_data(inputs: tuple[VerifiedAnalysis, ...], coverage: TaskCoverage, *, issuers=()) -> dict:
    """Keep the full precision, source accessions and matched period of every value."""
    requested_years = coverage.requested.fiscal_years if coverage.requested else ()
    years = sorted(set(requested_years).union(*(item.years for item in inputs)))
    definitions = {
        metric: {
            "label": labels[0],
            "unit": next(item.evidence.values[item.years[0], metric][1] for item in inputs),
        }
        for metric, labels in METRICS.items()
    }
    submitted = {item.evidence.issuer.ticker: item for item in inputs}
    issuer_by_ticker = {issuer.ticker: issuer for issuer in issuers}
    issuer_by_ticker.update((item.evidence.issuer.ticker, item.evidence.issuer) for item in inputs)
    companies = []
    for scope in coverage.companies:
        issuer = issuer_by_ticker.get(scope.ticker) or resolve_issuer(scope.ticker)
        verified = submitted.get(issuer.ticker)
        periods, sources, facts, methods = [], [], [], {}
        if verified:
            periods, sources, facts, methods = _issuer_data(verified)
        companies.append({"ticker": issuer.ticker, "name": issuer.display_name, "cik": issuer.cik,
                          "coverage": asdict(scope), "periods": periods, "filings": sources,
                          "facts": facts, "methodology": methods})
    limits = LIMITS
    if any(issuer.year_end is None for issuer in issuer_by_ticker.values()):
        limits = (LIMITS[0] + " 收入及成本口径以各公司原申报标签为准。", *LIMITS[1:])
    return {
        "schema_version": 1, "currency": "USD", "fiscal_years": years, "coverage": asdict(coverage),
        "metrics": definitions, "companies": companies, "comparison_limits": limits,
        "charts": [{"id": key, "title": title, "unit": unit, "metrics": metrics}
                   for key, title, unit, metrics in CHARTS],
        "observations": _observations(companies),
    }


def _issuer_data(verified: VerifiedAnalysis):
    evidence, years, payload = verified.evidence, verified.years, verified.payload
    periods = []
    cited = set()
    methods = {metric: item["formula"] for metric, item in payload["metric_definitions"].items() if metric in METRICS}
    if evidence.issuer.ticker == "GOOGL":
        methods["gross_profit"] = "reported revenue - reported cost of revenue"
    for year in sorted(years):
        points = {}
        for metric in METRICS:
            value, unit, reason, accessions = _expected(evidence, metric, year, None)
            cited.update(accessions)
            points[metric] = {"value": _encode(value, unit), "missing_reason": reason, "accessions": accessions}
        start, end = evidence.periods[year]
        periods.append({"fiscal_year": year, "period_start": start, "period_end": end, "metrics": points})
    filings = [{"fiscal_year": year, "period_start": evidence.periods[year][0], "period_end": evidence.periods[year][1],
                "accession": accession, "url": filing_index_url(accession, evidence.issuer),
                "context_only": year not in years}
               for year, accession in sorted(evidence.filings.items()) if accession in cited]
    return periods, filings, [fact for fact in payload["facts"] if fact["accession"] in cited], methods


def _observations(companies: list[dict]) -> list[dict]:
    observations = []
    for company in companies:
        periods = company["periods"]
        if not periods:
            continue
        if len(periods) == 1:
            period = periods[0]
            year, metrics = period["fiscal_year"], period["metrics"]
            amounts = {key: metrics[key]["value"] for key in ("operating_cash_flow", "capital_expenditures", "free_cash_flow")}
            if all(value is not None for value in amounts.values()):
                ocf, capex, fcf = (display_value(value, "USD") for value in amounts.values())
                observations.append({"kind": "arithmetic", "ticker": company["ticker"], "fiscal_year": year,
                                     "amounts_usd": amounts,
                                     "text": f"{company['name']} FY{year} 的经营现金流为 {ocf} 十亿美元，"
                                             f"扣除 {capex} 十亿美元现金资本支出后，FCF 为 {fcf} 十亿美元。"})
            continue
        opening, closing = periods[0], periods[-1]
        start, end = opening["fiscal_year"], closing["fiscal_year"]
        first, last = opening["metrics"], closing["metrics"]
        revenues = (first["revenue"]["value"], last["revenue"]["value"])
        if None not in revenues:
            revenue = revenues[1] - revenues[0]
            margins = (first["operating_margin"]["value"], last["operating_margin"]["value"])
            margin = Decimal(margins[1]) - Decimal(margins[0]) if None not in margins else None
            margin_text = "" if margin is None else f"，营业利润率变动 {margin * 100:+.2f} 个百分点"
            observations.append({"kind": "trend", "ticker": company["ticker"], "from_year": start, "to_year": end,
                                 "revenue_change_usd": revenue, "operating_margin_change": _encode(margin, "fraction"),
                                 "text": f"{company['name']} FY{start} 至 FY{end} 营收变动 "
                                         f"{display_value(revenue, 'USD', signed=True)} 十亿美元{margin_text}。"})
        changes = {}
        for metric in ("operating_cash_flow", "capital_expenditures", "free_cash_flow"):
            if first[metric]["value"] is not None and last[metric]["value"] is not None:
                changes[metric] = last[metric]["value"] - first[metric]["value"]
        if len(changes) == 3:
            ocf, capex, fcf = (display_value(value, "USD", signed=True) for value in changes.values())
            observations.append({"kind": "arithmetic", "ticker": company["ticker"], "from_year": start, "to_year": end,
                                 "changes_usd": changes,
                                 "text": f"{company['name']} FY{start} 至 FY{end} 的 FCF 变动 {fcf} 十亿美元，"
                                         f"等于经营现金流变动 {ocf} 减去现金资本支出变动 {capex}（展示值经四舍五入）。"})
    if len(companies) > 1:
        compared = [company for company in companies if company["periods"]]
        common = (set.intersection(*({p["fiscal_year"] for p in company["periods"]} for company in compared))
                  if len(compared) >= 2 else set())
        if common:
            year = max(common)
            ranked = [(company, next(p["metrics"]["operating_margin"]["value"] for p in company["periods"]
                                     if p["fiscal_year"] == year)) for company in compared]
            valid = sorted(((Decimal(value), company["name"]) for company, value in ranked if value is not None))
            if len(valid) >= 2:
                low, high = valid[0], valid[-1]
                gap = (high[0] - low[0]) * 100
                text = (f"FY{year} 的可比较公司营业利润率最高为 {high[1]}、最低为 {low[1]}，"
                        f"相差 {gap:.2f} 个百分点。各公司的实际财务期间列在上表。"
                        if gap else f"FY{year} 的可比较公司营业利润率相同。")
                observations.append({"kind": "peer_spread", "fiscal_year": year,
                                     "operating_margin_spread_pp": str(gap), "text": text})
    return observations


def mark_delivery_gaps(coverage: TaskCoverage, missing: tuple[str, ...], *, has_data: bool) -> TaskCoverage:
    if not missing:
        return coverage
    return replace(coverage, status="partial" if has_data else "incomplete",
                   unmet=(*coverage.unmet, *(f"report:{kind}:unavailable" for kind in missing)))


def export_bundle(root: Path, formats: tuple[str, ...], inputs: tuple[VerifiedAnalysis, ...],
                  coverage: TaskCoverage, *, archived: bool = False, issuers=()) -> ReportBundle:
    kinds = (*formats, "json")
    if not inputs:
        return ReportBundle(1, (), kinds)
    try:
        data = build_report_data(inputs, coverage, issuers=issuers)
        root.mkdir(parents=True, exist_ok=True)
        folder = Path(mkdtemp(prefix="research-", dir=root.resolve()))
    except (OSError, ValueError, KeyError, TypeError):
        return ReportBundle(1, (), kinds)
    from .research_report_excel import write_excel
    from .research_report_html import render_html

    data["data_origin"] = (
        {"mode": "archived", "label": f"归档数据演示 · {ARCHIVE_LABEL}", "archive_date": ARCHIVE_DATE}
        if archived else {"mode": "sec", "label": "实时 SEC 研究"}
    )
    artifacts, missing = [], []
    for kind in kinds:
        artifact = ReportArtifact(kind, _MEDIA_TYPES[kind], folder / _FILENAMES[kind])
        path = artifact.path
        try:
            if kind == "html":
                _write_text(path, render_html(data))
            elif kind == "excel":
                write_excel(data, path)
            else:
                data["artifacts"] = [{"format": item.format, "media_type": item.media_type, "file": item.path.name}
                                     for item in (*artifacts, artifact)]
                data["missing_formats"] = missing
                data["coverage"] = asdict(mark_delivery_gaps(coverage, tuple(missing), has_data=True))
                _write_text(path, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
        except (OSError, ValueError, KeyError, TypeError):
            missing.append(kind)
        else:
            artifacts.append(artifact)
    return ReportBundle(1, tuple(artifacts), tuple(missing))


def _write_text(path: Path, text: str):
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as staged:
        temporary = Path(staged.name)
        try:
            staged.write(text)
            staged.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
