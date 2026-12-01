"""Read supported issuers' annual filings and consolidated financial facts."""

import gzip
import json
from dataclasses import dataclass, field
from datetime import date
from urllib.request import Request, urlopen

from .issuers import ALPHABET, MSFT, Issuer

MSFT_CIK = MSFT.cik
SUBMISSIONS_URL = MSFT.submissions_url
COMPANY_FACTS_URL = MSFT.company_facts_url
REVENUE_TAG = "RevenueFromContractWithCustomerExcludingAssessedTax"
REVENUE_UNIT = "USD"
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

DurationRow = tuple[str, str, dict[str, int], str]
BalanceRow = tuple[str, dict[str, int], str]


@dataclass(frozen=True)
class AnnualStatements:
    income_statement: list[DurationRow]
    balance_sheet: list[BalanceRow]
    cash_flow: list[DurationRow]
    fact_tags: dict[tuple[str, str], str] = field(default_factory=dict)


@dataclass(frozen=True)
class _AnnualFiling:
    start: str
    end: str
    accession: str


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
    request = Request(url, headers={"User-Agent": user_agent, "Accept-Encoding": "gzip"})
    with urlopen(request, timeout=30) as response:
        if response.headers.get("Content-Encoding") == "gzip":
            with gzip.GzipFile(fileobj=response) as body:
                return json.load(body)
        return json.load(response)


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
        income["revenue"] = ("Revenues", REVENUE_TAG)
        income["cost_of_revenue"] = ("CostOfRevenue", "CostOfGoodsAndServicesSold")
    return {
        "income_statement": income,
        "balance_sheet": {key: (tag,) for key, tag in BALANCE_SHEET_TAGS.items()},
        "cash_flow": {key: (tag,) for key, tag in CASH_FLOW_TAGS.items()},
    }


def fetch_annual_statements(issuer: Issuer, user_agent: str) -> AnnualStatements:
    """Use the original annual filing and exact consolidated contexts of one issuer."""
    if issuer == MSFT:
        return fetch_msft_annual_statements(user_agent)
    submissions = _fetch_json(issuer.submissions_url, user_agent)
    facts = _fetch_json(issuer.company_facts_url, user_agent)
    if any(str(payload.get("cik", "")).zfill(10) != issuer.cik for payload in (submissions, facts)):
        raise ValueError("SEC response does not match the requested issuer.")
    filings = _issuer_filings(issuer, latest_annual_filings(submissions["filings"]["recent"]))
    us_gaap = facts["facts"]["us-gaap"]
    rows = {"income_statement": [], "balance_sheet": [], "cash_flow": []}
    fact_tags = {}
    for filing in filings:
        for statement, metrics in reported_tags(issuer).items():
            instant = statement == "balance_sheet"
            values = {}
            for metric, candidates in metrics.items():
                tag, value = _reported_fact(us_gaap, candidates, filing, metric, instant=instant)
                values[metric] = value
                fact_tags[filing.accession, metric] = tag
            if instant:
                _check_balance(filing, values)
                rows[statement].append((filing.end, values, filing.accession))
            else:
                if statement == "income_statement" and "gross_profit" in values:
                    _check_gross_profit(filing.end, filing.accession, values)
                rows[statement].append((filing.start, filing.end, values, filing.accession))
    return AnnualStatements(**rows, fact_tags=fact_tags)


def _reported_fact(us_gaap, candidates, filing, metric, *, instant):
    start = None if instant else filing.start
    present = []
    for tag in candidates:
        observations = us_gaap.get(tag, {}).get("units", {}).get(REVENUE_UNIT, ())
        matches = _matching_values(observations, start, filing.end, filing.accession)
        if matches:
            present.append((tag, _verified_value(matches, filing.end, filing.accession, metric)))
    if len({value for _, value in present}) != 1:
        raise ValueError(f"Missing or conflicting {metric} for {filing.end} ({filing.accession})")
    return present[0]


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
