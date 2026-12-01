"""Capture fresh standalone SEC requests and replay them through the public product API."""

import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import mkdtemp
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import gzip
from datetime import UTC, datetime

from finanalyst_agent.issuers import ALPHABET, APPLE, MSFT


root = Path(os.environ.get("P4_PEER_RAW_DIR") or mkdtemp(prefix="finanalyst-peer-sec-"))
root.mkdir(parents=True, exist_ok=True)
selector = os.environ.get("P4_PEER_ENDPOINT")
record_path = root / (f"capture-{selector}.json" if selector else "capture.json")
contact = os.environ["SEC_USER_AGENT"]
endpoints = [(issuer.ticker, key, url) for issuer in (MSFT, ALPHABET, APPLE)
             for key, url in (("submissions", issuer.submissions_url), ("facts", issuer.company_facts_url))]
if selector:
    endpoints = [entry for entry in endpoints if "-".join(entry[:2]) == selector]
    if not endpoints:
        raise SystemExit("Unknown endpoint.")


def capture(endpoint):
    ticker, key, url = endpoint
    record = {"issuer": ticker, "part": key, "url": url, "attempts": []}
    for attempt in range(5):
        try:
            request = Request(url, headers={"User-Agent": contact, "Accept-Encoding": "gzip"})
            with urlopen(request, timeout=20) as response:
                body = response.read()
                if response.headers.get("Content-Encoding") == "gzip":
                    body = gzip.decompress(body)
            payload = json.loads(body)
            (root / f"{ticker}-{key}.json").write_bytes(body)
            record["attempts"].append({"status": "ok", "cik": payload.get("cik"),
                                       "received_at_utc": datetime.now(UTC).isoformat()})
            break
        except (OSError, ValueError, EOFError) as error:
            record["attempts"].append({
                "error": type(error).__name__,
                "http_code": error.code if isinstance(error, HTTPError) else None,
                "cause": type(error.reason).__name__ if isinstance(error, URLError) else None,
            })
            if isinstance(error, HTTPError):
                break
            if attempt < 4:
                sleep(attempt + 1)
    print(ticker, key, record["attempts"][-1], flush=True)
    return record


with ThreadPoolExecutor(max_workers=2) as pool:
    records = list(pool.map(capture, endpoints))
record_path.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
print(record_path, flush=True)
raise SystemExit(0 if all(record["attempts"][-1].get("status") == "ok" for record in records) else 1)
