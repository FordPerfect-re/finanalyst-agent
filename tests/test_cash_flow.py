import csv
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import call, patch

from finanalyst_agent import edgar
from finanalyst_agent.__main__ import main

TAGS = {
    "operating_cash_flow": "NetCashProvidedByUsedInOperatingActivities",
    "investing_cash_flow": "NetCashProvidedByUsedInInvestingActivities",
    "financing_cash_flow": "NetCashProvidedByUsedInFinancingActivities",
    "capital_expenditures": "PaymentsToAcquirePropertyPlantAndEquipment",
}
# FY2026 10-K, consolidated cash flows, in millions of USD.
# CapEx is the payment amount, displayed as an outflow in the statement.
AMOUNTS = {
    "2026-06-30": (182935, -139500, -52546, 115948),
    "2025-06-30": (136162, -72599, -51699, 64551),
    "2024-06-30": (118548, -96970, -37757, 44477),
}
ACCESSIONS = {
    "2026-06-30": "0001193125-26-323660",
    "2025-06-30": "0000950170-25-100235",
    "2024-06-30": "0000950170-24-087843",
}


class CashFlowTests(unittest.TestCase):
    def setUp(self):
        recent = {
            "form": ["10-K", "10-K", "10-K"],
            "reportDate": list(reversed(ACCESSIONS)),
            "accessionNumber": list(reversed(ACCESSIONS.values())),
        }
        self.us_gaap = {}
        for index, tag in enumerate(TAGS.values()):
            facts = [
                dict(start=f"{int(end[:4]) - 1}-07-01", end=end, accn=ACCESSIONS[end],
                     form="10-K", val=amounts[index] * 1_000_000)
                for end, amounts in AMOUNTS.items()
            ]
            latest, prior, _ = facts
            usd = facts + [
                latest.copy(),
                dict(latest, start="2026-04-01", val=0),
                dict(latest, form="10-K/A", val=0),
                dict(prior, accn=latest["accn"], val=0),
                dict(end=latest["end"], accn=latest["accn"], form="10-K", val=0),
            ]
            self.us_gaap[tag] = {"units": {"USD": usd, "EUR": [dict(latest, val=0)]}}
        self.fetch = self.enterContext(patch.object(edgar, "_fetch_json", side_effect=[
            {"filings": {"recent": recent}}, {"facts": {"us-gaap": self.us_gaap}},
        ]))

    def test_cli_preserves_signed_cash_flows_capex_payment_and_sources(self):
        output = io.StringIO()
        args = ["finanalyst-agent", "--cash-flow", "--sec-user-agent", "Test contact"]
        with patch("sys.argv", args), redirect_stdout(output):
            main()
        self.assertEqual(self.fetch.call_args_list, [
            call(edgar.SUBMISSIONS_URL, "Test contact"),
            call(edgar.COMPANY_FACTS_URL, "Test contact"),
        ])
        rows = list(csv.DictReader(io.StringIO(output.getvalue()), delimiter="\t"))
        expected = [
            (end, metric, amount * 1_000_000)
            for end, amounts in AMOUNTS.items()
            for metric, amount in zip(TAGS, amounts, strict=True)
        ]
        self.assertEqual([(r["period_end"], r["metric"], int(r["value"])) for r in rows], expected)
        for row in rows:
            end = row["period_end"]
            accession = ACCESSIONS[end]
            self.assertEqual(row["period_start"], f"{int(end[:4]) - 1}-07-01")
            self.assertEqual(row["fiscal_year"], end[:4])
            self.assertEqual(row["unit"], "USD")
            self.assertEqual(row["xbrl_tag"], f"us-gaap:{TAGS[row['metric']]}")
            self.assertEqual(row["accession"], accession)
            self.assertEqual(row["company_facts_url"], edgar.COMPANY_FACTS_URL)
            self.assertEqual(row["filing_index_url"], edgar.filing_index_url(accession))

    def test_missing_full_year_capex_fails(self):
        facts = self.us_gaap[TAGS["capital_expenditures"]]["units"]["USD"]
        facts[:] = [f for f in facts if f.get("start") != "2025-07-01"]
        with self.assertRaisesRegex(ValueError, "distinct capital_expenditures value"):
            edgar.fetch_msft_annual_cash_flow("Test contact")

    def test_conflicting_financing_cash_flows_fail(self):
        facts = self.us_gaap[TAGS["financing_cash_flow"]]["units"]["USD"]
        facts.append(dict(facts[0], val=-facts[0]["val"]))
        with self.assertRaisesRegex(ValueError, "distinct financing_cash_flow value"):
            edgar.fetch_msft_annual_cash_flow("Test contact")
