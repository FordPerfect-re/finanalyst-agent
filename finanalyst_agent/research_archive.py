"""The fixed, previously verified SEC snapshots used in the offline demonstration."""

import json
from pathlib import Path

from .issuers import Issuer


ARCHIVE_DATE = "2026-12-01"
ARCHIVE_LABEL = f"P4-E002 SEC 归档 · {ARCHIVE_DATE}"
_ROOT = Path(__file__).resolve().parents[1] / "outputs/p4-e002/real-sec-capture"
_PATHS = {
    "MSFT": _ROOT / "msft-alphabet-fy2025/MSFT-analysis.json",
    "GOOGL": _ROOT / "msft-alphabet-fy2025/GOOGL-analysis.json",
    "AAPL": _ROOT / "apple-fy2026/AAPL-analysis.json",
}


def read_archived_analysis(issuer: Issuer) -> dict:
    return json.loads(_PATHS[issuer.ticker].read_text(encoding="utf-8"))
