# P4-E005-FIX 发布前质量检查

SYNC-035 已批准 P4-E005 本地发布候选，正式结项待总控验收。本轮以历史候选中的微软 FY2024–FY2026 营收、营业利润率及自由现金流请求为回归用例，金额使用十亿美元，利润率保留百分比。

| 运行 | 模型用量 | 实际结果 |
| --- | ---: | --- |
| P4-E005 原始失败 | 689 Token | `invalid_research_plan`，未请求 SEC。原始响应正文未记录，无法回溯判定拒绝发生在 JSON Schema 还是请求范围校验。[原始记录](../p4-e005/integration/assisted/result.json) |
| 本轮修复前 | 687 Token | 实际 DeepSeek 返回合法的 `clarify`，未请求 SEC。问题已给齐公司、财年、指标和金额单位，额外询问是模型的规划判断。[运行记录](before/result.json) |
| 本轮修复后 | 820 Token | 一次实际 DeepSeek 请求生成 `execute` 计划，三个财年、三个指标和交付要求完整，核验 `verified`。财务工具读取两份固定 SEC 响应。[运行记录](after/result.json) · [研究答复](after/answer.md) |

修复向产品规划器提供规则已识别的公司、财年、指标及币种单位，说明一个计划可包含最多三个财年和多个指标。既有 JSON Schema、财务业务范围和覆盖校验继续适用。新增回归验证合法计划可执行、畸形 JSON 归为 `schema`、合法结构中的单位换用归为 `scope`、合法的模型澄清保留为 `clarify`。执行记录单独标记计划覆盖缺口。两次模型响应原文和运行轨迹保留于本地 Git 的 `before/runs/` 与 `after/runs/`，公开源代码包仅包含整理后的运行结果和答复。

## 验证结果与复现

- 全量自动化测试 192/192，含原 190 项和新增 2 项。主项目 188/188，评测工具 4/4。[测试日志](tests.log)
- `baseline`、`langgraph`、`pev`、`pev-assisted` 的冻结 Benchmark v1 离线回放各 24/24。每种入口的 12 份人工复核答复与归档逐字节一致。历史 v2 分数与失败记录保留。[回放摘要](v1-replay-summary.json)
- 从修复提交 `436b3b3` 导出后，在独立目录按锁文件创建新环境。复用已下载的依赖缓存离线安装 66 个包，按 README 命令完成微软与 Alphabet FY2024–FY2025 归档研究。两家公司覆盖完整、核验通过，生成 HTML、Excel、JSON 和执行轨迹。源代码包及 CI 已完成本地审核。[审核记录](release-audit.md)
- 微软与 Alphabet FY2024–FY2025 直连四个 SEC 端点，营收与自由现金流覆盖完整，核验通过，生成 HTML、Excel 和 JSON。[实时验证](sec-live/result.json)

```bash
uv run --offline --no-cache --locked python -m unittest discover -s tests -v
PYTHONPATH=. uv run --offline --no-cache --locked python -m unittest discover -s benchmark/tests -v
PYTHONPATH=. uv run --offline --no-cache --locked --env-file .env python scripts/verify-release.py assisted outputs/release-check/assisted
```

真实模型命令需要 DeepSeek 凭据并消耗 Token，财务工具使用固定归档。这里的修复前后运行是同一问题的诊断，历史评测按原题集、评分和实验口径报告。[历史评测](../../docs/evaluation.md)
