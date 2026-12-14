# Nanopublication Draft Schema & Controlled Rules

## 1. Draft JSON Structure (`draft.json`)

```json
{
  "summary": "1-3 句全局抽取总结，说明拆解范围、直接/间接证据分布与主要局限",
  "status_override": null,
  "sources": [
    {
      "source_id": "S1",
      "title": "原文实际标题（缺失填 null）",
      "authors": ["Author A", "Author B"],
      "year": 2024,
      "identifier": "doi:10.xxxx/xxxxx 或 null",
      "version": "v1 / preprint / published 或 null",
      "license": "CC-BY-4.0 或 null",
      "venue": "期刊或会议名，缺失填 null"
    }
  ],
  "claims": [
    {
      "claim_id": "C001",
      "statement": "单一可判断真假的原子科学断言（严禁塞入整段摘要）",
      "subject": "主语实体（精准界定对象）",
      "predicate": "受控谓词（见下方词表）",
      "object": "宾语实体或定量结论",
      "conditions": ["实验体系/剂量/数据集/样本量/统计条件，未报告写 unspecified_in_source"],
      "evidence_level": "direct_evidence | indirect_inference | conflicting_evidence | unsupported",
      "confidence": "high | medium | low",
      "confidence_rationale": "置信度判定依据（结合统计显著性、复现性或局限）",
      "inference_rationale": "仅 indirect_inference/conflicting_evidence 必填的推理或冲突说明",
      "evidence": [
        {
          "source_id": "S1",
          "paragraph_id": "S1:P003",
          "quote": "原文逐字最小充分证据子串（系统自动校验并回填 char_span）",
          "page": null,
          "figure_or_table_ref": null
        }
      ],
      "uncertainty_notes": []
    }
  ],
  "uncertainties": ["未报告的边界条件、缺失元数据或无法判断的结论"],
  "limitations": ["扫描版缺文本层、图表原始数值未给等材料限制"],
  "human_takeover_points": ["建议人工复核的具体段落、图表或冲突项"],
  "extra_fields": {}
}
```

## 2. Controlled Vocabularies (`references/predicate_vocab.json`)

- **受控谓词（22 个）**：`increases`, `decreases`, `causes`, `inhibits`, `activates`, `improves`, `degrades`, `outperforms`, `underperforms`, `reduces`, `associated_with`, `correlates_with`, `binds_to`, `interacts_with`, `predicts`, `requires`, `measured_as`, `classified_as`, `differs_from`, `no_significant_effect_on`, `supports`, `contradicts`。
- **证据等级 (`evidence_level`)**：
  - `direct_evidence`：原文直接报告的实验/定量/明确结论；不得用于推测性语句（如 `speculate`、`hypothesize`、`可能暗示`）。
  - `indirect_inference`：跨句或背景综合推论；必填 `inference_rationale`，`confidence` 上限为 `medium`。
  - `conflicting_evidence`：材料内部或多源存在相反结论；必须保留冲突双方证据并说明条件差异。
  - `unsupported`：任务询问或待核验主张在原文找不到支撑片段；禁止强行绑定无关引文。
- **页码红线**：仅当 `ingest_brief.md` 标明 `has_pdf_page_numbers: true` 或段落存在显式页码时允许填 `page`；否则必须填 `null`。

## 3. Degradation & Status Rules

| 触发条件 | 最终 `status` | 处理要求 |
|---|---|---|
| 全部断言通过原子粒度、逐字证据、元数据与四图校验 | `completed` | 输出完整 `result.json`、`nanopubs.jsonld`、`nanopubs.trig`、`nanopubs_report.md` |
| 部分材料缺文本层/仅含图表引用/存在少量未解析片段 | `partial` | 保留可核验断言，写清 `limitations` 与 `human_takeover_points` |
| 原文未报告目标问题或证据互相抵消无法下结论 | `unable_to_determine` | 不把无法判断写成事实，明示冲突或缺失依据 |
| 输入目录为空、文件损坏或全扫描 PDF 无可读文本层 | `refused` | 输出空断言列表、诚实 `status_reason` 与人工接管指引 |
