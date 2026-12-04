"""Supported SEC issuers and reporting calendars."""

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta
from functools import lru_cache
from time import monotonic


@dataclass(frozen=True)
class Issuer:
    ticker: str
    cik: str
    name: str
    display_name: str
    year_end: tuple[int, int] | None
    week_based: bool = False

    @property
    def submissions_url(self) -> str:
        return f"https://data.sec.gov/submissions/CIK{self.cik}.json"

    @property
    def company_facts_url(self) -> str:
        return f"https://data.sec.gov/api/xbrl/companyfacts/CIK{self.cik}.json"

    def fiscal_end(self, year: int) -> date:
        if self.year_end is None:
            raise ValueError("Dynamic issuers use actual SEC filing periods.")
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


def resolve_issuer(symbol: str, *, user_agent: str = "") -> Issuer:
    issuer = _ALIASES.get(symbol.strip().casefold())
    if issuer is None and user_agent:
        issuer = load_directory(user_agent).resolve(symbol)
    if issuer is None:
        raise ValueError("Unsupported issuer.")
    return issuer


_DIRECTORY_URL = "https://www.sec.gov/files/company_tickers.json"
_TICKER = re.compile(r"[A-Z][A-Z0-9.-]{0,11}")
_LEGAL_SUFFIX = re.compile(r"\s+(?:INC|CORP|CORPORATION|CO|COMPANY|LTD|PLC|LLC|NV|SA)\.?$")
_EXPLICIT = re.compile(r"\$([A-Z][A-Z0-9.-]{0,11})\b|\b(?:ticker|CIK)\s*[:=]?\s*([A-Z0-9][A-Z0-9.-]{0,11})\b", re.I)
_RESERVED = {"SEC", "CIK", "USD", "ROE", "ROA", "OCF", "FCF", "CAGR", "EPS", "HTML", "EXCEL", "JSON", "EBITDA"}


def _name_key(value: str) -> str:
    return " ".join(re.findall(r"[A-Z0-9]+", value.upper()))


class IssuerDirectory:
    """Search SEC-listed names and share classes without guessing ambiguous issuers."""

    def __init__(self, payload: dict):
        self.by_ticker = {}
        self.by_cik = {}
        self.by_name = {}
        for entry in payload.values():
            ticker, cik, title = entry["ticker"], str(entry["cik_str"]).zfill(10), entry["title"]
            if not _TICKER.fullmatch(ticker):
                continue
            issuer = self.by_cik.setdefault(cik, next(
                (known for known in (MSFT, ALPHABET, APPLE) if known.cik == cik),
                Issuer(ticker, cik, title, f"{title}（{ticker}）", None),
            ))
            self.by_ticker[ticker] = issuer
            name = _name_key(title)
            short_name = _LEGAL_SUFFIX.sub("", name)
            for key in {name, short_name, short_name.removesuffix(" COM")}:
                self.by_name.setdefault(key, set()).add(issuer)

    def resolve(self, query: str) -> Issuer | None:
        query = query.strip()
        if query.isascii() and query.isdigit() and len(query) <= 10:
            return self.by_cik.get(query.zfill(10))
        symbol = query.upper()
        exact = self.by_ticker.get(symbol) or self.by_ticker.get(symbol.replace(".", "-"))
        if exact:
            return exact
        matches = self.by_name.get(_name_key(query), ())
        if len(matches) > 1:
            raise ValueError("Ambiguous SEC company name. Use a ticker or CIK.")
        return next(iter(matches), None)

    def search(self, query: str) -> tuple[Issuer, ...]:
        try:
            exact = self.resolve(query)
        except ValueError:
            exact = None
        if exact:
            return (exact,)
        query = _name_key(query)
        return tuple(dict.fromkeys(issuer for ticker, issuer in self.by_ticker.items()
                                   if query and (ticker.startswith(query) or query in _name_key(issuer.name))))[:12]

    def mentioned(self, prompt: str) -> tuple[Issuer, ...]:
        matches = []
        explicit = tuple(_EXPLICIT.finditer(prompt))
        for match in explicit:
            query = match.group(1) or match.group(2)
            issuer = self.resolve(query)
            if issuer is None:
                raise ValueError(f"Unknown SEC company identifier: {query}")
            matches.append((match.start(), issuer))
        for match in re.finditer(r"(?<![A-Za-z0-9.])[A-Z][A-Z0-9.-]{1,11}(?![A-Za-z0-9])", prompt):
            ticker = match.group().rstrip(".")
            if (ticker not in _RESERVED and ticker in self.by_ticker
                    and not any(ref.start() <= match.start() < ref.end() for ref in explicit)):
                matches.append((match.start(), self.by_ticker[ticker]))
        # Require an exact legal/display name for prose; shorter variants are searchable in the UI.
        words = list(re.finditer(r"[A-Za-z0-9]+", prompt))
        for index, word in enumerate(words):
            for size in range(1, min(8, len(words) - index) + 1):
                last = words[index + size - 1]
                phrase = prompt[word.start():last.end()]
                if re.search(r"[^A-Za-z0-9 .&'-]", phrase) or (size == 1 and not phrase[0].isupper()):
                    continue
                options = self.by_name.get(_name_key(phrase), ())
                if len(options) == 1:
                    issuer = next(iter(options))
                    if size > 1 or (len(phrase) >= 4 and issuer.year_end is None):
                        matches.append((word.start(), issuer))
        return tuple(dict.fromkeys(issuer for _, issuer in sorted(matches, key=lambda pair: pair[0])))


def load_directory(user_agent: str) -> IssuerDirectory:
    if "@" not in user_agent or len(user_agent.split()) < 2:
        raise ValueError("SEC company discovery requires a name and contact email in SEC_USER_AGENT.")
    return _cached_directory(user_agent, int(monotonic() // 3600))


@lru_cache(maxsize=4)
def _cached_directory(user_agent: str, hour: int) -> IssuerDirectory:
    from .edgar import _fetch_json

    return IssuerDirectory(_fetch_json(_DIRECTORY_URL, user_agent))


def mentioned_issuers(prompt: str) -> tuple[Issuer, ...]:
    text = unicodedata.normalize("NFKC", prompt)
    return tuple(dict.fromkeys(resolve_issuer(match.group()) for match in _COMPANY.finditer(text)))


def company_reference_only(text: str) -> bool:
    remainder, count = _COMPANY.subn("", text)
    remainder = re.sub(r"\bFY\s*20\d{2}\b|\b(?:in|for|during)\b|公司|的|在", "", remainder, flags=re.I)
    return bool(count) and not remainder.strip(" ，。！,.!?/:-　（）()")
