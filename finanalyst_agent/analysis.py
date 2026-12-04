"""Financial analysis service and its versioned JSON representation."""

from dataclasses import dataclass
from datetime import date

from .edgar import (
    BALANCE_SHEET_TAGS,
    CASH_FLOW_TAGS,
    INCOME_STATEMENT_TAGS,
    REVENUE_UNIT,
    AnnualStatements,
    _actual_period_kind,
    fetch_msft_annual_statements,
    fetch_annual_statements,
    filing_index_url,
)
from .financial_engine import FinancialMetrics, MetricResult, calculate_financial_metrics
from .issuers import ALPHABET, MSFT, Issuer, resolve_issuer


_ANNUAL_DEFINITIONS = {
    "revenue_growth": (
        "fraction",
        "(revenue - prior revenue) / prior revenue, with an adjacent full year and positive prior revenue",
    ),
    "net_income_growth": (
        "fraction",
        "(net income - prior net income) / prior net income, with an adjacent full year and positive prior net income",
    ),
    "gross_profit_margin": ("fraction", "reported gross profit / same-year revenue"),
    "operating_margin": ("fraction", "operating income / same-year revenue"),
    "net_profit_margin": ("fraction", "net income / same-year revenue"),
    "roe": ("fraction", "net income / mean of opening and closing stockholders' equity"),
    "roa": ("fraction", "net income / mean of opening and closing total assets"),
    "current_ratio": ("multiple", "closing current assets / closing current liabilities"),
    "debt_ratio": ("fraction", "closing total liabilities / closing total assets"),
    "asset_turnover": ("multiple", "revenue / mean of opening and closing total assets"),
    "free_cash_flow": (
        "USD",
        "operating cash flow - cash paid to acquire PP&E, using the nonnegative payment amount "
        "and excluding assets acquired through noncash leases",
    ),
    "operating_cash_flow_to_net_income": ("multiple", "operating cash flow / positive same-year net income"),
    "capex_intensity": ("fraction", "nonnegative cash payments to acquire PP&E / same-year revenue"),
}
_CAGR_DEFINITION = (
    "fraction",
    "(last revenue / first revenue) ** (1 / elapsed fiscal years) - 1, "
    "with comparable annual endpoints, positive first revenue and nonnegative last revenue",
)


@dataclass(frozen=True)
class FinancialAnalysis:
    """Validated SEC statement rows and native Decimal results for one issuer."""

    statements: AnnualStatements
    metrics: FinancialMetrics
    issuer: Issuer = MSFT

    def to_dict(self) -> dict:
        """Return JSON-ready schema v1 with the full calculated precision.

        USD amounts are JSON integers. Fractions and multiples are exact
        decimal strings. Display a fraction of 0.15 as 15% and a multiple
        of 1.2 as 1.2x. Unavailable values are None with a reason code.
        Facts retain their SEC accession and either a duration or an as-of date.
        For average balances, opening means the day before the period start and
        closing means the period end. CAGR records the two source period ends.
        """
        cagr = self.metrics.revenue_cagr
        definitions = {**_ANNUAL_DEFINITIONS, "revenue_cagr": _CAGR_DEFINITION}
        if self.issuer == ALPHABET:
            definitions["gross_profit_margin"] = ("fraction", "(reported revenue - reported cost of revenue) / revenue")
        return {
            "schema_version": 1,
            "company": {"ticker": self.issuer.ticker, "cik": self.issuer.cik},
            "sources": {"submissions_url": self.issuer.submissions_url, "company_facts_url": self.issuer.company_facts_url},
            "facts": _serialize_facts(self.statements, self.issuer),
            "annual_metrics": [
                {
                    "fiscal_year": self.statements.fiscal_years.get(row.period_end.isoformat(), row.period_end.year),
                    "period_start": row.period_start.isoformat(),
                    "period_end": row.period_end.isoformat(),
                    "metrics": {
                        name: _serialize_metric(getattr(row, name), unit)
                        for name, (unit, _) in _ANNUAL_DEFINITIONS.items()
                    },
                }
                for row in self.metrics.annual
            ],
            "revenue_cagr": {
                "first_period_end": cagr.first_period_end.isoformat() if cagr.first_period_end else None,
                "last_period_end": cagr.last_period_end.isoformat() if cagr.last_period_end else None,
                "years": cagr.years,
                **_serialize_metric(cagr.result, _CAGR_DEFINITION[0]),
            },
            "metric_definitions": {
                name: {"unit": unit, "formula": formula}
                for name, (unit, formula) in definitions.items()
            },
        }


