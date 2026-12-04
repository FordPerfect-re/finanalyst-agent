"""Check typed financial claims against the task's SEC evidence before rendering."""

import json
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, DecimalException, ROUND_HALF_EVEN, ROUND_HALF_UP

from . import edgar
from .analysis import _ANNUAL_DEFINITIONS, analyze_company_statements
from .issuers import ALPHABET, MSFT, Issuer
from .research_plan import METRICS, ResearchPlan


_REPORT_UNITS = {
    "USD": {"USD": Decimal(1), "USD_thousand": Decimal(1_000), "USD_million": Decimal(1_000_000),
            "USD_100m": Decimal(100_000_000), "USD_billion": Decimal(1_000_000_000)},
    "fraction": {"fraction": Decimal(1), "percent": Decimal("0.01")},
    "multiple": {"multiple": Decimal(1)},
}
_MONEY_LABELS = {"USD": "美元（USD）", "USD_thousand": "千美元（USD）", "USD_million": "百万美元（USD）",
                 "USD_100m": "亿美元（USD）", "USD_billion": "十亿美元（USD）"}
_PRIOR_YEAR_METRICS = {"revenue_growth", "net_income_growth", "roe", "roa", "asset_turnover"}
_CHANGES = ("net_income", "operating_cash_flow", "capital_expenditures", "free_cash_flow")
_MISSING_LABELS = {
    "missing_prior_year": {"revenue_growth": "缺少上一财年营业收入", "net_income_growth": "缺少上一财年净利润"},
    "missing_opening_balance": {"roe": "缺少期初股东权益余额", "roa": "缺少期初资产余额",
                                "asset_turnover": "缺少期初资产余额"},
}
_OTHER_REASONS = {
    "missing_input": "所需财务输入缺失", "missing_closing_balance": "期末余额缺失",
    "negative_base": "基期为负", "zero_denominator": "分母为零", "negative_net_income": "净利润为负",
    "negative_capex": "现金资本支出符号不符",
    "missing_reported_fact": "缺少口径一致的已申报事实",
}


@dataclass(frozen=True)
class Evidence:
    filings: dict[int, str]
    values: dict[tuple[int, str], tuple[Decimal | None, str, str | None]]
    periods: dict[int, tuple[str, str]] = field(default_factory=dict)
    issuer: Issuer = MSFT


@dataclass(frozen=True)
class VerifiedAnalysis:
    evidence: Evidence
    years: tuple[int, ...]
    payload: dict


@dataclass(frozen=True)
class Claim:
    metric: str
    year: int
    value: Decimal | None
    unit: str
    accessions: tuple[str, ...]
    missing_reason: str | None = None
    from_year: int | None = None


def _value(value, unit: str) -> Decimal | None:
    if value is None:
        return None
    if type(value) is not (int if unit == "USD" else str):
        raise ValueError("Invalid source number type.")
    result = Decimal(value)
    if not result.is_finite():
        raise ValueError("Invalid source number.")
    return result


