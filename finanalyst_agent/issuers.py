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
ARCHIVED_ISSUERS = (MSFT, ALPHABET, APPLE)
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
    issuer = known_issuer(symbol)
    if issuer is None and user_agent:
        issuer = load_directory(user_agent).resolve(symbol)
    if issuer is None:
        raise ValueError("Unsupported issuer.")
    return issuer


def known_issuer(symbol: str) -> Issuer | None:
    symbol = symbol.strip().casefold()
    if symbol.isascii() and symbol.isdecimal() and len(symbol) <= 10:
        return next((issuer for issuer in ARCHIVED_ISSUERS if issuer.cik == symbol.zfill(10)), None)
    return _ALIASES.get(symbol)


_DIRECTORY_URL = "https://www.sec.gov/files/company_tickers.json"
_LOCALIZED_COMPANY_CIKS = {"沃尔玛": "0000104169", "沃爾瑪": "0000104169"}
_LOCALIZED_COMPANY = re.compile("|".join(map(re.escape, _LOCALIZED_COMPANY_CIKS)))
_TICKER = re.compile(r"[A-Z][A-Z0-9.-]{0,11}")
_LEGAL_SUFFIX = re.compile(r"\s+(?:INC|CORP|CORPORATION|CO|COMPANY|LTD|PLC|LLC|NV|SA)\.?$", re.I)
_EXPLICIT = re.compile(r"\$([A-Z][A-Z0-9.-]{0,11})\b|\b(?:ticker|CIK)\s*[:=]?\s*([A-Z0-9][A-Z0-9.-]{0,11})\b",
                       re.I | re.ASCII)
_LOWER_TICKER_SCOPE = re.compile(r"^\s*(?:['’]s\s+)?(?:FY\s*20\d{2}|(?:the )?(?:revenue|financials|data|"
                                 r"net income|free cash flow)\b)", re.I)
_TICKER_IN_PROMPT = re.compile(r"(?<![A-Za-z0-9._])[A-Z][A-Z0-9.-]{1,11}(?![A-Za-z0-9_])", re.I | re.ASCII)
_TICKER_DATA_QUERY = re.compile(r"\s*([A-Z][A-Z0-9.-]{1,11})\s+(?:financials|(?:financial\s+)?data)[.!?]?\s*",
                                re.I | re.ASCII)
_HAN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
_RESERVED = {"SEC", "CIK", "USD", "ROE", "ROA", "OCF", "FCF", "CAGR", "EPS", "HTML", "EXCEL", "JSON", "EBITDA"}


def _name_key(value: str) -> str:
    return " ".join(re.findall(r"[A-Z0-9]+", value.upper()))


def mentions_live_company_alias(prompt: str) -> bool:
    return bool(_LOCALIZED_COMPANY.search(prompt))


class IssuerDirectory:
    """Search SEC-listed names and share classes without guessing ambiguous issuers."""

    def __init__(self, payload: dict):
        self.by_ticker = {}
        self.by_cik = {}
        self.by_name = {}
        for entry in payload.values():
            ticker, cik, title = entry["ticker"], str(entry["cik_str"]).zfill(10), entry["title"]
            if not cik.isascii() or not cik.isdecimal() or len(cik) != 10 or not isinstance(title, str):
                raise ValueError("Invalid SEC directory entry.")
            if not _TICKER.fullmatch(ticker):
                continue
            issuer = self.by_cik.setdefault(cik, next(
                (known for known in ARCHIVED_ISSUERS if known.cik == cik),
                Issuer(ticker, cik, title, f"{title}（{ticker}）", None),
            ))
            self.by_ticker[ticker] = issuer
            name = _name_key(title)
            short_name = _LEGAL_SUFFIX.sub("", name)
            for key in {name, short_name, short_name.removesuffix(" COM")}:
                self.by_name.setdefault(key, set()).add(issuer)

    def resolve(self, query: str) -> Issuer | None:
        query = query.strip()
        if cik := _LOCALIZED_COMPANY_CIKS.get(query):
            return self.by_cik.get(cik)
        if query.isascii() and query.isdigit() and len(query) <= 10:
            return self.by_cik.get(query.zfill(10))
        symbol = query.upper()
        exact = self.by_ticker.get(symbol) or self.by_ticker.get(symbol.replace(".", "-"))
        if exact:
            return exact
        matches = self.by_name.get(_name_key(query), ())
        if len(matches) > 1:
            raise _ambiguous_issuer(matches)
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
        matches = [(match.start(), issuer) for match in _LOCALIZED_COMPANY.finditer(prompt)
                   if (issuer := self.by_cik.get(_LOCALIZED_COMPANY_CIKS[match.group()])) is not None]
        explicit = tuple(_EXPLICIT.finditer(prompt))
        for match in explicit:
            query = match.group(1) or match.group(2)
            issuer = self.resolve(query)
            if issuer is None:
                raise ValueError(f"Unknown SEC company identifier: {query}")
            matches.append((match.start(), issuer))
        for match in _TICKER_IN_PROMPT.finditer(prompt):
            spelling = match.group().rstrip(".")
            ticker = spelling.upper()
            if ticker not in self.by_ticker or ticker in _RESERVED:
                continue
            if any(ref.start() <= match.start() < ref.end() for ref in explicit):
                continue
            neighbors = prompt[:match.start()].rstrip()[-1:] + prompt[match.end():].lstrip()[:1]
            if spelling.isupper() or _HAN.search(neighbors) or (
                len(spelling) >= 2 and _LOWER_TICKER_SCOPE.match(prompt[match.end():])
            ):
                matches.append((match.start(), self.by_ticker[ticker]))
        # Require an exact legal/display name for prose; shorter variants are searchable in the UI.
        words = list(re.finditer(r"[A-Za-z0-9]+", prompt))
        for index, word in enumerate(words):
            for size in range(min(8, len(words) - index), 0, -1):
                last = words[index + size - 1]
                phrase = prompt[word.start():last.end()]
                if re.search(r"[^A-Za-z0-9 .&'-]", phrase) or (size == 1 and not phrase[0].isupper()):
                    continue
                options = self.by_name.get(_name_key(phrase), ())
                if options and (size > 1 or len(phrase) >= 4):
                    if len(options) > 1:
                        raise _ambiguous_issuer(options)
                    matches.append((word.start(), next(iter(options))))
                    break
        if not matches and (query := _TICKER_DATA_QUERY.fullmatch(prompt)):
            ticker = query.group(1).upper()
            if ticker not in _RESERVED and (issuer := self.by_ticker.get(ticker)):
                return (issuer,)
        return tuple(dict.fromkeys(issuer for _, issuer in sorted(matches, key=lambda pair: pair[0])))


