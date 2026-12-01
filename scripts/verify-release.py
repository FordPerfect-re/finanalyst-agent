"""Collect bounded release integration evidence using the production research service."""

import argparse
import json
import os
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from unittest.mock import patch

from finanalyst_agent import edgar
from finanalyst_agent.deepseek_adapter import DeepSeekTextModel
from finanalyst_agent.issuers import ALPHABET, MSFT
from finanalyst_agent.research import run_research
from finanalyst_agent.run_trace import persist_run


ROOT = Path(__file__).resolve().parents[1]
ASSISTED = {
    "assisted": "请对照微软 FY2024–FY2026 的营业收入、营业利润率和自由现金流，用十亿美元汇总金额。",
    "assisted-single": "请对照微软 FY2025 的营业收入。数值用美元（USD）。",
}
PEERS = "比较微软与 Alphabet FY2024–FY2025 的营收和自由现金流。"


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=(*ASSISTED, "sec"))
    parser.add_argument("directory", type=Path, help="Use a new directory for each attempt.")
    args = parser.parse_args()
    target = args.directory.resolve()
    target.mkdir(parents=True, exist_ok=False)
    urls = []
    contact = ""
    with ExitStack() as stack:
        if args.case in ASSISTED:
            prompt = ASSISTED[args.case]
            model = DeepSeekTextModel(timeout=20)
            contact = "release verification fixture"
            fixture = json.loads((ROOT / "benchmark/sec_fy2024_2026.json").read_text(encoding="utf-8"))
            responses = {MSFT.submissions_url: fixture["submissions"], MSFT.company_facts_url: fixture["company_facts"]}

            def fetch(url, _):
                urls.append(url)
                return responses[url]

            stack.enter_context(patch.object(edgar, "_fetch_json", side_effect=fetch))
        else:
            prompt = PEERS
            model = None
            contact = os.getenv("SEC_USER_AGENT", "").strip()
            if not contact:
                parser.error("Configure SEC_USER_AGENT before running the live SEC case.")
            original_fetch = edgar._fetch_json
            allowed = {url for issuer in (MSFT, ALPHABET) for url in (issuer.submissions_url, issuer.company_facts_url)}
            opener = build_opener(_NoRedirect())

            def fetch(url, user_agent):
                if url not in allowed or urlsplit(url).hostname != "data.sec.gov":
                    raise ValueError("Unexpected SEC release verification endpoint.")
                urls.append(url)
                return original_fetch(url, user_agent)

            stack.enter_context(patch.object(edgar, "urlopen", opener.open))
            stack.enter_context(patch.object(edgar, "_fetch_json", side_effect=fetch))
        formats = ("html", "excel") if args.case == "sec" else ()
        result = run_research(prompt, sec_user_agent=contact, report_root=target / "reports", model=model,
                              report_formats=formats, max_model_requests=1)
    files = persist_run(result.run, target / "runs", registered_tools=result.registered_tools, sec_user_agent=contact)
    trace = json.loads(files.trace.read_text(encoding="utf-8"))
    summary = {
        "case": args.case,
        "sec_transport": "recorded_fixture" if args.case in ASSISTED else "direct",
        "prompt": prompt,
        "started_at": trace["started_at"],
        "task_status": result.status,
        "termination": result.run.termination,
        "planning": trace.get("planning"),
        "coverage": trace.get("coverage"),
        "verification": trace.get("verification"),
        "sec_attempts": urls,
        "reports": [artifact.format for artifact in result.bundle.artifacts] if result.bundle else [],
        "model_request_count": trace["model_request_count"],
        "model_attempts": [{key: item[key] for key in ("round_number", "attempt_number", "model", "error_code", "http_status",
                                                       "usage", "request_attempted") if key in item}
                           for item in trace["model_attempts"]],
        "usage": asdict(result.run.usage) if result.run.usage else None,
        "tools": trace["tools"],
    }
    (target / "result.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (target / "answer.md").write_text((result.run.text or "") + "\n", encoding="utf-8")
    print(f"{args.case}: {result.status} · model={result.run.model_request_count} · SEC endpoints={len(urls)}")
    return 0 if result.status == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
