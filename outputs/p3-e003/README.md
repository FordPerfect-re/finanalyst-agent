# P3-E003 · Planner–Executor–Verifier 验收记录

2026-11-29（Asia/Shanghai）按原 Benchmark v1 完成采样与复核。原任务、评分、SEC 固定输入及 P3-E001、P3-E002 的证据均保留。开始迁移前，本地提交 `0096d24` 和标签 `v0.3-langgraph-harness` 保存 SYNC-023 已验收版本。原自研版本仍由 `v0.2-custom-harness`（`7d0ae37`）及独立运行入口保护。

| 正式矩阵 | 通过 | 模型请求 | 财务工具调用 | 固定 SEC 请求 | p50（秒） | p95（秒） | 已上报 Token |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| [PEV 离线回放](pev-replay/summary.json) | 24/24 | 9 | 18 | 30 | 0.001860 | 0.506221 | — |
| [PEV 真实模式](pev-live/summary.json) | 21/21 | 3 | 18 | 30 | 0.003151 | 0.594661 | 259 |

正式真实模式中的三次 DeepSeek `deepseek-flash` 请求全来自普通对话，输入 117、输出 142 Token，用量完整。Planner、财务执行、核验与修正的新增模型请求为零。另一次实现验证预跑产生三次普通对话请求及 249 Token。正式矩阵的财务用例使用 FY2024–FY2026 固定 SEC 响应，耗时包含本地取数、计算、核验、Excel 导出及三次普通对话的 API 往返。真实 SEC 网络耗时未包含在内。

- 既有 111 项测试和新增 18 项专项测试共 129 项通过。专项验证合法金额缩放和舍入、报告生成、来源与财年校验、调用耗尽、单次修正及结果恢复。
- 真实模式中七类均 3/3，12 条财务任务标记为 `verified`，3 条预设 SEC 超时均标记为 `data_unavailable` 并通过错误披露评分，其余 6 条为 `not_applicable`。正式矩阵未触发修正，注入错误的专项测试覆盖修正成功、修正失败并保留分析、无效来源禁止作为部分成果。
- 复核沿用原人工条目。综合研究、缺失指标、公司范围和 SEC 超时四种答复在两个模式下各自逐字一致。逐类复核，核对其余样本 SHA-256 与被审核样本一致。[人工复核](pev-live/review.json)
- [P3-E001 首次研究](../p3-e001/live-v1-network/research-01/answer.md)未逐年给出 10-K 并错标差额金额单位，[第三次研究](../p3-e001/live-v1-network/research-03/answer.md)将跨年变动表述为 FY2026 变动。专项测试纳入原答复中的金额、单位、财年和来源错配。[PEV 研究答复](pev-live/research-01/answer.md)
- [P3-E002 研究样本](../p3-e002/langgraph-live/research-01/answer.md)的投资周期归因超出财报证据。原句作为负例，验证器拒绝将自由文本纳入财务陈述。
- [P3-E001](../p3-e001/live-v1-network/sec-timeout-03/answer.md) 和 [P3-E002](../p3-e002/langgraph-live/sec-timeout-02/answer.md) 均出现 SEC 超时后的额外取数。PEV 的三个正式样本各执行一次财务工具，发出两次固定 SEC 端点请求，保留 `sec_timeout`，零报告、零模型请求。[PEV 超时答复](pev-live/sec-timeout-01/answer.md)

本轮正式矩阵无失败样本。通过率限于已识别的 v1 提示、MSFT 完整财年和固定数据。真实模式和历史矩阵的财务编排不同，用量及耗时是各自的观察值。自由文本因果关系和实时 SEC 网络性能仍未覆盖。

## 复现

```bash
LLM_PROVIDER=deepseek uv run --locked --env-file .env python -m finanalyst_agent \
  --agent-harness pev --llm-agent-prompt '请只回复：你好，今天见！'

uv run --offline --no-cache --no-python-downloads --locked python -m benchmark.evaluate run \
  outputs/p3-e003/pev-replay-new --mode replay --harness pev --repeat 3
uv run --offline --no-cache --no-python-downloads --locked --env-file .env python -m benchmark.evaluate run \
  outputs/p3-e003/pev-live-new --mode live --harness pev --repeat 3
```

填写 `review.json` 后运行 `python -m benchmark.evaluate score <运行目录>`。直接执行实际 SEC 财务任务时，沿用 `--sec-user-agent` 或 `SEC_USER_AGENT`。
