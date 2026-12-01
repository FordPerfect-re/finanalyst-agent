"""Calculate annual financial metrics from structured Data Engine rows."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from itertools import pairwise

Amounts = Mapping[str, int | None]
IncomeRow = tuple[str, str, Amounts, str]
BalanceRow = tuple[str, Amounts, str]
CashFlowRow = tuple[str | None, str, Amounts, str]
_ONE_DAY = timedelta(days=1)


@dataclass(frozen=True)
class MetricResult:
    """A decimal ratio or currency amount, or an unavailable reason code."""

    value: Decimal | None = None
    unavailable_reason: str | None = None


_MISSING_INPUT = MetricResult(unavailable_reason="missing_input")


@dataclass(frozen=True)
class AnnualMetrics:
    period_start: date
    period_end: date
    revenue_growth: MetricResult
    net_income_growth: MetricResult
    gross_profit_margin: MetricResult
    operating_margin: MetricResult
    net_profit_margin: MetricResult
    roe: MetricResult
    roa: MetricResult
    current_ratio: MetricResult = _MISSING_INPUT
    debt_ratio: MetricResult = _MISSING_INPUT
    asset_turnover: MetricResult = _MISSING_INPUT
    free_cash_flow: MetricResult = _MISSING_INPUT
    operating_cash_flow_to_net_income: MetricResult = _MISSING_INPUT
    capex_intensity: MetricResult = _MISSING_INPUT


@dataclass(frozen=True)
class RevenueCagr:
    first_period_end: date | None
    last_period_end: date | None
    years: int | None
    result: MetricResult


@dataclass(frozen=True)
class FinancialMetrics:
    annual: tuple[AnnualMetrics, ...]
    revenue_cagr: RevenueCagr


def calculate_financial_metrics(
    income_statement: Iterable[IncomeRow],
    balance_sheet: Iterable[BalanceRow],
    cash_flow: Iterable[CashFlowRow] = (),
    *,
    week_based: bool = False,
) -> FinancialMetrics:
    """Return annual metrics by income-statement period, oldest first, plus CAGR.

    Pass the Data Engine's tuple rows for one company and currency, with amounts
    in integer dollars. Income and cash flow periods use inclusive ISO dates and
    span one calendar year each by default. With week_based, periods span 52
    or 53 whole weeks on a consistent fiscal weekday. Cash flow
    amounts are used for the matching full income period. Balance dates are
    point-in-time ISO dates. The cash flow statement is optional.

    Growth is (current - prior) / prior for an adjacent full year with a positive
    base. Margins divide reported gross profit, operating income or net income
    by same-year revenue. ROE and ROA divide net income by the simple average
    of the opening and closing equity or assets. Opening balances are looked up
    on the calendar day before the income period starts.

    CAGR is (last revenue / first revenue) ** (1 / elapsed fiscal years) - 1.
    It requires at least two comparable endpoint years, positive first revenue
    and nonnegative last revenue. Intermediate years may be absent.

    Current ratio is closing current assets over current liabilities. Debt ratio
    is closing total liabilities over total assets. Asset turnover is annual
    revenue over the average of the opening and closing total assets.

    Free cash flow is operating cash flow less cash paid to acquire PP&E, in
    dollars, excluding assets acquired through noncash leases. CapEx intensity
    divides the same cash payment by revenue. The payment amount must be
    nonnegative. Operating cash flow divided by net income requires positive
    net income and preserves the sign of operating cash flow.

    Missing amounts (absent keys or None) and unsuitable denominators yield
    unavailable results for affected metrics. Invalid dates, nonannual or
    overlapping periods, and duplicate dates in a statement raise ValueError.
    Ratios use a 28-digit Decimal context. Free cash flow is a Decimal amount
    in the input currency.
    """
    income_by_end = _annual_amounts_by_end(income_statement, "income", week_based=week_based)
    cash_by_end = _annual_amounts_by_end(cash_flow, "cash flow", week_based=week_based)
    balances_by_date = {}
    for as_of_iso, amounts, _ in balance_sheet:
        as_of = date.fromisoformat(as_of_iso)
        if as_of in balances_by_date:
            raise ValueError(f"Duplicate balance sheet date: {as_of}")
        balances_by_date[as_of] = amounts

    annual = []
    with localcontext(Context(prec=28, rounding=ROUND_HALF_EVEN)):
        for end, (start, amounts) in income_by_end.items():
            opening_date = start - _ONE_DAY
            prior_period = income_by_end.get(opening_date)
            prior = prior_period[1] if prior_period is not None else None
            opening = balances_by_date.get(opening_date, {})
            closing = balances_by_date.get(end, {})
            revenue = amounts.get("revenue")
            net_income = amounts.get("net_income")
            cash_start, cash = cash_by_end.get(end, (start, {}))
            if cash_start != start:
                raise ValueError(f"Cash flow and income statement periods disagree for {end}")
            operating_cash_flow = cash.get("operating_cash_flow")
            free_cash_flow, capex_intensity = _cash_capex_metrics(
                operating_cash_flow, cash.get("capital_expenditures"), revenue
            )
            annual.append(
                AnnualMetrics(
                    period_start=start,
                    period_end=end,
                    revenue_growth=_growth(revenue, prior, "revenue"),
                    net_income_growth=_growth(net_income, prior, "net_income"),
                    gross_profit_margin=_ratio(amounts.get("gross_profit"), revenue),
                    operating_margin=_ratio(amounts.get("operating_income"), revenue),
                    net_profit_margin=_ratio(net_income, revenue),
                    roe=_ratio_to_average_balance(net_income, opening, closing, "stockholders_equity"),
                    roa=_ratio_to_average_balance(net_income, opening, closing, "assets"),
                    current_ratio=_ratio(
                        closing.get("current_assets"), closing.get("current_liabilities")
                    ),
                    debt_ratio=_ratio(closing.get("liabilities"), closing.get("assets")),
                    asset_turnover=_ratio_to_average_balance(revenue, opening, closing, "assets"),
                    free_cash_flow=free_cash_flow,
                    operating_cash_flow_to_net_income=_cash_flow_to_net_income(
                        operating_cash_flow, net_income
                    ),
                    capex_intensity=capex_intensity,
                )
            )
        cagr = _revenue_cagr(list(income_by_end), income_by_end, week_based=week_based)
    return FinancialMetrics(tuple(annual), cagr)


def _annual_amounts_by_end(
    rows: Iterable[CashFlowRow], statement: str, *, week_based: bool = False,
) -> dict[date, tuple[date, Amounts]]:
    """Index nonoverlapping full-year periods in chronological order."""
    by_end = {}
    for start_iso, end_iso, amounts, _ in rows:
        if start_iso is None:
            raise ValueError(f"Missing start date for {statement} period ending {end_iso}")
        start = date.fromisoformat(start_iso)
        end = date.fromisoformat(end_iso)
        if start == date.min or end == date.max:
            raise ValueError(f"{statement.capitalize()} period has an unsupported date: {start_iso} to {end_iso}")
        next_day = end + _ONE_DAY
        full_year = ((next_day - start).days in (364, 371) if week_based
                     else (next_day.year, next_day.month, next_day.day) == (start.year + 1, start.month, start.day))
        if not full_year:
            raise ValueError(f"Expected a full annual {statement} period: {start_iso} to {end_iso}")
        if end in by_end:
            raise ValueError(f"Duplicate {statement} statement date: {end}")
        by_end[end] = (start, amounts)

    ends = sorted(by_end)
    if week_based and len({end.weekday() for end in ends}) > 1:
        raise ValueError(f"Inconsistent fiscal weekday in {statement} periods")
    for previous_end, end in pairwise(ends):
        if by_end[end][0] <= previous_end:
            raise ValueError(f"Overlapping annual {statement} period ending {end}")
    return {end: by_end[end] for end in ends}


def _ratio(numerator: int | None, denominator: int | None) -> MetricResult:
    if numerator is None or denominator is None:
        return _MISSING_INPUT
    if denominator == 0:
        return MetricResult(unavailable_reason="zero_denominator")
    return MetricResult(Decimal(numerator) / denominator)


def _growth(current: int | None, prior: Amounts | None, metric: str) -> MetricResult:
    if prior is None:
        return MetricResult(unavailable_reason="missing_prior_year")
    base = prior.get(metric)
    if current is None or base is None:
        return _MISSING_INPUT
    if base < 0:
        return MetricResult(unavailable_reason="negative_base")
    return _ratio(current - base, base)


def _ratio_to_average_balance(
    numerator: int | None, opening: Amounts, closing: Amounts, metric: str
) -> MetricResult:
    start_value = opening.get(metric)
    end_value = closing.get(metric)
    if start_value is None:
        return MetricResult(unavailable_reason="missing_opening_balance")
    if end_value is None:
        return MetricResult(unavailable_reason="missing_closing_balance")
    return _ratio(None if numerator is None else 2 * numerator, start_value + end_value)


def _cash_capex_metrics(
    operating_cash_flow: int | None, cash_capex: int | None, revenue: int | None
) -> tuple[MetricResult, MetricResult]:
    if cash_capex is None:
        return _MISSING_INPUT, _MISSING_INPUT
    if cash_capex < 0:
        invalid_capex = MetricResult(unavailable_reason="negative_capex")
        return invalid_capex, invalid_capex
    free_cash_flow = _MISSING_INPUT
    if operating_cash_flow is not None:
        free_cash_flow = MetricResult(Decimal(operating_cash_flow - cash_capex))
    return free_cash_flow, _ratio(cash_capex, revenue)


def _cash_flow_to_net_income(
    operating_cash_flow: int | None, net_income: int | None
) -> MetricResult:
    if net_income is not None and net_income <= 0:
        reason = "zero_denominator" if net_income == 0 else "negative_net_income"
        return MetricResult(unavailable_reason=reason)
    return _ratio(operating_cash_flow, net_income)


def _revenue_cagr(
    ends: list[date], income_by_end: Mapping[date, tuple[date, Amounts]], *, week_based: bool = False,
) -> RevenueCagr:
    first = ends[0] if ends else None
    last = ends[-1] if ends else None
    if first is None or last is None or first == last:
        return RevenueCagr(first, last, None, MetricResult(unavailable_reason="insufficient_years"))
    first_start, first_amounts = income_by_end[first]
    last_start, last_amounts = income_by_end[last]
    if last.year == first.year or (
        not week_based and (first_start.month, first_start.day) != (last_start.month, last_start.day)
    ):
        return RevenueCagr(first, last, None, MetricResult(unavailable_reason="incomparable_periods"))

    years = last.year - first.year
    first_revenue = first_amounts.get("revenue")
    last_revenue = last_amounts.get("revenue")
    if first_revenue is None or last_revenue is None:
        result = _MISSING_INPUT
    elif first_revenue == 0:
        result = MetricResult(unavailable_reason="zero_denominator")
    elif first_revenue < 0 or last_revenue < 0:
        result = MetricResult(unavailable_reason="negative_revenue_endpoint")
    else:
        ratio = Decimal(last_revenue) / first_revenue
        result = MetricResult(ratio ** (Decimal(1) / years) - 1)
    return RevenueCagr(first, last, years, result)
