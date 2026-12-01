import csv
import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import call, patch

from finanalyst_agent import edgar
from finanalyst_agent.__main__ import main

TAGS = {
    "assets": "Assets",
    "liabilities": "Liabilities",
    "stockholders_equity": "StockholdersEquity",
    "current_assets": "AssetsCurrent",
    "current_liabilities": "LiabilitiesCurrent",
    "cash_and_cash_equivalents": "CashAndCashEquivalentsAtCarryingValue",
}
# Official 10-K consolidated balance sheets, in millions of USD.
AMOUNTS = {
    "2026-06-30": (758376, 315989, 442387, 207710, 168825, 20935),
    "2025-06-30": (619003, 275524, 343479, 191131, 141218, 30242),
    "2024-06-30": (512163, 243686, 268477, 159734, 125286, 18315),
}
ACCESSIONS = {
    "2026-06-30": "0001193125-26-323660",
    "2025-06-30": "0000950170-25-100235",
    "2024-06-30": "0000950170-24-087843",
}


class BalanceSheetTests(unittest.TestCase):
    def setUp(self):
        recent = {
            "form": ["10-Q", "10-K", "10-K/A", "10-K", "10-K"],
            "reportDate": ["2026-09-30", "2024-06-30", "2026-06-30",
                           "2026-06-30", "2025-06-30"],
            "accessionNumber": ["quarter", ACCESSIONS["2024-06-30"], "amended",
                                ACCESSIONS["2026-06-30"], ACCESSIONS["2025-06-30"]],
        }
        self.us_gaap = {}
        for index, tag in enumerate(TAGS.values()):
            facts = [
                dict(end=end, accn=ACCESSIONS[end], form="10-K", val=row[index] * 1_000_000)
                for end, row in AMOUNTS.items()
            ]
            latest, prior, _ = facts
            usd = facts + [
                latest.copy(),
                dict(latest, start="2025-07-01", val=0),
                dict(latest, end="2026-03-31", val=0),
                dict(latest, form="10-K/A", val=0),
                dict(prior, accn=latest["accn"], val=0),
            ]
            self.us_gaap[tag] = {"units": {"USD": usd, "EUR": [dict(latest, val=0)]}}
        self.fetch = self.enterContext(patch.object(edgar, "_fetch_json", side_effect=[
            {"filings": {"recent": recent}}, {"facts": {"us-gaap": self.us_gaap}},
        ]))

    def test_cli_selects_instant_facts_and_preserves_sources(self):
        output = io.StringIO()
        with patch("sys.argv", ["finanalyst-agent", "--balance-sheet",
                               "--sec-user-agent", "Test contact"]), redirect_stdout(output):
            main()
        self.assertEqual(self.fetch.call_args_list, [
            call(edgar.SUBMISSIONS_URL, "Test contact"),
            call(edgar.COMPANY_FACTS_URL, "Test contact"),
        ])
        rows = list(csv.DictReader(io.StringIO(output.getvalue()), delimiter="\t"))
        expected = [(end, metric, amount * 1_000_000)
                    for end, amounts in AMOUNTS.items()
                    for metric, amount in zip(TAGS, amounts, strict=True)]
        self.assertEqual([(r["as_of_date"], r["metric"], int(r["value"])) for r in rows], expected)
        for row in rows:
            end = row["as_of_date"]
            accession = ACCESSIONS[end]
            self.assertNotIn("period_start", row)
            self.assertEqual(row["fiscal_year"], end[:4])
            self.assertEqual(row["unit"], "USD")
            self.assertEqual(row["xbrl_tag"], f"us-gaap:{TAGS[row['metric']]}")
            self.assertEqual(row["accession"], accession)
            self.assertEqual(row["company_facts_url"], edgar.COMPANY_FACTS_URL)
            self.assertEqual(row["filing_index_url"], edgar.filing_index_url(accession))

    def test_duration_cannot_substitute_for_missing_instant(self):
        facts = self.us_gaap["Assets"]["units"]["USD"]
        facts[:] = [f for f in facts if f["end"] != "2026-06-30" or "start" in f]
        with self.assertRaisesRegex(ValueError, "distinct assets value"):
            edgar.fetch_msft_annual_balance_sheet("Test contact")

    def test_conflicting_instant_values_fail(self):
        facts = self.us_gaap["LiabilitiesCurrent"]["units"]["USD"]
        facts.append(dict(facts[0], val=1))
        with self.assertRaisesRegex(ValueError, "distinct current_liabilities value"):
            edgar.fetch_msft_annual_balance_sheet("Test contact")

    def test_unbalanced_sheet_exits_without_partial_output(self):
        self.us_gaap["StockholdersEquity"]["units"]["USD"][2]["val"] += 1
        output, errors = io.StringIO(), io.StringIO()
        args = ["finanalyst-agent", "--balance-sheet", "--sec-user-agent", "Test contact"]
        with patch("sys.argv", args), redirect_stdout(output), redirect_stderr(errors):
            with self.assertRaises(SystemExit) as error:
                main()
        self.assertEqual(error.exception.code, 1)
        self.assertEqual(output.getvalue(), "")
        self.assertIn("Balance sheet mismatch for 2024-06-30", errors.getvalue())
