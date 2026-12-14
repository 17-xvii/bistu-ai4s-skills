# Draft JSON Schema 与受控标签规范

`/app/work/draft.json` 是由 Agent 编写、交给 `scripts/studio.py build` 进行确定性审计与渲染的结构化底稿。

## 顶层字段结构

```json
{
  "case_id": "<与 case_brief.json 一致>",
  "status": "completed | partial | refused",
  "language": "zh | en",
  "citation_style": "author_year | numeric | citekey",
  "background": {
    "prose": "研究背景正文（直入领域脉络、具体问题与技术约束，禁用空转套话）",
    "problem_context": "一句话界定核心待解问题",
    "technical_constraints": ["约束1", "约束2"],
    "cited_keys": ["chen2022global"]
  },
  "related_work": {
    "comparison_dimensions": ["问题设定", "方法路线", "数据与评价", "适用条件与局限"],
    "groups": [{
      "group_id": "G1", "name": "按方法或问题命名的技术路线",
      "comparison_focus": "该组核心取舍", "paper_keys": ["chen2022global"],
      "synthesis": "跨文献综合比较（禁止逐篇摘要拼接）",
      "applicability_and_limits": "适用条件与共同局限"
    }],
    "prose": "按路线分组比较的相关工作正文（含显式比较语词与局限总结）"
  },
  "research_gap": {
    "prose": "由已引文献共同局限或冲突推出的研究空白承接段",
    "gaps": [{
      "id": "GAP-1", "gap_statement": "明确可核查的研究空白",
      "derived_from_groups": ["G1", "G2"], "supporting_citations": ["chen2022global"],
      "evidence_summary": "文献局限/冲突摘要", "how_our_work_addresses": "本文填补方式",
      "claim_type": "literature_derived | author_judgment"
    }]
  },
  "contributions": [{
    "id": "C1", "claim": "可核对的本文贡献陈述（定量数值必须源自 SELF-* 底稿）",
    "addresses_gap_ids": ["GAP-1"], "claim_type": "evidence_backed | author_judgment",
    "scope_boundary": "适用范围与实验前提边界",
    "evidence_anchors": [{
      "source_id": "SELF-01", "paragraph_id": "SELF-01:P003",
      "verbatim_quote": "从 SELF-01:P003 逐字复制的连续子串（>=8字符）"
    }]
  }],
  "author_judgments": [{"statement": "判断性表述", "rationale": "推导依据"}],
  "uncertainty": ["材料缺口、冲突或未确认项"],
  "human_confirmation_items": ["需论文作者最终确认的事项"],
  "change_records": [{"note": "修改记录摘要"}]
}
```

## 受控标签与异常降级规则

- **`claim_type`**：`evidence_backed`（由 `SELF-*` 原文逐字锚点直接支撑）；`literature_derived`（由 `LIT-*` 文献共同局限推出）；`author_judgment`（推论性判断，导出时自动标注 `[Author Judgment]`，且不可替代全部贡献的原文锚点）。
- **引用语法与核验**：支持 `[@key]`、`[1]`、`(Author et al., 2023)`、`Author et al. (2023)`、`（作者等, 2023）`、`作者等（2023）`；每条引用必须命中 `literature_catalog` 且作者/年份零错配。
- **诚实降级（`partial` / `refused`）**：当 `missing_materials` 非空（文献库空、本文底稿缺失或文件不可解析）时，须申报 `partial`/`refused` 并在 `uncertainty` 写明缺口；强行申报 `completed` 会被 `build --mode final` 拦截（exit code 2）。诚实降级允许缺失对应模块，但仍严禁编造引用、假锚点与空转套话。
