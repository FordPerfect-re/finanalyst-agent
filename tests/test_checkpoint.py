"""Exercise SQLite recovery with fresh interpreters and actual process exits."""

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook

from finanalyst_agent import edgar, pev_harness
from finanalyst_agent.__main__ import main
from test_analysis import sec_fixtures

if sys.platform != "win32":
    from finanalyst_agent import checkpoint


ROOT = Path(__file__).resolve().parents[1]
CONTACT = "PRIVATE contact@example.test"
SECRET = "PRIVATE-API-KEY-CHECKPOINT-TEST"
PROMPT_MARKER = "private-memo-marker-for-sqlite"
PROMPT = f"请为微软 FY2024–FY2026 生成 Excel 工作簿，只回复路径。{PROMPT_MARKER}"


def worker(events: Path, mode: str, args: list[str]):
    submissions, facts = sec_fixtures()

    def record(name):
        with events.open("a", encoding="utf-8") as stream:
            print(f"{os.getpid()} {name}", file=stream)

    def fetch(url, contact):
        record("submissions" if url == edgar.SUBMISSIONS_URL else "facts")
        if mode == "inflight":
            os._exit(73)
        if url == edgar.SUBMISSIONS_URL:
            return submissions
        if mode == "timeout":
            raise TimeoutError("private transport error")
        return {"facts": {"us-gaap": facts}}

    def export(payload, path):
        record("export")
        result = original_export(payload, path)
        if mode == "rename":
            os._exit(72)
        return result

    def save_result(tools, result, digest):
        original_record(tools, result, digest)
        if mode == "recorded" and result.call_id == "plan-analysis":
            os._exit(71)

    def verify(payload):
        if mode == "verification":
            os._exit(74)
        return original_evidence(payload)

    original_export = checkpoint.export_excel_payload
    original_record = checkpoint._DurableTools._record
    original_evidence = pev_harness.read_evidence
    with (patch.object(edgar, "_fetch_json", side_effect=fetch), patch.object(checkpoint, "export_excel_payload", export),
          patch.object(checkpoint._DurableTools, "_record", save_result),
          patch.object(pev_harness, "read_evidence", verify), patch("sys.argv", ["finanalyst-agent", *args])):
        main()


class CheckpointPlatformTests(unittest.TestCase):
    def test_windows_checkpoint_commands_exit_before_importing_recovery(self):
        for options in (
            ["--checkpoint-dir", "checkpoints", "--agent-harness", "pev", "--llm-agent-prompt", PROMPT],
            ["--resume-task", "task-id", "--pause-after", "analysis"],
            ["--checkpoint-status", "task-id"],
        ):
            with self.subTest(options=options):
                stderr = StringIO()
                with (patch("sys.platform", "win32"),
                      patch.dict(sys.modules, {"finanalyst_agent.checkpoint": None}),
                      patch("sys.argv", ["finanalyst-agent", *options]), redirect_stderr(stderr),
                      self.assertRaises(SystemExit) as exit_status):
                    main()
                self.assertEqual(exit_status.exception.code, 1)
                self.assertEqual(stderr.getvalue(), "Checkpoint error: PEV checkpoints require macOS or Linux.\n")