def _ambiguous_issuer(options) -> ValueError:
    tickers = ", ".join(sorted(issuer.ticker for issuer in options))
    return ValueError(f"Ambiguous SEC company name ({tickers}). Use a ticker or CIK.")


def explicit_company_references(prompt: str) -> tuple[str, ...]:
    return tuple(match.group(1) or match.group(2) for match in _EXPLICIT.finditer(prompt))


def remove_company_references(text: str, issuers: tuple[Issuer, ...]) -> str:
    """Mask only names and identifiers belonging to the confirmed scope."""
    cik_by_alias = {name: issuer.cik for name, issuer in _ALIASES.items()} | _LOCALIZED_COMPANY_CIKS
    aliases = []
    for issuer in issuers:
        aliases.extend(name for name, cik in cik_by_alias.items() if cik == issuer.cik)
        aliases.extend((issuer.ticker, issuer.ticker.replace("-", "."), issuer.name, _LEGAL_SUFFIX.sub("", issuer.name)))
    aliases = sorted(set(aliases), key=lambda alias: (-len(alias), alias))
    if not aliases:
        return text
    body = "|".join(re.escape(alias) for alias in aliases)
    ciks = "|".join(str(int(issuer.cik)) for issuer in issuers)
    pattern = (rf"(?<![A-Za-z0-9_.])(?:\$|\bticker\s*[:=]?\s*)?(?:{body})(?![A-Za-z0-9_-])(?:['’]s)?"
               rf"|\bCIK\s*[:=]?\s*0*(?:{ciks})(?![0-9])")
    return re.sub(pattern, lambda match: " " * len(match.group()), text, flags=re.I)


def load_directory(user_agent: str) -> IssuerDirectory:
    return _cached_directory(user_agent, int(monotonic() // 3600))


def resolve_filing_cik(query: str, user_agent: str) -> Issuer:
    """Confirm a numeric identifier with submissions directly, without the ticker directory."""
    from .edgar import SECRequestError, _fetch_json

    if not query.isascii() or not query.isdecimal() or len(query) > 10 or not int(query):
        raise ValueError("Specify a valid numeric SEC CIK.")
    if issuer := known_issuer(query):
        return issuer
    cik = query.zfill(10)
    try:
        data = _fetch_json(f"https://data.sec.gov/submissions/CIK{cik}.json", user_agent)
    except SECRequestError as error:
        if error.code == "sec_not_found":
            raise ValueError(f"Unknown SEC company identifier: {query}") from None
        raise
    if str(data.get("cik", "")).zfill(10) != cik or not isinstance(data.get("name"), str) or not data["name"].strip():
        raise SECRequestError("sec_response")
    tickers = data.get("tickers", [])
    if not isinstance(tickers, list) or any(not isinstance(item, str) for item in tickers):
        raise SECRequestError("sec_response")
    ticker = next((item for item in tickers if _TICKER.fullmatch(item)), f"CIK{cik}")
    return Issuer(ticker, cik, data["name"], f'{data["name"]}（{ticker}）', None)


@lru_cache(maxsize=4)
def _cached_directory(user_agent: str, hour: int) -> IssuerDirectory:
    from .edgar import SECRequestError, _fetch_json

    payload = _fetch_json(_DIRECTORY_URL, user_agent)
    try:
        return IssuerDirectory(payload)
    except (ValueError, TypeError, KeyError, AttributeError):
        raise SECRequestError("sec_response") from None


def mentioned_issuers(prompt: str) -> tuple[Issuer, ...]:
    text = unicodedata.normalize("NFKC", prompt)
    return tuple(dict.fromkeys(resolve_issuer(match.group()) for match in _COMPANY.finditer(text)))


def company_reference_only(text: str, issuers: tuple[Issuer, ...] = ARCHIVED_ISSUERS) -> bool:
    remainder = remove_company_references(text, issuers)
    count = remainder != text
    remainder = re.sub(r"\bFY\s*20\d{2}\b|\b(?:in|for|during)\b|公司|的|在", "", remainder, flags=re.I)
    return bool(count) and not remainder.strip(" ，。！,.!?/:-　（）()")
