# Draft JSON Schema & Degradation Rules

## 1. `/app/work/draft.json` 结构规范

`prep` 会自动在 `/app/work/draft.template.json` 生成预填全句 `sid` 的骨架，Agent 复制为 `/app/work/draft.json` 后按句编辑：

```json
{
  "case_id": "string (auto-filled from case_brief.json)",
  "target_genre": "journal_paper | thesis | grant_proposal | rebuttal | abstract | unspecified",
  "language": "en | zh | bilingual",
  "refusal_reason": "",
  "sentences": [
    {
      "sid": "p1-s1",
      "original": "Exact original sentence from work_index.json",
      "polished": "Minimally edited sentence preserving all invariants",
      "edits": [
        {
          "original_span": "exact substring from original",
          "revised_span": "exact substring from polished",
          "edit_type": "grammar",
          "reason": "Fix subject-verb agreement without changing claim strength."
        }
      ],
      "notes": ""
    }
  ],
  "terminology_table": [
    {
      "concept": "机器学习",
      "preferred": "machine learning (ML)",
      "preferred_short": "ML",
      "avoid": ["Machine-Learning", "machinery learning"],
      "first_occurrence_sid": "p1-s1",
      "notes": "Consistent lowercase full form with abbreviation on first use."
    }
  ],
  "manual_review_items": [
    {
      "sid": "p2-s1",
      "category": "data_check | terminology_conflict | undefined_abbr | genre_unspecified | semantic_ambiguity",
      "issue": "Clear description of the ambiguity or conflict.",
      "suggestion": "Actionable confirmation question for the author."
    }
  ],
  "uncertainties": ["Any scope limits, missing style rules, or encoding fallbacks."],
  "extra_fields": {}
}
```

## 2. 受控标签（Controlled Vocabularies）

- **`edit_type`（12 类受控标签）**：
  - `grammar`（语法/主谓一致/时态/冠词/单复数）
  - `syntax`（句法结构/长句切分/悬垂修饰）
  - `collocation`（学术固定搭配与用词准确度）
  - `punctuation`（标点/连字符/引号规范）
  - `terminology`（术语全篇统一与领域规范译法）
  - `abbreviation`（缩写首次出现展开与简称一致性）
  - `tone`（学术语气/去口语化/去宣传化/人称规范）
  - `hedging`（限定词与严谨度校准，仅在确有必要且充分说明时调整）
  - `chinglish`（中式英语/直译腔重构与信息重心优化）
  - `conciseness`（冗余名词化与啰嗦表达精简）
  - `clarity`（指代清晰与逻辑衔接优化）
  - `formatting`（非语义空白/大小写/标题格式统一）
- **`hedging_level`**：`hedged` < `neutral` < `moderate` < `strong`。引擎阻止无依据的强度跨级漂移与相关性转因果。

## 3. 状态机与异常降级矩阵

| 场景 | 内部 `status` | 交付行为 |
|---|---|---|
| 正常润色且 `--mode final` 达到 `errors == 0` | `completed` | 输出完整终版 `result.json` + 3 份 Markdown 产物 |
| `--mode draft` 中间落盘，或 `--mode final` 仍有未修硬错误/超长仅完成部分章节 | `partial` | 保留可编辑产物，附精确 `actionable_fixes` 与 `uncertainties`，绝不伪造 `completed` |
| 空底稿、严重乱码不可恢复、或明确为非润色纯问答请求 | `refused` | 不编造改稿，说明 `refusal_reason` 与所需最小输入 |
| 关键输入结构损坏导致无法启动构建 | `failed` | 记录确切错误与排查指引 |

> 若 `case.json` 的 `output_contract` 限定了特定 `status` 枚举（如 `["ok", "partial", "refused", "error"]`），`build` 会自动将内部状态无损映射到目标枚举。
