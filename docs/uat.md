# 用户验收测试 / User acceptance testing

在仓库根目录执行。首次启动建议使用无凭据的归档模式，方便逐项对照结果。

```bash
uv sync --locked
uv run --locked streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514 --server.headless true
```

打开[本地研究终端](http://127.0.0.1:8514)。在侧栏选择「归档数据演示」。每次切换用例后，确认侧栏的公司和财年与请求一致。

| 用例 | 输入或操作 | 预期结果 |
| --- | --- | --- |
| 单公司 | 微软 FY2025 的营收和自由现金流。 | FY2025 截至 2025-06-30，营收 281,724,000,000 美元，自由现金流 71,611,000,000 美元，可查看原始 SEC 申报 |
| 双公司 | 比较微软与 Alphabet FY2024–FY2025 的营收和自由现金流。 | 两家公司均完整覆盖，微软和 Alphabet 的 FY2025 分别截至 6 月 30 日和 12 月 31 日。下载 HTML、Excel、JSON，核对营收与实际财年。Excel 金额为数值单元格 |
| 数据缺失 | 微软 FY2024 的 ROE。 | 显示缺少期初余额的原因，任务标记为部分成功，缺失值不填零 |
| 超出范围 | 微软最近五个完整财年的营收。 | 明确标记财年覆盖限制，执行记录不显示完整交付 |
| 会话复用 | 双公司用例完成后，下载报告并再次提交相同任务。 | 会话复用结果，无额外模型请求或 SEC 取数 |

## 可选实时验收

停止归档实例。复用既有配置或建立本地配置，填写 `SEC_USER_AGENT`（EDGAR 联系姓名和邮箱）。只有辅助规划用例需要 `DEEPSEEK_API_KEY`，并设置 `LLM_PROVIDER=deepseek`。

```bash
test -f .env || cp .env.example .env
uv run --locked --env-file .env streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514 --server.headless true
```

- 切换到「实时 SEC 研究」，运行双公司用例。核对实时模式、每家公司的覆盖与申报来源。SEC 超时或连接失败时，记录实际报错以及两家公司的状态。
- 验证模型辅助规划时，将范围切换到微软 FY2024–FY2026，提交「请对照微软 FY2024–FY2026 的营业收入、营业利润率和自由现金流，用十亿美元汇总金额。」核对三个财年、三个指标、金额单位与百分比；在执行记录查看真实模型请求、Token 及验证结果。模型偏差或网络错误应如实记录。
- 记录测试日期、模式、用例、实际状态及证据。截图和日志不要包含邮箱、API Key 或 .env 内容。

[环境变量模板](../.env.example) · [实时 SEC 历史记录](../outputs/p4-e005-fix/sec-live/result.json) · [评测与复现](evaluation.md)