def read_evidence(payload: dict, issuer: Issuer = MSFT) -> Evidence:
    """Check schema identity, periods and provenance using the canonical financial data."""
    if (type(payload["schema_version"]) is not int or payload["schema_version"] != 1
            or payload["company"] != {"ticker": issuer.ticker, "cik": issuer.cik}):
        raise ValueError("Unexpected analysis identity.")
    if payload["sources"] != {"submissions_url": issuer.submissions_url, "company_facts_url": issuer.company_facts_url}:
        raise ValueError("Unexpected SEC sources.")
    statements = edgar.reported_tags(issuer)
    dynamic = issuer.year_end is None
    years = {}
    for row in payload["annual_metrics"]:
        year = row["fiscal_year"]
        if type(year) is not int or year in years:
            raise ValueError("Invalid annual metric period.")
        start, end = (date.fromisoformat(row[key]) for key in ("period_start", "period_end"))
        valid_period = (
            year in (end.year - 1, end.year) and edgar._actual_period_kind(start, end)
            if dynamic else (start, end) == (issuer.fiscal_start(year), issuer.fiscal_end(year))
        )
        if not valid_period:
            raise ValueError("Invalid annual metric period.")
        years[year] = row
    if not years:
        raise ValueError("No annual data.")

    filings = {}
    values = {}
    for fact in payload["facts"]:
        year, statement, metric, accession = (fact[key] for key in ("fiscal_year", "statement", "metric", "accession"))
        row = years[year]
        tags = statements[statement][metric]
        matches_period = (
            fact["as_of_date"] == row["period_end"] if statement == "balance_sheet"
            else (fact["period_start"], fact["period_end"]) == (row["period_start"], row["period_end"])
        )
        if (type(year) is not int or not matches_period or fact["xbrl_tag"] not in {f"us-gaap:{tag}" for tag in tags}
                or fact["unit"] != "USD"
                or not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession)
                or fact["filing_index_url"] != edgar.filing_index_url(accession, issuer)
                or filings.setdefault(year, accession) != accession
                or (year, metric) in values or fact["value"] is None):
            raise ValueError("Invalid filing provenance or financial fact.")
        values[year, metric] = (_value(fact["value"], "USD"), "USD", None)

    expected_facts = {(year, key) for year in years for tags in statements.values() for key in tags}
    if not dynamic and set(values) != expected_facts:
        raise ValueError("Missing filing facts.")
    if filings.keys() != years.keys() or len(set(filings.values())) != len(years):
        raise ValueError("Expected one distinct 10-K per fiscal year.")
    recalculated = _recalculate(issuer, statements, years, filings, values)
    for year, row in years.items():
        if set(row["metrics"]) != _ANNUAL_DEFINITIONS.keys():
            raise ValueError("Unexpected annual metric fields.")
        for metric, data in row["metrics"].items():
            unit = _ANNUAL_DEFINITIONS[metric][0]
            value = _value(data["value"], unit)
            reason = data["unavailable_reason"]
            expected = getattr(recalculated[year], metric)
            if (value, reason) != (expected.value, expected.unavailable_reason):
                raise ValueError("Metric is inconsistent with its underlying SEC facts.")
            if (value is not None and reason is not None
                    or value is None and metric not in _MISSING_LABELS.get(reason, {}) and reason not in _OTHER_REASONS):
                raise ValueError("Invalid missing-data status.")
            values[year, metric] = (value, unit, reason)
        if issuer == ALPHABET:
            values[year, "gross_profit"] = (values[year, "revenue"][0] - values[year, "cost_of_revenue"][0], "USD", None)
    for key in expected_facts - values.keys():
        values[key] = (None, "USD", "missing_reported_fact")
    periods = {year: (row["period_start"], row["period_end"]) for year, row in years.items()}
    return Evidence(filings, values, periods, issuer)


def _recalculate(issuer, statements, years, filings, values):
    income, balance, cash = [], [], []
    for year in sorted(years, reverse=True):
        start, end = years[year]["period_start"], years[year]["period_end"]
        accession = filings[year]
        for statement, rows in (("income_statement", income), ("balance_sheet", balance), ("cash_flow", cash)):
            amounts = {metric: int(values[year, metric][0]) for metric in statements[statement]
                       if (year, metric) in values}
            row = (end, amounts, accession) if statement == "balance_sheet" else (start, end, amounts, accession)
            rows.append(row)
    result = analyze_company_statements(issuer, edgar.AnnualStatements(income, balance, cash)).metrics
    years_by_end = {row["period_end"]: year for year, row in years.items()}
    return {years_by_end[row.period_end.isoformat()]: row for row in result.annual}


def select_years(plan: ResearchPlan, evidence: Evidence) -> tuple[int, ...]:
    if plan.fiscal_years:
        if not set(plan.fiscal_years) <= evidence.filings.keys():
            raise ValueError("Requested fiscal years are unavailable.")
        return plan.fiscal_years
    years = tuple(sorted(evidence.filings))
    return (years[-1],) if plan.task_type == "query" and plan.delivery == "answer" else years


