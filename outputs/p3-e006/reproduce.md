# P3-E006 · 复现方法

在项目根目录执行。报告封存的运行证据位于本目录。命令以兼容锁文件的 Python 3.12 和 uv 为前提。`--offline` 约束 uv 的依赖解析。

## 复核既有证据

本步骤无需网络。复核脚本检查回放答复与历史原答复逐字节相同后，才沿用相应的人工条目。真实样本复用本轮逐项人工记录。重新生成 JSON 汇总及静态图。

```bash
uv run --offline --no-cache --no-python-downloads --locked python -m benchmark.compare_report outputs/p3-e006
uv run --offline --no-cache --no-python-downloads --locked python -m benchmark.compare_chart outputs/p3-e006
```

## 重新运行全部回归、恢复专项和 v1 回放

```bash
uv run --offline --no-cache --no-python-downloads --locked python -m unittest discover -s tests -q
uv run --offline --no-cache --no-python-downloads --locked python -m unittest discover -s benchmark/tests -q
uv run --offline --no-cache --no-python-downloads --locked python -m unittest discover -s tests -p test_checkpoint.py -v

run_dir=outputs/p3-e006-reproduction
for harness in baseline langgraph pev pev-assisted; do
  uv run --offline --no-cache --no-python-downloads --locked python -m benchmark.evaluate run \
    "$run_dir/v1-replay/$harness" --mode replay --harness "$harness" --repeat 3
done
```

回放收集程序生成待人工评分的矩阵时返回 3。回放离线模拟模型响应，轨迹中的请求为模拟尝试，不产生 DeepSeek Token。完成上面的报告汇总步骤后会按照归档的逐字匹配结果复核评分。

## 重新采样 v1 和 v2

真实请求由 DeepSeek 完成，金融工具读取固定 SEC fixture。采样会消耗 API 用量。预算和停止条件见 [预案](protocol.md)。

```bash
uv run --offline --no-cache --no-python-downloads --locked --env-file .env \
  python -m benchmark.compare outputs/p3-e006-reproduction/live
```

以新运行的 case 与 run ID 填写各架构的 `live/v1/<harness>/review.json`。v1 逐项布尔值的规则在对应 manifest。按预案复核 v2，再以本目录的 `v2-review.json` 为格式示例逐条写入新目录。复核者须依据新答复重新判定。最后在新目录执行汇总和制图命令。真实采样的答复、时延和用量可能变化。输入哈希、环境、预算、模型别名、各次 trace 和实际交付文件均留在相应目录。
