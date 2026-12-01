# P4-E003 · 研究报告与可视化验收

SYNC-032 正式批准 P4-E002，达成 M12。开发前基线保存在 `v0.9-multi-company`（`1085885`）。本次交付等待总控验收。

## 报告样例

| 样例 | 实际交付 |
| --- | --- |
| 微软 FY2024–FY2026 | [HTML](examples/microsoft/report/research-report.html) · [Excel](examples/microsoft/report/financial-comparison.xlsx) · [JSON](examples/microsoft/report/report-data.json) |
| 微软与 Alphabet FY2024–FY2025 | [HTML](examples/microsoft-alphabet/report/research-report.html) · [Excel](examples/microsoft-alphabet/report/financial-comparison.xlsx) · [JSON](examples/microsoft-alphabet/report/report-data.json) |

样例从 P4-E002 [真实 SEC 快照的分析数据](../p4-e002/real-sec-capture/msft-alphabet-fy2025/)重放。仅在取数边界使用归档分析，报告经过现有 `run_research()`、Assisted PEV 与 Verifier。两个样例模型请求均为零。现场重新抓取 SEC 属于独立验证，历史直连失败记录保留于 P4-E002。

## 核对结果

| 样例 | 来源事实 | 报告指标 | Excel 比较单元格 | 每种图表格式的数据点 |
| --- | ---: | ---: | ---: | ---: |
| 微软 | 45 | 66 | 27 | 20 |
| 微软与 Alphabet | 72 | 88 | 36 | 27 |

自动核对使用原始分析中的财年、币种、SEC 事实和计算指标。验证 HTTPS 来源链接、原始 XBRL 标签、财年区间、缺失原因、HTML 数据点及 Excel chart cache 及其数据区引用。JSON 中的原始金额为整美元，分数和倍数保留 Decimal 精度。Excel 对比例采用 15 位有效数字，HTML 金额展示为十亿美元，保留三位小数。[逐项核对摘要和运行轨迹索引](examples/verification.json)

2026-12-01 在 macOS Safari 和 Microsoft Excel 实际打开两份报告及工作簿。检查摘要、实际财年、现金流表、图表及图例。初次检查发现 Excel 刻度未显示，启用轴标签后发现它们与图例及轴标题重叠。调整绘图区并重新打开，确认 FY 标签、百分比与金额刻度、五张原生图表及图例显示。HTML 将核心信息分成三张窄表以适配桌面窗口。

- 原有 171 项和新增 8 项，共 **179/179**。报告专项覆盖单公司、本地独立 HTML、同业比较工作簿、结构化数据一致性、选定财年、部分成功、未核验拒绝导出、格式写入失败及 CLI。[测试日志](tests.log)
- 四个历史 Harness 的 Benchmark v1 离线回放各 **24/24**。每条路径的 12 份待人工判定答复与已归档答案逐字节一致，沿用原评分。[回放摘要](v1-replay-summary.json)

## 复现

在仓库根目录运行。样例输出路径须为新目录。

```bash
PYTHONPATH=. uv run --offline --no-cache --no-python-downloads --locked \
  python outputs/p4-e003/reproduce.py outputs/p4-e003-reproduced
uv run --offline --no-cache --no-python-downloads --locked python -m unittest discover -s tests -v
uv run --offline --no-cache --no-python-downloads --locked python -m unittest discover -s benchmark/tests -v
```

产品入口、CLI 参数和报告包结构见[架构说明](../../docs/product-architecture.md#p4-e003--研究报告与可视化)。