@unittest.skipIf(sys.platform == "win32", "PEV checkpoint recovery uses POSIX file locking and permissions")
class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.base / "checkpoints"
        self.events = self.base / "events"

    def run_worker(self, *args, mode="normal"):
        return subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), str(self.events), mode,
             "--checkpoint-dir", str(self.root), "--sec-user-agent", CONTACT, *args],
            capture_output=True, encoding="utf-8", timeout=15,
            env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8",
                 "DEEPSEEK_API_KEY": SECRET, "LANGSMITH_TRACING": "true"},
            cwd=ROOT,
        )

    def start(self, *options, mode="normal"):
        process = self.run_worker("--agent-harness", "pev", "--llm-agent-prompt", PROMPT, *options, mode=mode)
        task_id = process.stderr.splitlines()[0].removeprefix("Checkpoint task ID: ")
        self.assertRegex(task_id, r"^[a-f0-9]{32}$", process.stderr)
        return process, task_id

    def resume(self, task, *args):
        return self.run_worker("--resume-task", task, *args)

    def output(self, process, exit_code=0):
        self.assertEqual(process.returncode, exit_code, process.stderr)
        return json.loads(process.stdout)

    def event_names(self):
        return [line.split()[1] for line in self.events.read_text(encoding="utf-8").splitlines()]

    def test_pause_inspect_and_resume_through_independent_processes(self):
        first, task = self.start("--pause-after", "analysis")
        self.assertEqual(self.output(first)["next"], ["verification"])
        info = self.output(self.run_worker("--checkpoint-status", task))
        self.assertEqual((info["task_id"], info["tool_call_count"], info["model_request_count"]), (task, 1, 0))
        verified = self.output(self.resume(task, "--pause-after", "verification"))
        self.assertEqual(verified["next"], ["delivery"])
        report_ready = self.output(self.resume(task, "--pause-after", "report"))
        self.assertEqual(report_ready["next"], ["finalize"])
        report, = (self.root / task / "reports").glob("*/*.xlsx")
        digest = hashlib.sha256(report.read_bytes()).hexdigest()
        complete = self.output(self.resume(task))
        repeated = self.output(self.resume(task))
        self.assertEqual((complete["report_path"], repeated["report_path"]), (str(report), str(report)))
        self.assertEqual((complete["tool_call_count"], complete["model_request_count"]), (2, 0))
        self.assertEqual(hashlib.sha256(report.read_bytes()).hexdigest(), digest)
        workbook = load_workbook(report, read_only=True)
        self.addCleanup(workbook.close)
        self.assertEqual(workbook["Income Statement"]["D7"].value, 331_839_000_000)
        self.assertEqual(self.event_names(), ["submissions", "facts", "export"])
        self.assertEqual(len({line.split()[0] for line in self.events.read_text(encoding="utf-8").splitlines()}), 2)

    def test_crash_after_analysis_journal_commit_resumes_without_fetch(self):
        first, task = self.start(mode="recorded")
        self.assertEqual(first.returncode, 71)
        result = self.output(self.resume(task))
        self.assertEqual((result["status"], result["tool_call_count"]), ("completed", 2))
        self.assertEqual(self.event_names(), ["submissions", "facts", "export"])

    def test_crash_inside_verification_reuses_financial_analysis(self):
        first, task = self.start(mode="verification")
        self.assertEqual(first.returncode, 74)
        self.assertEqual(self.output(self.resume(task))["status"], "completed")
        self.assertEqual(self.event_names(), ["submissions", "facts", "export"])

    def test_crash_after_atomic_report_rename_reuses_same_workbook(self):
        first, task = self.start(mode="rename")
        self.assertEqual(first.returncode, 72)
        report, = (self.root / task / "reports").glob("*/*.xlsx")
        original = report.read_bytes()
        self.assertEqual(self.output(self.resume(task))["report_path"], str(report))
        self.assertEqual(report.read_bytes(), original)
        self.assertEqual(self.event_names(), ["submissions", "facts", "export"])

    def test_unknown_inflight_sec_attempt_stops_without_retry(self):
        first, task = self.start(mode="inflight")
        self.assertEqual(first.returncode, 73)
        result = self.output(self.resume(task))
        self.assertEqual((result["error"], result["tool_call_count"]), ("interrupted_tool", 1))
        self.assertEqual(self.event_names(), ["submissions"])

    def test_resume_preserves_tool_budget_and_partial_analysis(self):
        first, task = self.start("--checkpoint-tool-budget", "1", "--pause-after", "analysis")
        self.assertEqual(self.output(first)["max_tool_calls"], 1)
        result = self.output(self.resume(task), 1)
        self.assertEqual((result["status"], result["termination"], result["tool_call_count"]), ("partial_success", "tool_limit", 1))
        analysis = json.loads(Path(result["partial_analysis_path"]).read_text(encoding="utf-8"))
        self.assertEqual(analysis["company"]["ticker"], "MSFT")
        self.assertEqual(self.event_names(), ["submissions", "facts"])

    def test_sec_timeout_and_checkpoint_exclude_private_fields(self):
        first, task = self.start("--pause-after", "analysis", mode="timeout")
        self.output(first)
        result = self.output(self.resume(task))
        self.assertEqual(result["error"], "sec_timeout")
        self.assertEqual(self.event_names(), ["submissions", "facts"])
        self.assert_storage_private(task)

    def test_successful_checkpoint_excludes_raw_context_and_can_be_inspected(self):
        first, task = self.start()
        result = self.output(first)
        self.assertEqual(result["verification"]["status"], "verified")
        self.assertEqual(self.output(self.run_worker("--checkpoint-status", task))["text"], result["text"])
        self.assert_storage_private(task)

    def assert_storage_private(self, task):
        directory = self.root / task
        self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        db = directory / "state.sqlite3"
        self.assertEqual(db.stat().st_mode & 0o777, 0o600)
        with sqlite3.connect(db) as conn:
            self.assertGreater(conn.execute("SELECT count(*) FROM checkpoints").fetchone()[0], 0)
        for path in (item for item in directory.rglob("*") if item.is_file()):
            data = path.read_bytes()
            for forbidden in (CONTACT, SECRET, PROMPT_MARKER, "private transport error", "Authorization", "Bearer"):
                self.assertNotIn(forbidden.encode(), data, str(path))

    def test_missing_corrupt_and_incompatible_checkpoints_fail_with_diagnostics(self):
        first, task = self.start("--pause-after", "analysis")
        self.output(first)
        self.assertIn("missing", self.resume("0" * 32).stderr)
        db = self.root / task / "state.sqlite3"
        with sqlite3.connect(db) as connection:
            connection.execute("PRAGMA user_version=99")
        self.assertIn("Incompatible", self.resume(task).stderr)
        db.write_bytes(b"corrupt")
        self.assertIn("integrity", self.resume(task).stderr)

    def test_missing_report_reports_failure_without_regenerating(self):
        first, task = self.start()
        report = Path(self.output(first)["report_path"])
        report.unlink()
        failure = self.resume(task)
        self.assertEqual(failure.returncode, 1)
        self.assertIn("report is missing", failure.stderr)
        self.assertEqual(self.event_names(), ["submissions", "facts", "export"])


if __name__ == "__main__":
    worker(Path(sys.argv[1]), sys.argv[2], sys.argv[3:])
