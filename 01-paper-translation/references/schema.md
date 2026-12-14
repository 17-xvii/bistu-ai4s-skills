# Draft Schema 与异常降级规范

本文件定义 `/app/work/draft.json` 的编辑格式、受控状态标签与异常处理约定，供 Agent 填写翻译草稿与 `studio.py build` 核验使用。

## 1. `draft.json` 顶层结构

```json
{
  "case_id": "string (从 case_brief.json 继承)",
  "translation_direction": "en->zh | zh->en | auto",
  "glossary": [
    {
      "term_id": "T001",
      "source_term": "band gap",
      "target_term": "带隙",
      "abbreviation": "Eg",
      "aliases": ["band gaps"],
      "allowed_variants": [],
      "forbidden_translations": ["能隙"],
      "locked": true,
      "keep_original": false,
      "note": "凝聚态物理与材料学通用规范译名"
    }
  ],
  "paragraphs": [
    {
      "paragraph_id": "P001",
      "section": "Abstract",
      "target_text": "完整忠实的译文，保留全部数字、单位、公式、图表编号与引用标记。",
      "rationale": "术语、长难句结构或指代关系的简要译法依据。",
      "status": "translated",
      "needs_manual_review": false
    }
  ],
  "uncertainties": [
    {
      "paragraph_id": "P004",
      "source_span": "marginal improvement",
      "candidate_translations": ["微弱提升", "边际提升"],
      "chosen": "微弱提升",
      "reason": "统计显著性未达标，需作者确认语气强弱",
      "manual_review_needed": true
    }
  ],
  "change_log": [
    "v1: 锁定核心术语并完成全篇初译",
    "v2: 修正图注术语一致性与 Eq. (1) 编号格式"
  ]
}
```

## 2. 受控标签说明

- **段落级 `status`**：
  - `translated`：已完成忠实翻译（默认）。
  - `partial`：原文局部残缺/模糊，仅译出可读部分，必须在 `uncertainties` 说明缺口。
  - `untranslatable`：纯图片公式/无文字层/损坏乱码导致无法可靠翻译，必须写明原因与人工接管位。
- **结果级 `status`**（`studio.py` 会按 `output_contract` 中的 `enum` 自动映射）：
  - `completed`（或 `success` / `ok`）：所有门禁通过且无不可译阻塞项。
  - `partial`：已产出有效部分结果，但存在原文缺失、扫描模糊、待人工确认项或未解决门禁项（附明确 `limits` 与人工接管位置）。
  - `unable_to_judge`：源文本严重语言混杂/信息不足无法判定核心语义。
  - `refused`：输入为空、文件损坏或完全无可读文本层，拒绝编造译文。

## 3. 异常输入与降级处置规则

1. **空输入 / 损坏 JSON / 无正文**：`prep` 不崩溃并记录 `ingest_warnings`；`build` 诚实输出 `refused`，列出缺失材料清单。
2. **PDF 无文字层 / 模糊扫描件 / 图片公式表格**：若预装 PDF/OCR 工具均无法提取可靠文本，保留页码定位并在 `uncertainties` 与 `limits` 中标明需人工补录或 OCR 复核的位置，绝不猜造数字或公式。
3. **参考文献缺失或语言混杂**：保留原文献引用标记（如 `[12]`）与原语种专名，禁止私自补全或重编号未在原文出现的参考文献。
4. **不确定译法**：统一登记至 `uncertainties`，禁止在 `target_text` 正文中残留未登记的 `TODO`、`TBD`、`[?]`、`[待译]`。
