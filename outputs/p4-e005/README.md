# P4-E005 · GitHub release candidate

SYNC-034 approved P4-E004 and milestone M14. Its delivery is archived at `v0.11-research-terminal` (`9ed4ada`). The publication status and third-party terms are recorded in the [release record](../../docs/release.md).

## Production integration

| Run | Actual model calls and reported usage | SEC data | Outcome |
| --- | --- | --- | --- |
| Three years, three metrics, USD billions | One DeepSeek request, 689 tokens | Frozen fixture configured. No SEC tool calls | The provider responded and local plan validation rejected the output. Coverage remained incomplete. [Run summary](integration/assisted/result.json) · [Answer](integration/assisted/answer.md) |
| Microsoft FY2025 revenue | One DeepSeek request, 676 tokens | Two fixture endpoint responses | Plan accepted. The deterministic verifier confirmed 281,724,000,000 USD and the original 10-K. [Run summary](integration/assisted-single/result.json) · [Answer](integration/assisted-single/answer.md) |

The two runs are targeted release checks. They do not change the historical Benchmark scores. Direct multi-company SEC validation for this release remains pending an authorized SEC contact. Earlier direct dual-company connection failures, the successful Apple direct run, and the Microsoft–Alphabet replay from real captured SEC responses remain in the archive. [Historical SEC evidence](../p4-e002/README.md)

With configured credentials and a fresh output directory, the optional integration commands can be repeated from the repository root. Assisted runs each budget one model request. The direct SEC case targets only Microsoft and Alphabet's EDGAR endpoints, with redirects disabled.

```bash
PYTHONPATH=. uv run --locked --env-file .env python scripts/verify-release.py assisted-single outputs/release-model-check
PYTHONPATH=. uv run --locked --env-file .env python scripts/verify-release.py sec outputs/release-sec-check
```

## Release materials

- [English README](../../README.md) · [中文 README](../../README.zh-CN.md) · [Architecture](../../docs/architecture.md) · [Metric definitions](../../docs/financial-metrics.md)
- [Evaluation and reproduction](../../docs/evaluation.md) · [GitHub publication status](../../docs/release.md) · [Offline GitHub Actions workflow](../../.github/workflows/ci.yml)

## Independent verification

The source snapshot at `9508d2c` was exported from Git into a fresh directory and installed from an empty uv cache using Python 3.12.14. The new virtual environment installed 66 locked packages on macOS arm64. The exported tree had no `.git`, `.env`, or existing virtual environment.

- **190/190 automated tests** passed, comprising 186 project tests and four benchmark-framework tests. The added regression checks that the CLI archive command stays offline and labels its outputs. [Clean-environment test log](tests.log)
- Both README command-line examples produced HTML, Excel, JSON and execution traces for MSFT and Alphabet FY2024–FY2025. Each reported zero model calls. The existing report reproduction script also reconciled both reports, exact data and native charts against the checked-in archive. [Report reproduction log](reproduced-reports.log)
- Started the Streamlit server from the extracted tree and executed the peer example in the browser. The interface showed the archive label, both issuers, the separate fiscal dates and all three report download controls.
- Replayed the Assisted PEV frozen v1 workflow in the exported tree. It passed **24/24** after all 12 human-scored answers matched the archived answers byte-for-byte. [Replay score](v1-clean-summary.json)
- The targeted credential and privacy screening scanned 1,159 reachable Git blobs and 1,568 exported files at the checked snapshot. Findings in history were internal project links and a local path. Those patterns and the checked credential patterns did not appear in the export. [Audit detail](release-audit.json)
