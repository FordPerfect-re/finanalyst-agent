"""Read supported issuers' annual filings and consolidated financial facts."""

import gzip
import json
import re
import zlib
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from email.utils import parsedate_to_datetime
from http.client import HTTPException
from ssl import SSLError
from threading import Lock
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .issuers import ALPHABET, MSFT, Issuer

MSFT_CIK = MSFT.cik
SUBMISSIONS_URL = MSFT.submissions_url
COMPANY_FACTS_URL = MSFT.company_facts_url
REVENUE_TAG = "RevenueFromContractWithCustomerExcludingAssessedTax"
REVENUE_UNIT = "USD"
_TOTAL_REVENUE_TAG = "Revenues"
_NET_SALES_TAG = "SalesRevenueNet"
_OTHER_INCOME_TAG = "OtherIncome"
INCOME_STATEMENT_TAGS = {
    "revenue": REVENUE_TAG,
    "cost_of_revenue": "CostOfGoodsAndServicesSold",
    "gross_profit": "GrossProfit",
    "operating_income": "OperatingIncomeLoss",
    "net_income": "NetIncomeLoss",
}
BALANCE_SHEET_TAGS = {
    "assets": "Assets",
    "liabilities": "Liabilities",
    "stockholders_equity": "StockholdersEquity",
    "current_assets": "AssetsCurrent",
    "current_liabilities": "LiabilitiesCurrent",
    "cash_and_cash_equivalents": "CashAndCashEquivalentsAtCarryingValue",
}
CASH_FLOW_TAGS = {
    "operating_cash_flow": "NetCashProvidedByUsedInOperatingActivities",
    "investing_cash_flow": "NetCashProvidedByUsedInInvestingActivities",
    "financing_cash_flow": "NetCashProvidedByUsedInFinancingActivities",
    "capital_expenditures": "PaymentsToAcquirePropertyPlantAndEquipment",
}
_SEC_LOCK = Lock()
_next_request = 0.0
_retry_until = 0.0
_retry_code = "sec_rate_limited"
_MAX_RETRY_DELAY = 5.0
_DYNAMIC_TAGS = {
    "revenue": (_TOTAL_REVENUE_TAG, REVENUE_TAG),
    "cost_of_revenue": ("CostOfRevenue", "CostOfGoodsAndServicesSold", "CostOfGoodsSold"),
}


class IssuerNotAdapted(ValueError):
    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


_SEC_MESSAGES = {
    "sec_configuration": "请配置 SEC 联系姓名或机构和有效邮箱。",
    "sec_forbidden": "SEC 拒绝访问（HTTP 403），请检查联系信息或访问条件。",
    "sec_rate_limited": "SEC 请求受限（HTTP 429），请稍后重试。",
    "sec_service_error": "SEC 服务暂时不可用（HTTP 5xx），请稍后重试。",
    "sec_timeout": "SEC 取数超时。",
    "sec_response": "SEC 返回的数据无法解析或缺少必需字段。",
    "sec_network": "SEC 网络连接中断。",
    "sec_not_found": "SEC 未找到所请求的发行人或文件（HTTP 404）。",
    "sec_http": "SEC 请求返回错误响应。",
}