def _claim_keys(plan: ResearchPlan, years: tuple[int, ...]):
    for year in years:
        for metric in plan.metrics:
            yield metric, year, None
    if plan.reconcile and len(years) > 1:
        for metric in _CHANGES:
            yield metric, years[-1], years[0]


def _expected(evidence: Evidence, metric: str, year: int, from_year: int | None):
    value, unit, reason = evidence.values[year, metric]
    filing_years = [year]
    if from_year is not None:
        opening, _, opening_reason = evidence.values[from_year, metric]
        if value is not None and opening is not None:
            value -= opening
        else:
            value, reason = None, reason or opening_reason
        filing_years.insert(0, from_year)
    elif metric in _PRIOR_YEAR_METRICS and value is not None and year - 1 in evidence.filings:
        filing_years.insert(0, year - 1)
    return value, unit, reason, tuple(evidence.filings[filing_year] for filing_year in filing_years)


def _display_value(value: Decimal | None, source_unit: str, display_unit: str) -> Decimal | None:
    if value is None:
        return None
    return value / _REPORT_UNITS[source_unit][display_unit]


def matches_value(reported: Decimal, unit: str, source: Decimal, source_unit: str) -> bool:
    """Accept exact conversion or standard nearest hundredth in a scaled display unit."""
    if not isinstance(reported, Decimal) or not reported.is_finite() or unit not in _REPORT_UNITS.get(source_unit, {}):
        return False
    try:
        exact = _display_value(source, source_unit, unit)
        if reported == exact:
            return True
        return unit != "USD" and any(reported == exact.quantize(Decimal("0.01"), rounding=method)
                                     for method in (ROUND_HALF_EVEN, ROUND_HALF_UP))
    except DecimalException:
        return False


def build_claims(plan: ResearchPlan, years: tuple[int, ...], evidence: Evidence) -> tuple[Claim, ...]:
    claims = []
    for metric, year, from_year in _claim_keys(plan, years):
        value, unit, reason, sources = _expected(evidence, metric, year, from_year)
        display_unit = {"USD": plan.money_unit, "fraction": "percent", "multiple": "multiple"}[unit]
        displayed = _display_value(value, unit, display_unit)
        if displayed is not None and unit != "USD":
            displayed = displayed.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN)
        claims.append(Claim(metric, year, displayed, display_unit, sources, reason, from_year))
    return tuple(claims)


def verify_claims(plan: ResearchPlan, years: tuple[int, ...], evidence: Evidence, claims: tuple[Claim, ...]) -> tuple[str, ...]:
    if any(not isinstance(claim, Claim) for claim in claims):
        return ("unsupported_claim",)
    if any(type(claim.year) is not int or (claim.from_year is not None and type(claim.from_year) is not int)
           for claim in claims):
        return ("fiscal_year",)
    keys = [(claim.metric, claim.year, claim.from_year) for claim in claims]
    if len(keys) != len(set(keys)) or set(keys) != set(_claim_keys(plan, years)):
        return ("claim_coverage",)

    issues = set()
    for claim in claims:
        value, unit, reason, sources = _expected(evidence, claim.metric, claim.year, claim.from_year)
        expected_unit = {"USD": plan.money_unit, "fraction": "percent", "multiple": "multiple"}[unit]
        if claim.unit != expected_unit:
            issues.add("claim_unit")
        if claim.accessions != sources:
            issues.add("claim_source")
        if reason != claim.missing_reason or (value is None) != (claim.value is None):
            issues.add("claim_missing")
        if value is not None and claim.value is not None and not matches_value(claim.value, claim.unit, value, unit):
            issues.add("claim_amount")
    return tuple(sorted(issues))


def _number(value: Decimal) -> str:
    return format(value, ",f")


