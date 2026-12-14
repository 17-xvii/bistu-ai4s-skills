# Minimal Illustrative Example (`[ILLUSTRATIVE EXAMPLE ONLY]`)

> **[ILLUSTRATIVE EXAMPLE ONLY]** 本目录仅用于演示 `nanopublication-studio` 的输入结构、Draft JSON 写法与 `prep -> build` 端到端运行流程，**绝非正式评测案例或预制答案**。

## 目录结构

- `input/case.json`：最小模拟任务配置与 `output_contract`。
- `input/task.md`：最小模拟任务说明。
- `input/paper_demo.md`：虚构科研短文（含复合实验结论、定量直接证据、推测性讨论与缺失 license 字段）。
- `draft.json`：按原子断言规范编写的示例草稿（含 `direct_evidence` 与 `indirect_inference` 分级演示）。

## 复现命令

```bash
python3 ../../scripts/studio.py prep \
  --input-dir input \
  --work-dir /tmp/np_demo_work

python3 ../../scripts/studio.py build \
  --work-dir /tmp/np_demo_work \
  --out-dir /tmp/np_demo_out \
  --draft draft.json \
  --mode final
```

运行后在 `/tmp/np_demo_out/` 可检视 `result.json`、`nanopubs.jsonld`、`nanopubs.trig` 与 `nanopubs_report.md`。