class SECRequestError(OSError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(_SEC_MESSAGES[code])


def sec_error_code(error: Exception) -> str:
    if isinstance(error, SECRequestError):
        return error.code
    if isinstance(error, HTTPError):
        if error.code >= 500:
            return "sec_service_error"
        return {403: "sec_forbidden", 404: "sec_not_found", 429: "sec_rate_limited"}.get(error.code, "sec_http")
    reason = error.reason if isinstance(error, URLError) else error
    if isinstance(reason, TimeoutError):
        return "sec_timeout"
    if isinstance(reason, (ValueError, EOFError, KeyError, TypeError, RecursionError, gzip.BadGzipFile, zlib.error)):
        return "sec_response"
    return "sec_network"


def _retry_after(value):
    if value:
        try:
            if value.isascii() and value.isdecimal():
                return float(int(value))
            moment = parsedate_to_datetime(value)
            return max(0, (moment.replace(tzinfo=moment.tzinfo or UTC) - datetime.now(UTC)).total_seconds())
        except (ValueError, OverflowError):
            pass
    return 0.0

DurationRow = tuple[str, str, dict[str, int], str]
BalanceRow = tuple[str, dict[str, int], str]


@dataclass(frozen=True)
class AnnualStatements:
    income_statement: list[DurationRow]
    balance_sheet: list[BalanceRow]
    cash_flow: list[DurationRow]
    fact_tags: dict[tuple[str, str], str] = field(default_factory=dict)
    fiscal_years: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class _AnnualFiling:
    start: str
    end: str
    accession: str
    fiscal_year: int | None = None


def latest_annual_filings(recent: dict[str, list[str]]) -> list[tuple[str, str]]:
    """Return up to three (period end, accession number) pairs, newest first."""
    annual_filings = [
        (report_date, accession)
        for form, report_date, accession in zip(
            recent["form"], recent["reportDate"], recent["accessionNumber"], strict=True
        )
        if form == "10-K" and report_date
    ]
    return sorted(annual_filings, reverse=True)[:3]


def fetch_msft_annual_filings(user_agent: str) -> list[tuple[str, str]]:
    submissions = _fetch_json(SUBMISSIONS_URL, user_agent)
    return latest_annual_filings(submissions["filings"]["recent"])


def _fetch_json(url: str, user_agent: str) -> dict:
    global _retry_until, _retry_code
    if (not user_agent.isascii() or not user_agent.isprintable()
            or not re.fullmatch(r".+\s+[^\s@]+@[^\s@]+\.[^\s@]+", user_agent)):
        raise SECRequestError("sec_configuration")
    request = Request(url, headers={"User-Agent": user_agent, "Accept-Encoding": "gzip"})
    for attempt in range(2):
        _wait_for_sec()
        try:
            with urlopen(request, timeout=30) as response:
                if response.headers.get("Content-Encoding") == "gzip":
                    with gzip.GzipFile(fileobj=response) as body:
                        data = json.load(body)
                else:
                    data = json.load(response)
                if not isinstance(data, dict):
                    raise ValueError("Expected SEC JSON object.")
                return data
        except (OSError, HTTPException, EOFError, ValueError, RecursionError, zlib.error) as error:
            code = sec_error_code(error)
            temporary = code in {"sec_rate_limited", "sec_service_error", "sec_timeout"}
            reason = error.reason if isinstance(error, URLError) else error
            temporary |= isinstance(reason, (ConnectionError, HTTPException)) and not isinstance(reason, SSLError)
            delay = 0.5
            if isinstance(error, HTTPError):
                with error:
                    delay = max(delay, _retry_after(error.headers.get("Retry-After") if error.headers else None))
                if temporary:
                    with _SEC_LOCK:
                        until = monotonic() + delay
                        if until > _retry_until:
                            _retry_until, _retry_code = until, code
            if not temporary or attempt or delay > _MAX_RETRY_DELAY:
                raise SECRequestError(code) from None
            if not isinstance(error, HTTPError):
                sleep(delay)


def _wait_for_sec():
    global _next_request
    with _SEC_LOCK:
        now = monotonic()
        if _retry_until - now > _MAX_RETRY_DELAY:
            raise SECRequestError(_retry_code)
        sleep(max(0, max(_next_request, _retry_until) - now))
        _next_request = monotonic() + 0.2


def fetch_msft_annual_revenue(user_agent: str) -> list[tuple[str, str, int, str]]:
    """Return (period start, period end, revenue in USD, accession) rows."""
    return [
        (start, end, values["revenue"], accession)
        for start, end, values, accession in _duration_rows(
            *_fetch_annual_source(user_agent), {"revenue": REVENUE_TAG}
        )
    ]


def fetch_msft_annual_income_statement(user_agent: str) -> list[DurationRow]:
    """Return the five reported USD amounts per fiscal year, newest first."""
    return _income_statement(*_fetch_annual_source(user_agent))


def fetch_msft_annual_balance_sheet(user_agent: str) -> list[BalanceRow]:
    """Return (as-of date, six reported USD amounts, accession) rows."""
    return _balance_sheet(*_fetch_annual_source(user_agent))


def fetch_msft_annual_cash_flow(user_agent: str) -> list[DurationRow]:
    """Return signed net cash flows and the reported cash CapEx payment amount."""
    return _duration_rows(*_fetch_annual_source(user_agent), CASH_FLOW_TAGS)


def fetch_msft_annual_statements(user_agent: str) -> AnnualStatements:
    """Read and validate all three statements from one response per SEC endpoint."""
    filings, us_gaap = _fetch_annual_source(user_agent)
    return AnnualStatements(
        _income_statement(filings, us_gaap),
        _balance_sheet(filings, us_gaap),
        _duration_rows(filings, us_gaap, CASH_FLOW_TAGS),
    )


def reported_tags(issuer: Issuer) -> dict[str, dict[str, tuple[str, ...]]]:
    income = {metric: (tag,) for metric, tag in INCOME_STATEMENT_TAGS.items()}
    if issuer == ALPHABET:
        # Alphabet reports revenue and costs, without a separate gross profit line.
        income.pop("gross_profit")
        income["revenue"] = (_TOTAL_REVENUE_TAG, REVENUE_TAG)
        income["cost_of_revenue"] = ("CostOfRevenue", "CostOfGoodsAndServicesSold")
    groups = {
        "income_statement": income,
        "balance_sheet": {key: (tag,) for key, tag in BALANCE_SHEET_TAGS.items()},
        "cash_flow": {key: (tag,) for key, tag in CASH_FLOW_TAGS.items()},
    }
    if issuer.year_end is None:
        for tags in groups.values():
            for metric in tags.keys() & _DYNAMIC_TAGS.keys():
                tags[metric] = _DYNAMIC_TAGS[metric]
    return groups


def fetch_annual_statements(issuer: Issuer, user_agent: str) -> AnnualStatements:
    """Use the original annual filing and exact consolidated contexts of one issuer."""
    if issuer == MSFT:
        return fetch_msft_annual_statements(user_agent)
    submissions = _fetch_json(issuer.submissions_url, user_agent)
    dynamic = issuer.year_end is None
    if str(submissions.get("cik", "")).zfill(10) != issuer.cik:
        raise ValueError("SEC submissions do not match the requested issuer.")
    if dynamic:
        sic = str(submissions.get("sic", ""))
        if not sic.isdigit() or int(sic) in range(6000, 6800) or int(sic) in range(4900, 5000):
            raise IssuerNotAdapted("industry_not_supported", f"SEC SIC {sic or 'unknown'} requires a sector-specific analysis policy.")
    facts = _fetch_json(issuer.company_facts_url, user_agent)
    if str(facts.get("cik", "")).zfill(10) != issuer.cik:
        raise ValueError("SEC response does not match the requested issuer.")
    if dynamic and "us-gaap" not in facts.get("facts", {}):
        raise IssuerNotAdapted("reporting_basis_not_supported", "Only consolidated US-GAAP USD annual facts are adapted.")
    us_gaap = facts["facts"]["us-gaap"]
    recent = latest_annual_filings(submissions["filings"]["recent"])
    if dynamic:
        recent = _extend_annual_filings(issuer, recent, submissions["filings"].get("files", []), user_agent)
        filings = _actual_annual_filings(recent, us_gaap)
    else:
        filings = _issuer_filings(issuer, recent)
    rows = {"income_statement": [], "balance_sheet": [], "cash_flow": []}
    fact_tags = {}
    tags_by_statement = reported_tags(issuer)
    revenues = _dynamic_revenues(us_gaap, filings) if dynamic else {}
    for filing in filings:
        for statement, metrics in tags_by_statement.items():
            instant = statement == "balance_sheet"
            values = {}
            for metric, candidates in metrics.items():
                if dynamic and metric == "revenue":
                    fact = revenues.get(filing)
                else:
                    fact = _reported_fact(us_gaap, candidates, filing, metric, instant=instant, optional=dynamic)
                if fact is None:
                    continue
                tag, value = fact
                values[metric] = value
                fact_tags[filing.accession, metric] = tag
            if instant:
                if not dynamic:
                    _check_balance(filing, values)
                rows[statement].append((filing.end, values, filing.accession))
            else:
                if statement == "income_statement" and {"gross_profit", "revenue"} <= values.keys():
                    if dynamic and _gross_profit_uses_component(us_gaap, filing, values):
                        del values["gross_profit"]
                        del fact_tags[filing.accession, "gross_profit"]
                    elif "cost_of_revenue" in values:
                        _check_gross_profit(filing.end, filing.accession, values)
                rows[statement].append((filing.start, filing.end, values, filing.accession))
    fiscal_years = {filing.end: filing.fiscal_year for filing in filings if filing.fiscal_year is not None}
    return AnnualStatements(**rows, fact_tags=fact_tags, fiscal_years=fiscal_years)


def _extend_annual_filings(issuer, recent, files, user_agent):
    annual = dict(recent)
    for item in sorted(files, key=lambda item: item["filingTo"], reverse=True)[:3]:
        if len(annual) >= 3:
            break
        name = item["name"]
        if not re.fullmatch(rf"CIK{issuer.cik}-submissions-\d+\.json", name):
            raise ValueError("Invalid SEC submission archive name.")
        try:
            history = _fetch_json(f"https://data.sec.gov/submissions/{name}", user_agent)
        except (OSError, EOFError):
            if not annual:
                raise
            break
        for end, accession in latest_annual_filings(history):
            annual.setdefault(end, accession)
    return sorted(annual.items(), reverse=True)[:3]


def _actual_period_kind(start: date, end: date) -> str | None:
    next_day = end + timedelta(days=1)
    if (next_day.year, next_day.month, next_day.day) == (start.year + 1, start.month, start.day):
        return "calendar"
    if (next_day - start).days in (364, 371):
        return "weekly"
    return None


def _actual_annual_filings(recent, us_gaap):
    tags = (*_DYNAMIC_TAGS["revenue"], "NetIncomeLoss", CASH_FLOW_TAGS["operating_cash_flow"])
    filings = []
    used_years = set()
    for end, accession in recent:
        end_date = date.fromisoformat(end)
        durations = {
            (fact["start"], fact["fy"])
            for tag in tags
            for fact in us_gaap.get(tag, {}).get("units", {}).get("USD", ())
            if fact.get("end") == end and fact.get("accn") == accession
            and fact.get("form") == "10-K" and fact.get("fp") == "FY" and "start" in fact
            and type(fact.get("fy")) is int and fact["fy"] in (end_date.year - 1, end_date.year)
            and _actual_period_kind(date.fromisoformat(fact["start"]), end_date)
        }
        if len(durations) == 1:
            start, year = durations.pop()
            if year in used_years:
                raise IssuerNotAdapted("fiscal_year_conflict", "Original 10-K periods have duplicate SEC fiscal year labels.")
            used_years.add(year)
            filings.append(_AnnualFiling(start, end, accession, year))
    if not filings:
        raise IssuerNotAdapted("annual_period_unavailable", "No unambiguous full-year consolidated USD 10-K period.")
    return filings


def _reported_fact(us_gaap, candidates, filing, metric, *, instant, optional=False):
    start = None if instant else filing.start
    present = []
    for tag in candidates:
        observations = us_gaap.get(tag, {}).get("units", {}).get(REVENUE_UNIT, ())
        matches = _matching_values(observations, start, filing.end, filing.accession)
        if matches:
            if (optional and metric == "revenue" and all(type(value) is int for value in matches)
                    and len(set(matches)) > 1):
                raise IssuerNotAdapted("revenue_tag_conflict", "同一收入标签在同一申报及期间存在不同金额。")
            fact = (tag, _verified_value(matches, filing.end, filing.accession, metric))
            if metric == "revenue" and tag == _TOTAL_REVENUE_TAG:
                return fact
            present.append(fact)
    if not present and optional:
        return None
    if len({value for _, value in present}) != 1:
        raise ValueError(f"Missing or conflicting {metric} for {filing.end} ({filing.accession})")
    return present[0]


def _dynamic_revenues(us_gaap, filings):
    """Select reported entity-wide revenue without equating separate income concepts."""
    def candidate(filing, tag):
        return _reported_fact(us_gaap, (tag,), filing, "revenue", instant=False, optional=True)

    totals = {filing: total for filing in filings if (total := candidate(filing, _TOTAL_REVENUE_TAG)) is not None}
    if len(totals) == len(filings):
        return totals
    # A tag change within the window needs overlap on the same original filing
    # before contract revenue can supply the comparison denominator.
    for filing, (_, total) in totals.items():
        contract = candidate(filing, REVENUE_TAG)
        if contract is None or contract[1] != total:
            return totals
    for filing in filings:
        if filing in totals or (contract := candidate(filing, REVENUE_TAG)) is None:
            continue
        sales = candidate(filing, _NET_SALES_TAG)
        other = us_gaap.get(_OTHER_INCOME_TAG, {}).get("units", {}).get(REVENUE_UNIT, ())
        other_values = _matching_values(other, filing.start, filing.end, filing.accession)
        if (sales is None or sales[1] == contract[1]) and all(type(value) is int and value == 0 for value in other_values):
            totals[filing] = contract
    return totals


def _gross_profit_uses_component(us_gaap, filing, values):
    # Reported gross profit can use a sales subtotal while the statement also
    # reports broader revenue. The total-revenue margin needs the same basis.
    cost = values.get("cost_of_revenue")
    implied_revenue = values["gross_profit"] + cost if cost is not None else None
    if implied_revenue == values["revenue"]:
        return False
    for tag in (REVENUE_TAG, _NET_SALES_TAG):
        observations = us_gaap.get(tag, {}).get("units", {}).get(REVENUE_UNIT, ())
        matches = _matching_values(observations, filing.start, filing.end, filing.accession)
        if matches and all(type(value) is int and value == matches[0] for value in matches):
            component = matches[0]
            if component != values["revenue"] and (implied_revenue is None or component == implied_revenue):
                return True
    return False


def _income_statement(filings: list[_AnnualFiling], us_gaap: dict) -> list[DurationRow]:
    rows = _duration_rows(filings, us_gaap, INCOME_STATEMENT_TAGS)
    for _, end, values, accession in rows:
        _check_gross_profit(end, accession, values)
    return rows


def _check_gross_profit(end, accession, values):
    calculated = values["revenue"] - values["cost_of_revenue"]
    reported = values["gross_profit"]
    if calculated != reported:
        raise ValueError(
            f"Gross profit mismatch for {end} ({accession}): calculated {calculated:,} USD, reported {reported:,} USD"
        )


def _balance_sheet(filings: list[_AnnualFiling], us_gaap: dict) -> list[BalanceRow]:
    rows = []
    for filing, values in _annual_facts(
        filings, us_gaap, BALANCE_SHEET_TAGS, instant=True
    ):
        _check_balance(filing, values)
        rows.append((filing.end, values, filing.accession))
    return rows


def _check_balance(filing, values):
    assets = values["assets"]
    liabilities_and_equity = values["liabilities"] + values["stockholders_equity"]
    if assets != liabilities_and_equity:
        raise ValueError(
            f"Balance sheet mismatch for {filing.end} ({filing.accession}): "
            f"assets {assets:,} USD, liabilities plus equity {liabilities_and_equity:,} USD"
        )


def _fetch_annual_source(user_agent: str) -> tuple[list[_AnnualFiling], dict]:
    filings = fetch_msft_annual_filings(user_agent)
    annual_filings = _issuer_filings(MSFT, filings)
    facts = _fetch_json(COMPANY_FACTS_URL, user_agent)
    return annual_filings, facts["facts"]["us-gaap"]


def _issuer_filings(issuer: Issuer, filings: list[tuple[str, str]]) -> list[_AnnualFiling]:
    if len(filings) != 3 or len({end for end, _ in filings}) != 3:
        raise ValueError(f"Expected three distinct {issuer.ticker} annual filing periods")
    annual_filings = []
    for period_end, accession in filings:
        end = date.fromisoformat(period_end)
        if end != issuer.fiscal_end(end.year):
            raise ValueError(f"Unexpected {issuer.ticker} fiscal year end: {period_end}")
        start = issuer.fiscal_start(end.year).isoformat()
        annual_filings.append(_AnnualFiling(start, period_end, accession))
    return annual_filings


def _duration_rows(
    filings: list[_AnnualFiling], us_gaap: dict, tags: dict[str, str]
) -> list[DurationRow]:
    return [
        (filing.start, filing.end, values, filing.accession)
        for filing, values in _annual_facts(filings, us_gaap, tags)
    ]


def _annual_facts(
    filings: list[_AnnualFiling], us_gaap: dict, tags: dict[str, str], *, instant: bool = False
) -> list[tuple[_AnnualFiling, dict[str, int]]]:
    observations_by_metric = {}
    for metric, tag in tags.items():
        try:
            observations_by_metric[metric] = us_gaap[tag]["units"][REVENUE_UNIT]
        except KeyError as error:
            raise ValueError(f"Missing {REVENUE_UNIT} facts for {metric} (us-gaap:{tag})") from error

    rows = []
    for filing in filings:
        period_start = None if instant else filing.start
        values = {
            metric: _annual_value(observations, period_start, filing.end, filing.accession, metric)
            for metric, observations in observations_by_metric.items()
        }
        rows.append((filing, values))
    return rows


def _annual_value(
    observations: list[dict], start: str | None, end: str, accession: str, metric: str
) -> int:
    return _verified_value(_matching_values(observations, start, end, accession), end, accession, metric)


def _matching_values(observations, start, end, accession):
    # The same fiscal period can recur as a comparative in later filings.
    return [
        fact["val"]
        for fact in observations
        if fact.get("end") == end
        and fact.get("accn") == accession
        and fact.get("form") == "10-K"
        # Company Facts omits start for an XBRL Instant context.
        and ("start" not in fact if start is None else fact.get("start") == start)
    ]


def _verified_value(matches, end, accession, metric):
    if any(type(value) is not int for value in matches):
        raise ValueError(f"Expected integer USD {metric} for {end} ({accession})")
    values = set(matches)
    if len(values) != 1:
        raise ValueError(f"Expected one distinct {metric} value for {end} ({accession})")
    return values.pop()


def filing_index_url(accession: str, issuer: Issuer = MSFT) -> str:
    cik = int(issuer.cik)
    folder = accession.replace("-", "")
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{accession}-index.htm"
