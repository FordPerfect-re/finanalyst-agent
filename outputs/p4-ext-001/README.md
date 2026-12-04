# Dynamic issuer verification

FinAnalyst Agent v0.12.2 can resolve companies by SEC name, ticker or CIK. Live research covers up to three complete fiscal years of USD and US GAAP consolidated 10-K facts per issuer. Reports keep the original fiscal-year labels, dates, XBRL tags and filing links. Metrics with missing inputs stay blank.

Direct SEC requests produced reports for NVIDIA, Amazon, Tesla and Walmart. Meta's Company Facts request timed out in the group run. Replay with separately captured SEC responses verified all five issuers. A separate direct run on Home Depot verified its 52/53-week fiscal calendar and left cash capital expenditures and dependent metrics blank where comparable facts were missing. JPMorgan Chase triggered the industry boundary for financial issuers.

Offline tests exercise directory lookup, annual periods, missing data, report delivery, industry boundaries and the Streamlit search flow. The archived demo uses bundled snapshots for Microsoft, Alphabet and Apple.

```sh
uv sync --locked
uv run --locked --offline python -m unittest discover -s tests -v
uv run --locked --offline python -m unittest discover -s benchmark/tests -v
```
