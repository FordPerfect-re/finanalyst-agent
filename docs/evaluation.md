# Evaluation and reproduction

Every result below is tied to the input and run type recorded with the evidence. The scenarios are a targeted engineering evaluation across known workflows. The figures should be interpreted with the case counts and limitations in the original reports.

| Evaluation | Inputs | Result | Evidence |
| --- | --- | --- | --- |
| Benchmark v1 offline replay, P4-E004 | Frozen SEC and model responses, eight cases repeated three times | Each of baseline, LangGraph, PEV and Assisted PEV passed 24/24 | [Replay summary](../outputs/p4-e004/v1-replay-summary.json) |
| Benchmark v1 offline replay, P4-E005 | Same fixed inputs in an independently installed source export | Assisted PEV passed 24/24. All 12 answers needing human review matched archived answers byte-for-byte | [Clean-export replay summary](../outputs/p4-e005/v1-clean-summary.json) |
| Benchmark v1 live model, P3-E006 | Real DeepSeek with frozen SEC data, seven cases per harness | Baseline 5/7, LangGraph 6/7, PEV 7/7, Assisted PEV 7/7 | [Run report and review](../outputs/p3-e006/README.md) |
| Benchmark v2 live model, P3-E006 | Real DeepSeek with fixed SEC inputs, eight development and eight reused holdout tasks per harness | Assisted PEV passed 15/16 under the frozen rubric, including 7/8 holdout cases. 9 model requests, 5,334 reported tokens | [Frozen rubric](../benchmark/generalization_v2.md) · [Reviews and failure cases](../outputs/p3-e006/README.md) |
| Cross-process recovery, P3-E006 | Fault injection at defined stages in deterministic MSFT PEV | 10/10 recovery scenarios | [Recovery report](../outputs/p3-e004/README.md) |
| Multi-company financial facts, P4-E002 | SEC filing extraction compared with transcribed original 10-K values | 42 facts across Alphabet and Apple. Microsoft–Alphabet research reproduced using captured SEC responses. Continuous direct peer attempts recorded separately | [Financial evidence and network outcomes](../outputs/p4-e002/README.md) |
| Release integration, P4-E005 | Two real DeepSeek planning probes with a fixed SEC fixture, plus separate direct-SEC evidence when configured | The broader probe returned a rejected plan. The narrower FY2025 probe passed planning and deterministic evidence verification | [Release integration records](../outputs/p4-e005/README.md) |
| Release follow-up, P4-E005-FIX | Same three-year prompt before and after the fix, one real DeepSeek request each and fixed SEC evidence | Valid clarification before the fix. All three fiscal years and three metrics verified after the fix, 820 tokens. All four historical harnesses independently passed the 24-case v1 offline replay | [Follow-up records](../outputs/p4-e005-fix/README.md) |

The historical v2 common-outcome review reported 10/16, 13/16, 6/16 and 15/16 in the same harness order. The v2 frozen rubric required Assisted PEV telemetry for some checks. Baseline, LangGraph and PEV had 0/16 under that specific frozen rubric. Both results are preserved with their scoring methods. The prior h03 coverage omission and the joint report delivery failure remain part of the record.

`model_request_count` counts requests attempted with a configured transport. Reported token totals cover requests for which the service returned usage. Replay fixtures have no provider usage, and a route without requests consumes no model tokens. For historical latency figures, p95 uses nearest-rank on the original per-harness sample. The v1 live benchmark used one observation per case. [Full methodology](../outputs/p3-e006/README.md)

## Run the frozen v1 replay

```bash
uv sync --locked
uv run --locked --offline python -m benchmark.evaluate run \
  outputs/replay-check --mode replay --harness pev-assisted --repeat 3
```

Use a new result directory for each collection. The replay command may exit with code 3 until its human-review items have scores. Read the captured answers and the original score rubric. Fill the generated `review.json` using the documented rubric, then score the run.

```bash
uv run --locked --offline python -m benchmark.evaluate score outputs/replay-check
```

For the other paths, select `baseline`, `langgraph` or `pev` and a distinct directory. The product harness can additionally be exercised with `--product-coverage`. Copying archived human judgments to a new run requires matching each rubric-scored answer to the archived answer. [Replay and grading details](../benchmark/README.md)

## Rebuild reports from the archived inputs

```bash
PYTHONPATH=. uv run --locked --offline python outputs/p4-e003/reproduce.py outputs/reproduced-reports
```

The script checks report values, SEC links and XBRL tags, exact HTML chart data and native Excel series against the archived snapshots. To reproduce the historical network matrix or run targeted release integration, see the [historical commands](../outputs/p3-e006/reproduce.md) and [release verification](../outputs/p4-e005/README.md).
