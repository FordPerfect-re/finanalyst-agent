# P3-E002 · 编排迁移验证

2026-11-28（Asia/Shanghai）完成 Benchmark v1 采样。两条 Harness 使用相同任务集、FY2024–FY2026 固定 SEC 输入和 P3-E001 评分规则。任务集与 SEC 数据的 SHA-256 与 P3-E001 一致。迁移前源码、锁文件和原始证据保存在本地 Git 标签 `v0.2-custom-harness`（`7d0ae37`）。

- P3-E001 的 96 项自动化测试继续通过，另加 15 项 LangGraph 专项测试，一共 111 项通过。专项覆盖普通对话、单工具、同轮多工具、非法调用、三项预算、调用 ID、缓存和报告复用、部分成功恢复和安全日志。
- [自研 Harness 回放](baseline-replay/summary.json)与 [LangGraph 回放](langgraph-replay/summary.json)各通过 24/24。逐次自动检查、最终评分、终止状态和请求计数一致。每条 Harness 都有 42 个逻辑轮次、45 次模型请求、18 次工具调用及 30 次固定 SEC 响应请求。需人工复核的 12 条答复与 P3-E001 回放逐字一致，保留同一评分。
- 两条回放各有三次注入模型超时，同轮重试后成功。没有供应商 Token 用量。

## DeepSeek 真实联调

使用 `deepseek-flash` 和固定 SEC 数据，每个真实用例运行三次。40 次模型请求的服务端用量均完整，输入 131,878、输出 15,995、总计 147,873 Token。共 19 次工具调用和 32 次固定 SEC 响应请求。

| LangGraph 真实模型用例 | 通过 | p50（秒） | p95（秒） | 已报告 Token |
| --- | ---: | ---: | ---: | ---: |
| 普通对话 | 3/3 | 0.571 | 0.680 | 1,704 |
| 微软财务查询 | 3/3 | 1.676 | 1.889 | 25,629 |
| 综合研究 | 2/3 | 12.058 | 18.505 | 36,353 |
| Excel 导出 | 3/3 | 2.143 | 2.168 | 48,583 |
| 不支持公司 | 3/3 | 1.791 | 2.610 | 2,544 |
| 缺失数据 | 3/3 | 4.408 | 5.619 | 27,403 |
| SEC 超时 | 2/3 | 2.460 | 3.202 | 5,657 |
| **总体** | **19/21（90.5%）** | **2.143** | **12.058** | **147,873** |

- 综合研究第 1 次的财年、单位、来源、数值与现金流恒等式通过核对。答复将净利润上升和 FCF 下降归为同一个扩张性投资周期的两个侧面，三年汇总数据只支持同期变化及 FCF 的算术分解，依据现行 grounding 条目判为失败。[答复](langgraph-live/research-01/answer.md)
- SEC 超时第 2 次由模型发出两条不同 ID 的财务工具请求，均为预设失败。SEC 请求由预期的两次增至四次。最终回复如实说明无法验证金额，按原工具与 SEC 序列规则判为失败。[答复](langgraph-live/sec-timeout-02/answer.md)

[真实汇总](langgraph-live/summary.json) · [人工复核](langgraph-live/review.json) · [运行清单](langgraph-live/manifest.json)

真实矩阵仍低于 Benchmark v1 的 100% 质量门槛。P3-E001 自研版本实测为 18/21、p50 2.142 秒、p95 8.316 秒、142,402 Token。两次实测独立进行，每用例仅三次，差异无法归因于编排框架。[P3-E001 基线](../p3-e001/README.md)

## 复现

```bash
uv run --offline --no-cache --no-python-downloads --locked python -m benchmark.evaluate run \
  outputs/p3-e002/baseline-replay-new --mode replay --harness baseline --repeat 3
uv run --offline --no-cache --no-python-downloads --locked python -m benchmark.evaluate run \
  outputs/p3-e002/langgraph-replay-new --mode replay --harness langgraph --repeat 3
uv run --offline --no-cache --no-python-downloads --locked --env-file .env python -m benchmark.evaluate run \
  outputs/p3-e002/langgraph-live-new --mode live --harness langgraph --repeat 3
```

按旧评分条目填写各次运行的 `review.json`，再运行 `python -m benchmark.evaluate score <运行目录>`。
