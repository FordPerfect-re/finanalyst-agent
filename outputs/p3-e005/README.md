# P3-E005 · 泛化评测与上下文记录

2026-11-29（Asia/Shanghai）。E004 完整版本存档为 `44586d1`，标签 `v0.5-durable-pev`。在实现前以 `f1ba238` 提交 v2 的 16 条用例、划分及评分规则。开发只运行 development 分区，holdout 在实现停止调整后首次运行。[冻结规则](../../benchmark/generalization_v2.md)

| DeepSeek 实测 | 通过 | 模型请求 | 输入 Token | 输出 Token | 总 Token | p50（秒） | p95（秒） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [初次开发集](development/summary.json) | 6/8 | 5 | 2039 | 322 | 2361 | 0.661 | 2.272 |
| [定稿开发集](development-final/summary.json) | 8/8 | 5 | 2387 | 348 | 2735 | 0.458 | 1.600 |
| [首次留出集](holdout/summary.json) | 6/8 | 4 | 2390 | 178 | 2568 | 0.247 | 0.665 |

定稿两分区合计 14/16，9 次模型请求共 5303 Token。8 次为 JSON 规划，1 次为普通对话。规划输入单次 2431–2531 UTF-8 字节。检查 HTTP 请求确认，规划在 SEC 取数前完成，只有一个消息，含用户请求、指标白名单和规划合同。财务 JSON 不发给模型。SEC 为固定测试响应。

- 初次开发集 d03 返回未通过本地校验的计划，d04 将可计算的流动比率请求判为需澄清。两条原始失败保留。增加通用指标公式和本地已解析年度提示后，开发集复跑通过。
- 留出 h03 的复合现金流任务被误走快速路径。只输出了已核验的营收，遗漏了用户请求的四个指标和现金流解释。[h03 答复](holdout/h03/answer.md)
- 留出 h04 的正文加 Excel 请求进入模型规划，计划未过本地校验，未执行 SEC 或 Excel。[h04 答复](holdout/h04/answer.md)
- 人工抽查确认普通对话按要求回复两句，非连续财年保持原选年，模糊日历年请求提示澄清。统计反映这些固定样本。普通对话的实际用量也计入上述总数。

原 139 项回归与 7 项新增专项全部通过。现有 SQLite 仍限原确定性 PEV。新增辅助路径使用原 Benchmark v1 离线回放 24/24，需人工复核的答复与原 PEV 回放逐字一致，沿用同一评分。[测试日志](tests.log) · [v1 离线汇总](v1-replay/summary.json)

```bash
uv run --locked --env-file .env python -m benchmark.generalization outputs/p3-e005/dev-new --split development
uv run --locked --env-file .env python -m benchmark.generalization outputs/p3-e005/holdout-new --split holdout
```
