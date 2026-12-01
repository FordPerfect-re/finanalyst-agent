# Financial data and metric definitions

The engine reads consolidated SEC 10-K values in whole USD. Income and cash flow facts match the full reporting duration, while balance sheet facts match fiscal year end. Source metadata includes the original accession, filing index URL, reported XBRL tag, and duration or as-of date.

| Issuer | Fiscal year end | Special treatment |
| --- | --- | --- |
| Microsoft | June 30 | Calendar-length fiscal year |
| Alphabet | December 31 | Accept the revenue tag actually present in each original filing. Derive gross profit as revenue less reported cost of revenue |
| Apple | Last Saturday of September | Accept 52- and 53-week years and use the actual adjacent periods |

| Metric | Calculation or convention | Output unit |
| --- | --- | --- |
| Revenue growth | (Current revenue − prior revenue) ÷ prior revenue, using adjacent complete years and positive prior revenue | Fraction |
| Net income growth | (Current net income − prior net income) ÷ prior net income, with positive prior net income | Fraction |
| Gross margin | Gross profit ÷ revenue | Fraction |
| Operating margin | Operating income ÷ revenue | Fraction |
| Net profit margin | Net income ÷ revenue | Fraction |
| ROE | Net income ÷ average opening and closing shareholders' equity | Fraction |
| ROA | Net income ÷ average opening and closing total assets | Fraction |
| Current ratio | Closing current assets ÷ closing current liabilities | Multiple |
| Debt ratio | Closing total liabilities ÷ closing total assets | Fraction |
| Asset turnover | Revenue ÷ average opening and closing total assets | Multiple |
| Free cash flow (FCF) | Operating cash flow − cash paid to acquire property, plant and equipment | USD |
| Cash flow to net income | Operating cash flow ÷ positive net income | Multiple |
| Cash CapEx intensity | Nonnegative cash payment to acquire property, plant and equipment ÷ revenue | Fraction |
| Revenue CAGR | (Last revenue ÷ first revenue) raised to 1 ÷ elapsed fiscal years, minus 1. Requires comparable endpoints, positive first revenue and nonnegative last revenue. Available in the full analysis/legacy Excel output | Fraction |

Opening balance means the day before the reporting period starts. Cash CapEx is the positive cash payment amount, so it reduces FCF. Assets acquired through noncash leases are outside this payment measure. A change in FCF can be reconciled arithmetically to the change in operating cash flow and cash CapEx. The reconciliation uses no causal assumptions.

The analysis JSON stores amounts as integers and calculated ratios as base-10 strings. Fractions such as `0.1575` display as 15.75%. Multiples display as `×`. The finance engine uses 28-digit decimal arithmetic. Excel limits stored numeric precision to 15 significant digits. The XLSX writer keeps supported dollar values exact, rounds ratios to Excel precision, and rejects amounts outside its numeric policy. HTML displays scaled amounts and links to the underlying reported figures.

Unavailable calculations use `null` with a reason, such as `missing_prior_year`, `missing_opening_balance`, `missing_closing_balance`, `missing_input`, `zero_denominator`, or a sign rule for the input. Blank cells and chart gaps therefore represent missing evidence. A real zero is preserved. Peer tables align fiscal-year labels as reported and show the corresponding actual dates. Differences in year-end dates or fiscal-week counts can affect comparisons.

See the [calculation source](../finanalyst_agent/financial_engine.py), [versioned analysis serialization](../finanalyst_agent/analysis.py), and [42-fact official 10-K cross-check](../outputs/p4-e002/README.md).
