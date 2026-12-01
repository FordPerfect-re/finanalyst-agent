"""Archive a product research run against SEC transport or public SEC captures."""

import hashlib
import json
import os
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from finanalyst_agent import edgar
from finanalyst_agent.deepseek_adapter import DeepSeekTextModel
from finanalyst_agent.issuers import ALPHABET, APPLE, MSFT
from finanalyst_agent.research import run_research
from finanalyst_agent.run_trace import persist_run


CASES = {
    "msft-alphabet-fy2025": "比较微软与 Alphabet FY2025 的营收、毛利率与自由现金流，单位百万美元。",
    "apple-fy2026": "苹果 AAPL FY2026 的营业收入、毛利率和自由现金流，单位百万美元。",
}


def main():
    destination = Path(os.environ["P4_PEER_RUN_DIR"]).resolve()
    destination.mkdir(parents=True, exist_ok=False)
    capture_dir = os.environ.get("P4_PEER_RAW_DIR")
    endpoint_files = {
        url: f"{issuer.ticker}-{kind}.json"
        for issuer in (MSFT, ALPHABET, APPLE)
        for kind, url in (("submissions", issuer.submissions_url), ("facts", issuer.company_facts_url))
    }
    original_fetch = edgar._fetch_json
    contact = "offline SEC capture" if capture_dir else os.environ["SEC_USER_AGENT"]
    statuses = []
    for case, prompt in CASES.items():
        folder = destination / case
        folder.mkdir()
        sources = []

        def fetch(url, user_agent):
            if capture_dir:
                filename = endpoint_files[url]
                body = (Path(capture_dir) / filename).read_bytes()
                sources.append({"url": url, "capture_file": filename, "sha256": hashlib.sha256(body).hexdigest()})
                return json.loads(body)
            sources.append({"url": url})
            return original_fetch(url, user_agent)

        with patch.object(edgar, "_fetch_json", side_effect=fetch):
            result = run_research(prompt, sec_user_agent=contact, model=DeepSeekTextModel(), max_model_requests=1)
        files = persist_run(result.run, folder / "runs", registered_tools=result.registered_tools, sec_user_agent=contact)
        for execution in result.run.executions:
            if execution.call.name.startswith("analyze_") and execution.error_code is None:
                data = json.loads(execution.result.content)["data"]
                write_json(folder / f'{data["company"]["ticker"]}-analysis.json', data)
        write_json(folder / "result.json", {
            "prompt": prompt, "status": result.status, "harness": result.harness,
            "sec_transport": "captured_live_responses" if capture_dir else "direct",
            "sec_sources": sources, "coverage": asdict(result.run.coverage),
            "model_request_count": result.run.model_request_count, "trace": str(files.trace.relative_to(folder)),
        })
        (folder / "answer.md").write_text((result.run.text or "") + "\n", encoding="utf-8")
        statuses.append(result.status)
        print(case, result.status, len(sources), result.run.model_request_count, flush=True)
    return int(any(status != "completed" for status in statuses))


def write_json(path, payload):
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