def analyze_msft(user_agent: str) -> FinancialAnalysis:
    """Fetch the latest three MSFT fiscal years and analyze them as one report."""
    return analyze_msft_statements(fetch_msft_annual_statements(user_agent))


def analyze_msft_statements(statements: AnnualStatements) -> FinancialAnalysis:
    """Analyze previously validated MSFT statement rows without fetching data."""
    return analyze_company_statements(MSFT, statements)


def analyze_company(symbol: str, user_agent: str) -> FinancialAnalysis:
    """Analyze a supported issuer, consolidating Alphabet share-class aliases."""
    issuer = resolve_issuer(symbol, user_agent=user_agent)
    return analyze_issuer(issuer, user_agent)


def analyze_issuer(issuer: Issuer, user_agent: str) -> FinancialAnalysis:
    if issuer == MSFT:
        return analyze_msft(user_agent)
    return analyze_company_statements(issuer, fetch_annual_statements(issuer, user_agent))


def analyze_company_statements(issuer: Issuer, statements: AnnualStatements) -> FinancialAnalysis:
    """Apply the common financial engine to reported inputs for this issuer."""
    income = statements.income_statement
    if issuer == ALPHABET:
        income = [
            (start, end, {**values, "gross_profit": values["revenue"] - values["cost_of_revenue"]}, accession)
            for start, end, values, accession in income
        ]
    week_based = issuer.week_based
    if issuer.year_end is None:
        kinds = {_actual_period_kind(date.fromisoformat(start), date.fromisoformat(end))
                 for start, end, _, _ in income}
        if len(kinds) != 1 or None in kinds:
            raise ValueError("Annual calendar changed within the selected window.")
        week_based = kinds == {"weekly"}
    metrics = calculate_financial_metrics(income, statements.balance_sheet, statements.cash_flow,
                                          week_based=week_based)
    return FinancialAnalysis(statements, metrics, issuer)


def _serialize_facts(statements: AnnualStatements, issuer: Issuer) -> list[dict]:
    balances = [(None, end, values, accession) for end, values, accession in statements.balance_sheet]
    groups = (
        ("income_statement", statements.income_statement, INCOME_STATEMENT_TAGS),
        ("balance_sheet", balances, BALANCE_SHEET_TAGS),
        ("cash_flow", statements.cash_flow, CASH_FLOW_TAGS),
    )
    facts = []
    for statement, rows, tags in groups:
        for start, end, values, accession in rows:
            period = {"as_of_date": end} if start is None else {"period_start": start, "period_end": end}
            index_url = filing_index_url(accession, issuer)
            for name, amount in values.items():
                facts.append({
                    "statement": statement,
                    "fiscal_year": statements.fiscal_years.get(end, int(end[:4])),
                    **period,
                    "metric": name,
                    "value": amount,
                    "unit": REVENUE_UNIT,
                    "xbrl_tag": f"us-gaap:{statements.fact_tags.get((accession, name), tags[name])}",
                    "accession": accession,
                    "filing_index_url": index_url,
                })
    return facts


def _serialize_metric(result: MetricResult, unit: str) -> dict:
    value: int | str | None = None
    if result.value is not None:
        if unit == "USD":
            value = int(result.value)
            if value != result.value:
                raise ValueError(f"Expected an integer USD amount, got {result.value}")
        else:
            value = format(result.value, "f")
    return {"value": value, "unavailable_reason": result.unavailable_reason}
