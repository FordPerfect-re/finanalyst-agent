"""Supported SEC issuers and reporting calendars."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta


@dataclass(frozen=True)
class Issuer:
    ticker: str
    cik: str
    name: str
    display_name: str
    year_end: tuple[int, int]
    week_based: bool = False

    @property
    def submissions_url(self) -> str:
        return f"https://data.sec.gov/submissions/CIK{self.cik}.json"

    @property
    def company_facts_url(self) -> str:
        return f"https://data.sec.gov/api/xbrl/companyfacts/CIK{self.cik}.json"

    def fiscal_end(self, year: int) -> date:
        end = date(year, *self.year_end)
        if self.week_based:
            end -= timedelta(days=(end.weekday() - 5) % 7)
        return end

    def fiscal_start(self, year: int) -> date:
        return self.fiscal_end(year - 1) + timedelta(days=1)


MSFT = Issuer("MSFT", "0000789019", "Microsoft", "微软（MSFT）", (6, 30))
ALPHABET = Issuer("GOOGL", "0001652044", "Alphabet", "Alphabet（GOOG / GOOGL）", (12, 31))
APPLE = Issuer("AAPL", "0000320193", "Apple", "苹果（AAPL）", (9, 30), week_based=True)
_ALIASES = {
    "msft": MSFT, "microsoft": MSFT, "微软": MSFT,
    "goog": ALPHABET, "googl": ALPHABET, "alphabet": ALPHABET, "google": ALPHABET, "谷歌": ALPHABET,
    "aapl": APPLE, "apple": APPLE, "苹果": APPLE,
}
_COMPANY = re.compile(
    r"(?<![A-Za-z0-9_])(?:MSFT|Microsoft|GOOG(?:L)?|Alphabet|Google|AAPL|Apple)(?![A-Za-z0-9_])|微软|谷歌|苹果",
    re.I,
)


def resolve_issuer(symbol: str) -> Issuer:
    issuer = _ALIASES.get(symbol.strip().casefold())
    if issuer is None:
        raise ValueError("Unsupported issuer.")
    return issuer


def mentioned_issuers(prompt: str) -> tuple[Issuer, ...]:
    text = unicodedata.normalize("NFKC", prompt)
    return tuple(dict.fromkeys(resolve_issuer(match.group()) for match in _COMPANY.finditer(text)))


def company_reference_only(text: str) -> bool:
    remainder, count = _COMPANY.subn("", text)
    remainder = re.sub(r"\bFY\s*20\d{2}\b|\b(?:in|for|during)\b|公司|的|在", "", remainder, flags=re.I)
    return bool(count) and not remainder.strip(" ，。！,.!?/:-　（）()")
