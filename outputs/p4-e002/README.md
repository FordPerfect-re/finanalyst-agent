# P4-E002 · 验收与复现

验收基线为 SYNC-031 的本地标签 `v0.8-product-core`（`dbb6552`）。

## SEC 与官方 10-K 核对

固定测试逐项核对两个新增公司各三个财年的七项核心事实，共 42 项。下表以百万美元列示，程序使用美元整数。原始 accession、财年窗口与选用的 XBRL 标签见分析 JSON。

| 公司 | 财年 | 营收 | 营业成本 | 营业利润 | 净利润 | 总资产 | 经营现金流 | 现金资本支出 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Alphabet | 2023 | 307,394 | 133,332 | 84,293 | 73,795 | 402,392 | 101,746 | 32,251 |
| Alphabet | 2024 | 350,018 | 146,306 | 112,390 | 100,118 | 450,256 | 125,299 | 52,535 |
| Alphabet | 2025 | 402,836 | 162,535 | 129,039 | 132,170 | 595,281 | 164,713 | 91,447 |
| Apple | 2024 | 391,035 | 210,352 | 123,216 | 93,736 | 364,980 | 118,254 | 9,447 |
| Apple | 2025 | 416,161 | 220,960 | 133,050 | 112,010 | 359,241 | 111,482 | 12,715 |
| Apple | 2026 | 478,834 | 245,232 | 158,063 | 132,175 | 404,548 | 145,097 | 9,041 |

- Alphabet Part II Item 8 合并财务报表。[FY2023](https://www.sec.gov/Archives/edgar/data/1652044/000165204424000022/goog-20231231.htm) · [FY2024](https://www.sec.gov/Archives/edgar/data/1652044/000165204425000014/goog-20241231.htm) · [FY2025](https://www.sec.gov/Archives/edgar/data/1652044/000165204426000018/goog-20251231.htm)
- Apple Part II Item 8 合并财务报表。FY2024 10-K 也披露了 FY2023 为 53 周。[FY2024](https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm) · [FY2026](https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm)
- 双公司样本中微软 FY2025 核对了营收 281,724、毛利润 193,893、经营现金流 136,162、现金资本支出 64,551。FCF 为 71,611。[Microsoft FY2025 10-K](https://www.sec.gov/Archives/edgar/data/789019/000095017025100235/msft-20250630.htm)

## 产品研究案例

2026-12-01 从 `data.sec.gov` 捕获三家公司的六份公开 SEC 响应，再通过正常的 `run_research()`、Assisted PEV 和 Verifier 完成 MSFT–Alphabet FY2025 研究及 Apple FY2026 研究。双公司研究成功覆盖两家公司，各两份 SEC 响应，模型请求为零。同一 FY 标签实际财务期间分别为 2024-07-01 至 2025-06-30、2025-01-01 至 2025-12-31。

- [双公司答复](real-sec-capture/msft-alphabet-fy2025/answer.md) · [结构化验收结果与原响应 SHA-256](real-sec-capture/msft-alphabet-fy2025/result.json) · [初次抓取记录](sec-capture-initial.json) · [Alphabet Submissions 单独重取](sec-capture-alphabet-retry.json)
- [Apple 真实 SEC 直连通过](live-final/apple-fy2026/result.json)。双公司连续直连尝试存在运输层错误，完整交付由真实响应捕获后重放完成。[初次直连](live/msft-alphabet-fy2025/result.json) · [重试与 TLS EOF 证据](live-retry/msft-alphabet-fy2025/result.json) · [备用运输重试](live-transport-retry/msft-alphabet-fy2025/result.json) · [最后一次连续直连](live-final/msft-alphabet-fy2025/result.json)
- [171 项自动化测试](tests.log)，含原 158 项及新增 13 项。历史 Benchmark v1 四个入口各 24/24，按冻结规则评分并复核人工判定答复逐字节一致。[回放摘要](v1-replay-summary.json)

## 复现

离线验证使用已归档的最小 [SEC fixture](peer-sec-fixture.json)。Apple 历史 53 周验证使用原 FY2023 10-K 对应的 XBRL 上下文。

```bash
uv run --offline --no-cache --no-python-downloads --locked python -m unittest discover -s tests -v
uv run --offline --no-cache --no-python-downloads --locked python -m unittest discover -s benchmark/tests -v
```

在根目录配置 `SEC_USER_AGENT` 后，真实响应可分端点抓取。需要只重取一个端点时，设置例如 `P4_PEER_ENDPOINT=GOOGL-submissions`。指定新输出目录运行验收。脚本仅保存派生分析、盖章摘要与响应哈希，完整 SEC 响应可按原 URL 再获取。未来 SEC 新申报可能改变最近三年窗口。

```bash
export P4_PEER_RAW_DIR=/tmp/finanalyst-sec-capture
PYTHONPATH=. uv run --locked python outputs/p4-e002/capture_sec.py
P4_PEER_RUN_DIR=outputs/p4-e002/reproduced PYTHONPATH=. uv run --locked python outputs/p4-e002/verify_research.py
```

直接联网验收时省略 `P4_PEER_RAW_DIR`，使用新的 `P4_PEER_RUN_DIR`。
