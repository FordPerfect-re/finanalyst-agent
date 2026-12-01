import csv
import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import call, patch

from finanalyst_agent import edgar
from finanalyst_agent.__main__ import main

# Microsoft FY2026 10-K, Part II Item 8, consolidated income statements.
# Rows are in millions of USD.
OFFICIAL_TAGS = {
    "revenue": "RevenueFromContractWithCustomerExcludingAssessedTax",
    "cost_of_revenue": "CostOfGoodsAndServicesSold",
    "gross_profit": "GrossProfit",
    "operating_income": "OperatingIncomeLoss",
    "net_income": "NetIncomeLoss",
}
OFFICIAL_AMOUNTS = {
    2026: (331839, 106374, 225465, 155237, 133749),
    2025: (281724, 87831, 193893, 128528, 101832),
    2024: (245122, 74114, 171008, 109433, 88136),
}


class IncomeStatementTests(unittest.TestCase):
    def setUp(self):
        self.expected = {
            year: dict(zip(OFFICIAL_TAGS, (n * 1_000_000 for n in row), strict=True))
            for year, row in OFFICIAL_AMOUNTS.items()
        }
        self.submissions = {
            "filings": {"recent": {
                "form": ["10-K", "10-Q", "10-K/A", "10-K", "10-K"],
                "reportDate": ["2024-06-30", "2026-09-30", "2026-06-30",
                               "2026-06-30", "2025-06-30"],
                "accessionNumber": ["2024-original", "quarter", "amended",
                                    "2026-original", "2025-original"],
            }}
        }
        us_gaap = {}
        for metric, tag in OFFICIAL_TAGS.items():
            facts = [
                dict(start=f"{year - 1}-07-01", end=f"{year}-06-30", form="10-K",
                     accn=f"{year}-original", val=values[metric])
                for year, values in self.expected.items()
            ]
            first, comparison, _ = facts
            us_gaap[tag] = {"units": {
                "USD": facts + [
                    first.copy(),
                    dict(first, start="2026-04-01", val=0),
                    dict(first, form="10-K/A", val=0),
                    dict(comparison, accn="2026-original", val=0),
                ],
                "EUR": [dict(first, val=0)],
            }}
        self.us_gaap = us_gaap
        mock_fetch = patch.object(edgar, "_fetch_json", side_effect=[
            self.submissions, {"facts": {"us-gaap": us_gaap}},
        ])
        self.fetch = self.enterContext(mock_fetch)

    def test_cli_outputs_all_amounts_and_sources_from_one_company_facts_request(self):
        output = io.StringIO()
        with patch("sys.argv", ["finanalyst-agent", "--income-statement",
                               "--sec-user-agent", "Test contact"]), redirect_stdout(output):
            main()
        self.assertEqual(self.fetch.call_args_list, [
            call(edgar.SUBMISSIONS_URL, "Test contact"),
            call(edgar.COMPANY_FACTS_URL, "Test contact"),
        ])
        rows = list(csv.DictReader(io.StringIO(output.getvalue()), delimiter="\t"))
        self.assertEqual(len(rows), 15)
        self.assertEqual([(int(row["fiscal_year"]), row["metric"]) for row in rows],
                         [(year, metric) for year in self.expected
                          for metric in OFFICIAL_TAGS])
        for row in rows:
            year = int(row["fiscal_year"])
            metric = row["metric"]
            accession = f"{year}-original"
            self.assertEqual(int(row["value"]), self.expected[year][metric])
            self.assertEqual(row["period_start"], f"{year - 1}-07-01")
            self.assertEqual(row["period_end"], f"{year}-06-30")
            self.assertEqual(row["accession"], accession)
            self.assertEqual(row["unit"], "USD")
            self.assertEqual(row["xbrl_tag"], f"us-gaap:{OFFICIAL_TAGS[metric]}")
            self.assertEqual(row["company_facts_url"], edgar.COMPANY_FACTS_URL)
            self.assertEqual(row["filing_index_url"], edgar.filing_index_url(accession))

    def test_revenue_mode_only_needs_revenue(self):
        revenue = self.us_gaap[edgar.REVENUE_TAG]
        self.us_gaap.clear()
        self.us_gaap[edgar.REVENUE_TAG] = revenue
        rows = edgar.fetch_msft_annual_revenue("Test contact")
        self.assertEqual(rows[0], ("2025-07-01", "2026-06-30", 331_839_000_000, "2026-original"))
        self.assertEqual(len(rows), 3)

    def test_conflicting_fact_fails(self):
        facts = self.us_gaap["NetIncomeLoss"]["units"]["USD"]
        facts.append(dict(facts[0], val=1))
        with self.assertRaisesRegex(ValueError, "distinct net_income value"):
            edgar.fetch_msft_annual_income_statement("Test contact")

    def test_missing_usd_fails(self):
        del self.us_gaap["OperatingIncomeLoss"]["units"]["USD"]
        with self.assertRaisesRegex(ValueError, "Missing USD facts for operating_income"):
            edgar.fetch_msft_annual_income_statement("Test contact")

    def test_reported_gross_profit_mismatch_fails(self):
        facts = self.us_gaap["GrossProfit"]["units"]["USD"]
        facts[1]["val"] += 1
        with self.assertRaisesRegex(ValueError, "Gross profit mismatch for 2025-06-30"):
            edgar.fetch_msft_annual_income_statement("Test contact")
