# [ILLUSTRATIVE EXAMPLE ONLY] Minimal End-to-End Example

> **[ILLUSTRATIVE EXAMPLE ONLY]** 本目录仅用于演示 `intro-related-work-studio` 的输入结构、命令调用流程与产物格式；所有文献、方法与实验数值均为合成示意数据，**绝不代表也不替代**平台正式评测案例。

## 目录内容

- `input/case.json`：示意任务契约（含 `case_id` 与 `output_contract` 必填字段定义）。
- `input/task.md`：示意写作任务说明（语言、体裁与受众约束）。
- `input/our_method_results.md`：示意**本文自身方法与实验结果底稿**（归类为 `SELF-01`）。
- `input/references.bib`：示意**外部参考文献库**（4 篇两条技术路线的示意文献，归类为 `LIT-01`）。
- `sample_draft.json`：可完整通过确定性核验门禁的示意 `draft.json`。

## 复现命令（请使用临时目录运行，勿污染 Skill 目录）

```bash
python3 scripts/studio.py prep \
  --input-dir examples/minimal_example/input \
  --work-dir /tmp/intro_demo_work

python3 scripts/studio.py build \
  --work-dir /tmp/intro_demo_work \
  --out-dir /tmp/intro_demo_out \
  --draft examples/minimal_example/sample_draft.json \
  --mode final
```

运行成功后将在 `/tmp/intro_demo_out` 下生成：
1. `introduction_and_related_work.md`（可直接进入论文的引言与相关工作稿件 + 路线比较矩阵 + 来源边界说明）
2. `evidence_and_grouping_matrix.json`（分组矩阵、空白推导链、本文贡献逐字回链与引用核验明细）
3. `result.json`（动态对齐 `output_contract` 的原子结果）