def _cell(claim: Claim) -> str:
    if claim.value is None:
        reason = _MISSING_LABELS.get(claim.missing_reason, {}).get(claim.metric) or _OTHER_REASONS.get(claim.missing_reason)
        if claim.missing_reason == "missing_prior_year":
            reason = reason.replace("上一财年", f" FY{claim.year - 1} ")
        return f"无法计算（{reason}）"
    return _number(claim.value) + {"percent": "%", "multiple": " 倍"}.get(claim.unit, "")


def render_answer(plan: ResearchPlan, years: tuple[int, ...], evidence: Evidence, claims: tuple[Claim, ...], *,
                  include_periods: bool = False) -> str:
    if plan.response_format == "revenue_json":
        claim = claims[0]
        amount = int(claim.value) if claim.value is not None else None
        return json.dumps({"fiscal_year": claim.year, "revenue_usd": amount, "accession": claim.accessions[0]})

    annual = {(claim.metric, claim.year): claim for claim in claims if claim.from_year is None}
    title = evidence.issuer.display_name
    if not include_periods and evidence.issuer == MSFT:
        title += "｜完整财年截至 6 月 30 日"
    header = [title, f"金额单位为{_MONEY_LABELS[plan.money_unit]}。",
              "", "| 指标 | " + " | ".join(f"FY{year}" for year in years) + " |",
              "| --- | " + " | ".join("---:" for _ in years) + " |"]
    if include_periods:
        header.append("| 财务期间 | " + " | ".join(" 至 ".join(evidence.periods[year]) for year in years) + " |")
    for metric in plan.metrics:
        header.append("| " + METRICS[metric][0] + " | " + " | ".join(_cell(annual[metric, year]) for year in years) + " |")
    if evidence.issuer == ALPHABET and {"gross_profit", "gross_profit_margin"}.intersection(plan.metrics):
        header += ["", "Alphabet 毛利润为申报营业收入减申报营业成本，毛利率以该差额除以收入。"]

    changes = {claim.metric: claim for claim in claims if claim.from_year is not None}
    if changes:
        period = f"FY{years[0]} 至 FY{years[-1]}"
        header += ["", *_observations(annual, years), "",
                   f"{period} 变动（{_MONEY_LABELS[plan.money_unit]}）"]
        for metric in _CHANGES:
            value = changes[metric].value
            movement = f"增加 {_number(value)}" if value > 0 else f"减少 {_number(-value)}" if value < 0 else "持平"
            header.append(f"- {METRICS[metric][0]}{movement}。")
        header += ["", *reconciliation_notes(claims)]

    header += ["", "SEC 10-K 来源"]
    sources = {accession for claim in claims for accession in claim.accessions}
    for year, accession in sorted(evidence.filings.items()):
        if year in years or accession in sources:
            header.append(f"- FY{year} [{accession}]({edgar.filing_index_url(accession, evidence.issuer)})")
    return "\n".join(header)


def reconciliation_notes(claims: tuple[Claim, ...]) -> tuple[str, ...]:
    changes = {claim.metric: claim for claim in claims if claim.from_year is not None}
    if not changes:
        return ()
    return (
        "净利润采用权责发生制。自由现金流等于经营现金流减现金资本支出。",
        f"这两个财年之间，经营现金流变动 {_cell(changes['operating_cash_flow'])} 减去现金资本支出变动 "
        f"{_cell(changes['capital_expenditures'])}，等于自由现金流变动 {_cell(changes['free_cash_flow'])}。",
    )


def _observations(annual, years: tuple[int, ...]):
    for metric in ("gross_profit_margin", "operating_margin"):
        first, last = (annual.get((metric, year)) for year in (years[0], years[-1]))
        if first is not None and last is not None and first.value is not None and last.value is not None:
            direction = "上升" if first.value < last.value else "下降" if first.value > last.value else "持平"
            yield f"期初至期末，{METRICS[metric][0]}{direction}。"
    ratios = [annual.get(("operating_cash_flow_to_net_income", year)) for year in years]
    if all(ratio is not None and ratio.value is not None and ratio.value > 1 for ratio in ratios):
        yield "各财年的经营现金流均超过净利润。"
