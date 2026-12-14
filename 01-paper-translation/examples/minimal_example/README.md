# Minimal Example `[ILLUSTRATIVE EXAMPLE ONLY]`

> **重要声明**：本目录全部内容均为合成的最小调用示意材料（`[ILLUSTRATIVE EXAMPLE ONLY]`），仅用于演示接口格式与完整工作流，**不代表且绝不冒充平台正式测评案例或标准答案**。

## 目录结构

- `input/case.json`：示例案例契约（含 `case_id`、`output_contract` 必填字段与 `status` 枚举、预置锁定术语）。
- `input/task.md`：示例任务说明。
- `input/sample_paper.md`：微型合成科研论文节选（含标题、摘要、正文、公式、图注、表注、结论、数字单位、引用与否定/限定句）。
- `sample_draft.json`：对应 `[ILLUSTRATIVE EXAMPLE ONLY]` 示例草稿，可直接用于复现 `build --mode final`。

## 本地一键复现命令

```bash
# 1. 预处理并抽取段落索引、保护清单与候选术语表
python3 scripts/studio.py prep \
  --input-dir examples/minimal_example/input \
  --work-dir /tmp/paper_trans_demo/work

# 2. 分页检索查看原文段落、跨页上下文与保护要素
python3 scripts/studio.py read \
  --work-dir /tmp/paper_trans_demo/work --start 0 --limit 10

# 3. 执行确定性核验并导出双语对照、术语表、核验报告与原子 result.json
python3 scripts/studio.py build \
  --work-dir /tmp/paper_trans_demo/work \
  --out-dir /tmp/paper_trans_demo/output \
  --draft examples/minimal_example/sample_draft.json \
  --mode final
```
