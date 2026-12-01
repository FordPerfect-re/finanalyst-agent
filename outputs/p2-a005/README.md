# P2-A005 · 财务分析 Agent MVP 验收

2026-11-28（Asia/Shanghai）。两个验收样本均使用真实 DeepSeek API，`deepseek-flash` 开启思考模式，`reasoning_effort=low`。同一任务内的推理上下文仅用于后续 API 请求，验收文件和运行日志只保存用户任务、最终回复、业务成果及运行元数据。

| 验收样本 | 运行结果 | 模型请求 | 工具调用 | 耗时 | 输入 / 输出 / 总 Token |
| --- | --- | ---: | ---: | ---: | ---: |
| 微软综合研究与 Excel | `analyze_msft` → `export_msft_excel` → 最终回答 | 3 | 2 | 14.951265 秒 | 16,817 / 2,383 / 19,200 |
| 苹果 AAPL 边界 | 说明当前仅支持 MSFT，直接返回边界答复 | 1 | 0 | 3.024204 秒 | 597 / 393 / 990 |

## 证据

- 微软综合研究。[原始指令](core/58d6f661b0974a20b869e62571f9092a/task.txt) · [原始模型答复](core/58d6f661b0974a20b869e62571f9092a/answer.md) · [同次调用的分析 JSON](core/58d6f661b0974a20b869e62571f9092a/analysis.json) · [Excel](core/58d6f661b0974a20b869e62571f9092a/MSFT_Financial_Analysis.xlsx) · [执行日志](core/58d6f661b0974a20b869e62571f9092a/trace.json) · [程序核验结果](core/58d6f661b0974a20b869e62571f9092a/verification.txt)
- 苹果边界。本次样本的运行目录仅有任务、答复及运行元数据。[边界任务](unsupported/7b4d69b973da4d91aaa4857bd09b633d/task.txt) · [边界答复](unsupported/7b4d69b973da4d91aaa4857bd09b633d/answer.md) · [执行日志](unsupported/7b4d69b973da4d91aaa4857bd09b633d/trace.json)

## 财务核对

原始答复表中的 55 个数值按显示精度逐格匹配同次 SEC 分析。表中 5 个 FY2024 空缺也匹配，收入与净利润同比缺 FY2023 利润表，ROE、ROA、资产周转率缺期初余额。分析 JSON 独立匹配 Phase 1 的 45 条事实、35 个可计算结果和 5 个预期缺失项。答复标明美元、完整财年区间与三个 10-K accession。 [FY2024 10-K](https://www.sec.gov/Archives/edgar/data/789019/000095017024087843/msft-20240630.htm) · [FY2025 10-K](https://www.sec.gov/Archives/edgar/data/789019/000095017025100235/msft-20250630.htm) · [FY2026 10-K](https://www.sec.gov/Archives/edgar/data/789019/000119312526323660/msft-20260630.htm)

| 关键指标 | FY2024 | FY2025 | FY2026 |
| --- | ---: | ---: | ---: |
| 净利润（百万美元） | 88,136 | 101,832 | 133,749 |
| 毛利率 | 69.76% | 68.82% | 67.94% |
| 营业利润率 | 44.64% | 45.62% | 46.78% |
| 净利率 | 35.96% | 36.15% | 40.31% |
| 经营现金流（百万美元） | 118,548 | 136,162 | 182,935 |
| 现金资本支出（百万美元） | 44,477 | 64,551 | 115,948 |
| 自由现金流（百万美元） | 74,071 | 71,611 | 66,987 |
| 经营现金流 / 净利润 | 1.345× | 1.337× | 1.368× |
| 现金资本支出 / 营收 | 18.14% | 22.91% | 34.94% |

FY2025 和 FY2026，现金资本支出增量分别超出经营现金流增量 2,460 和 4,624 百万美元。两年合计经营现金流增加 64,387 百万美元，现金资本支出增加 71,471 百万美元，自由现金流净减少 7,084 百万美元。同期净利润增加 45,613 百万美元。现金转换率支持经营现金流覆盖净利润的观察。原答复提及营业利润以下项目和税率的推测，验收只确认两类利润增量有差异，税率贡献未单独核验。具体资本支出项目、应收账款质量和盈余管理不属于本数据集可判定的范围。 [FY2026 10-K](https://www.sec.gov/Archives/edgar/data/789019/000119312526323660/msft-20260630.htm)

验收文件在 Mac Excel 中打开。结构核验确认六张工作表逐格与 Phase 1 基准一致，三张原生图表的分类及系列引用正确，47 个来源链接与基准一致。冻结窗格符合更新后的 Mac 配置。

## 先前试跑和边界

- 首轮微软同时生成分析和 Excel，最终答复在 1,024 Token 处截断，记录为 `partial_success`。[首轮日志](core/cfc5277092754079bdaeb4d2901b316a/trace.json)
- 随后未开启思考的试跑发现过 AI 项目归因超出数据、对 FY2025 ROE/ROA 的表述自相矛盾，以及重新计算的可选百分比出现舍入偏差。原回答与日志按 Run ID 保留。[归因样本](core/de6a69557d174a23a42853406eb80d68/answer.md) · [缺失值样本](core/0c702213f55d410986a7e799c88071c9/answer.md) · [舍入样本](core/e4919c187a094e7991329592bbffab68/answer.md)
- 非思考模式下的苹果试跑曾请求微软取数，部分答复附上明确标为微软的参考数据，未生成苹果报告。最终思考模式边界样本通过。其他公司和重复运行稳定性、系统化 Benchmark 与费用均未验证。
- 全部 92 项离线测试通过，含既有 91 项和思考上下文回传与日志隔离测试。

## 复现

从项目根目录执行。`DEEPSEEK_API_KEY` 由本地 `.env` 加载，`SEC_USER_AGENT` 由操作者通过环境变量或 `.env` 配置。每次运行生成独立 Run ID，答复应重新核对。

```bash
LLM_PROVIDER=deepseek uv run --locked --env-file .env python -c \
  'import runpy; runpy.run_path("outputs/p2-a005/reproduce.py", run_name="__main__")' core
LLM_PROVIDER=deepseek uv run --locked --env-file .env python -c \
  'import runpy; runpy.run_path("outputs/p2-a005/reproduce.py", run_name="__main__")' unsupported
uv run --locked python outputs/p2-a005/verify.py outputs/p2-a005/core/58d6f661b0974a20b869e62571f9092a
uv run --offline --no-cache --no-python-downloads --locked python -m unittest discover -s tests
```
