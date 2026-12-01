# P4-E004 · Streamlit 研究终端验收

SYNC-033 正式批准 P4-E003，达成 M13。基线保存在 `v0.10-research-report`（`22116f8`）。P4-E004 已完成开发与本地验证，等待总控验收。

## 启动与复现

```bash
uv sync --locked
uv run --locked streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514
```

浏览器打开 `http://127.0.0.1:8514`。在归档数据演示模式中选择左侧示例问题，点击「执行研究」。侧栏也可设置公司、起止财年和分析主题。当前设置和已执行任务各自显示数据模式。

实时 SEC 模式需在启动环境配置 `SEC_USER_AGENT`。如从本地 `.env` 读取配置，可以使用 `uv run --locked --env-file .env streamlit run streamlit_app.py --server.address 127.0.0.1 --server.port 8514`。规则复杂的实时任务仍需要 `LLM_PROVIDER=deepseek` 及既有 DeepSeek 配置。

## Safari 实际运行

| 场景 | 浏览器观察 |
| --- | --- |
| 微软 FY2024–FY2026 | 状态为「研究完成 · 归档数据演示」，FY2026 营收 331.839 十亿美元并显示实际财年。实际下载 HTML |
| 微软与 Alphabet FY2024–FY2025 | FY2025 营收分别为 281.724 和 402.836 十亿美元，实际财年截止日分别是 6 月 30 日和 12 月 31 日。查看趋势、SEC 申报及 XBRL 入口，实际下载 Excel、JSON 及执行记录 |
| 双公司 FY2025–FY2026 | 标记「研究部分完成」，注明未取得 Alphabet FY2026 核验值，其他可用数据及报告仍可访问 |
| 实时模式缺少联系信息 | 提示配置 `SEC_USER_AGENT`，保留明确的数据模式 |
| 重复提交同一双公司请求 | 两次在界面看到相同运行编号。下载的执行记录含归档模式、核验结果和两个成功的财务工具调用 |

- [微软概览截图](screenshots/microsoft-terminal-cropped.jpg) · [双公司趋势截图](screenshots/microsoft-alphabet-terminal-cropped.jpg)
- [微软 HTML](microsoft.html) · [双公司 Excel](microsoft-alphabet.xlsx) · [双公司 JSON](microsoft-alphabet.json) · [双公司执行记录](microsoft-alphabet-trace.json)

浏览器案例使用 P4-E002 的归档 SEC 分析快照。双公司执行记录为两个成功的财务工具调用、零模型请求。核对下载的 HTML、JSON 和 Excel 含一致的归档标识，双公司工作簿中的营收与 JSON 一致且包含五张原生图表。本轮浏览器验收未发送实时请求。实时 SEC 成功、连接故障和 Token 遥测分别由受控集成测试验证。

## 自动化验证

原有 179 项及新增 10 项 UI 集成测试全部通过，共 **189/189**。新增测试覆盖真实 Streamlit 脚本、单公司及双公司、多种下载、来源、模式标识、财年遗漏、未支持请求、SEC 错误、模型用量及会话重复操作。同一双公司实时测试两家公司的各两个 SEC 端点仅访问一次，重运行与再次提交复用结果。[测试日志](tests.log)

冻结 Benchmark v1 四个历史 Harness 各 **24/24**。待人工判定的答复与已归档答案逐字节一致，沿用原评分。[回放摘要](v1-replay-summary.json)

```bash
uv run --offline --no-cache --locked python -m unittest discover -s tests -v
uv run --offline --no-cache --locked python -m unittest discover -s benchmark/tests -v
```
