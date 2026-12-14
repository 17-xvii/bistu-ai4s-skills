---
name: academic-polishing
description: "Sentence-level academic language polishing with deterministic invariant conservation (numbers, units, formulas, LaTeX, citations, cross-references), hedging-strength preservation, terminology/abbreviation consistency, minimal-edit auditing, and traceable change logs. Use when: polishing English, Chinese, or bilingual academic manuscripts, abstracts, grant proposals, theses, or rebuttal letters while preserving author intent and evidence anchors. NOT for: open-ended Q&A, literature search, inventing scientific content, full-paragraph ghostwriting, or tasks that do not involve editing existing academic text."
---

# Academic Language Polishing Skill (`academic-polishing`)

本 Skill 专用于学术论文、学位论文、基金申请书、审稿回复与中英文摘要的**分句级最小编辑润色**，严格围绕评审四大核心落地：
- **改得对**：真实消除语法、句法、搭配、标点与中式英语硬伤，而非换一种说法掩盖问题；
- **说得像**：贴合目标文体与语域，保证术语与缩写全篇一致；
- **没改坏**：100% 守住数值、单位、公式、LaTeX、引用、图表指向、限定词强度与逻辑极性；
- **讲得清**：每处修改可溯源至精确原文片段、改文片段、受控修改类型与具体理由。

## 1. 触发边界与不适用场景

- **应触发**：输入包含待润色的学术文本（纯文本、Markdown、LaTeX 片段或 JSON 章节稿），需要输出润色后完整文稿与逐句修改说明。
- **拒绝擅自改写**：若任务为纯内容问答、文献查询、缺失有效底稿或底稿严重乱码不可恢复，不得凭空编造改稿；应在 `draft.json` 填写 `refusal_reason` 并由 `build` 诚实输出 `status: "refused"`。

## 2. 六条硬红线（Hard Guardrails）

1. **禁止整段重写与静默改动**：按 `prep` 分配的句号 `sid`（如 `p1-s1`）执行外科手术式最小编辑；凡 `polished != original`，必须在 `edits` 中登记精确命中原文的 `original_span`、精确命中改文的 `revised_span`、受控 `edit_type` 与具体 `reason`。
2. **数值、单位、公式、引用与图表 100% 守恒**：严禁改动数值有效位、正负号、误差棒（`±`）、显著性（`p < 0.01`）、单位大小写、公式、`\cite`/`\ref`/`\eqref`/`\label`、引用编号（`[1-3]`、作者-年份）及图表指向（`Fig. 2`、`Table 1`、`图1`）。怀疑原文数据有误时，保持原值不变并记入 `manual_review_items`。
3. **限定词强度与逻辑极性守恒**：严禁把原文审慎限定（`may`/`might`/`suggest`/`indicate`/`可能`/`提示`）加强为绝对断言（`prove`/`demonstrate`/`definitely`/`证实`/`必定`）；严禁把相关性（`associated with`/`相关`）偷换为因果（`causes`/`导致`）；严禁静默削弱强结论或翻转否定极性。
4. **术语全篇一致与缩写规范首现**：全篇回扫输入术语表与稿件自建术语表，清除禁用变体及连字符/大小写漂移；缩写须在首次出现处以 `Full Name (ABBR)` 展开；不得编造原文缺失的未知缩写全称；输入术语表内部冲突必须在 `manual_review_items` 显式标注。
5. **诚实降级与边界透明**：严禁依据错误标签编造底稿、补充材料外事实或虚构平台基准分。目标文体不明时采用保守学术期刊语域并提示人工确认；未清零硬错误时严禁伪造 `completed` 状态。
6. **早落盘、双通道审校**：先通过 `build --mode draft` 落盘诚实可编辑产物并读取 `actionable_fixes`，全部 `severity == "error"` 清零后再执行 `build --mode final`。

## 3. 执行预算与四阶段节奏（900s / 64 requests / 16384 tokens）

| 阶段 | 时间窗 | 核心动作 | 关键产出 |
|---|---|---|---|
| **S1 拆解与锚定** | 0–120s | 运行 `prep` 解析 `/input`、提取 `output_contract`、分句编号并扫描锁定实体/限定词/术语冲突；长文按需 `read` 分页浏览 | `/app/work/ingest_brief.md`、`draft.template.json` |
| **S2 分句编辑与早落盘** | 120–420s | 基于 `draft.template.json` 与 [references/style_rules.md](references/style_rules.md) 逐句最小编辑并撰写修改理由，保存 `/app/work/draft.json` 后跑 `build --mode draft` | 诚实中间态 `/app/output/result.json` 与 `actionable_fixes` |
| **S3 确定性核验与修复** | 420–720s | 按 `actionable_fixes` 逐项清零硬错误（守恒漂移、限定词强化、静默编辑、术语残留、缩写先用后定义等），重跑 `build --mode draft` 至 `errors == 0` | 0-error 确定性闭环 |
| **S4 终版封装与验收** | 720–900s | 运行 `build --mode final` 原子写入全部交付件，检查 `result.json` 必填契约字段与三份 Markdown 产物完整性 | 可直接复核终版交付 |

## 4. `$SKILL_DIR` 自动探测与两条核心命令

先自动探测 Skill 根目录（兼容 Harbor `/skills/weekly-skill`、`/app/submission` 与本地运行）：

```bash
SKILL_DIR=""
for cand in "/skills/weekly-skill" "/app/submission" "$(pwd)"; do
  if [ -f "$cand/scripts/studio.py" ]; then SKILL_DIR="$cand"; break; fi
done
test -n "$SKILL_DIR" || { echo "ERROR: studio.py not found"; exit 1; }
```

### 主命令 1：`prep`（输入解析、分句锚定与骨架生成）

```bash
python3 "$SKILL_DIR/scripts/studio.py" prep \
  --input-dir /input \
  --work-dir /app/work
```

- 自动读取 `/input/case.json`、`task.md` 及实际底稿/术语表文件（支持 JSON / Markdown / TXT / LaTeX / CSV / TSV），绝不凭标签猜测正文。
- 动态提取 `case_id`、`output_contract` 必填字段与 `status` 枚举，自动识别空稿、编码回退、目标文体缺口与术语表内部冲突。
- 输出 `ingest_brief.md`（必先阅读）、`case_brief.json`、`work_index.json` 与预填全句的 `draft.template.json`。
- *长文按需分页与风险检索*：

```bash
python3 "$SKILL_DIR/scripts/studio.py" read --work-dir /app/work --start 0 --limit 25 --only-risks
```

### 主命令 2：`build`（确定性核验与原子交付）

将 `draft.template.json` 复制并编辑为 `/app/work/draft.json`（完整结构见 [references/schema.md](references/schema.md)），按两步执行：

```bash
# 阶段 S2/S3：尽早落盘诚实草稿并获取紧凑 actionable_fixes
python3 "$SKILL_DIR/scripts/studio.py" build \
  --work-dir /app/work \
  --out-dir /app/output \
  --draft /app/work/draft.json \
  --mode draft

# 阶段 S4：全部 error 清零后封装终版（契约有额外自定义字段时传 --extra-fields <json>）
python3 "$SKILL_DIR/scripts/studio.py" build \
  --work-dir /app/work \
  --out-dir /app/output \
  --draft /app/work/draft.json \
  --mode final
```

## 5. 常见阻断错误码速修表

| 错误码 | 触发原因 | 精准修复方式 |
|---|---|---|
| `NUM_UNIT_DRIFT` / `FORMULA_LATEX_DRIFT` | 数值精度、符号、单位、公式或 LaTeX 命令被改坏 | 逐字符恢复原始不变量；若怀疑原文数据有误，保留原值并记入 `manual_review_items` |
| `CITATION_DRIFT` / `CROSSREF_DRIFT` | 引用编号/key/作者年份或 `Fig./Table/Eq.` 指向变更 | 按 `work_index.json` 原句锚点完整恢复 |
| `HEDGING_STRENGTHENED` / `HEDGING_WEAKENED` | 限定词强度升级或核心断言静默削弱 | 恢复原强度限定词；若仅删去宣传词（如 `revolutionary`），保留原事实确定性并标 `edit_type: "tone"` |
| `CORRELATION_TO_CAUSATION` / `NEGATION_DRIFT` | 相关性升级为因果或否定极性翻转 | 恢复相关性动词或原始肯定/否定真值 |
| `UNLOGGED_EDIT` / `PHANTOM_EDIT` / `OVER_REWRITE` | 静默改句、span 未命中原/改文或整句重写超限 | 补齐精确子串与 >=8 字符理由，收缩改动幅度至最小必要编辑 |
| `TERMINOLOGY_INCONSISTENCY` / `ABBR_USED_BEFORE_DEFINITION` | 正文残留禁用术语变体，或缩写先裸用后展开 | 全篇统一 `preferred` 写法，并在首次出现句规范为 `Full Name (ABBR)` |

## 6. 特殊输入与异常处理速查

| 异常/边界场景 | 识别机制 | 规范处置方式 |
|---|---|---|
| 超长稿件 / 分章节输入 | `prep` 输出总句数与 `source_id` | 用 `read --start --limit --only-risks` 分批审校，逐段写入 `draft.json` 并尽早 `build --mode draft` |
| LaTeX / 公式 / 引用混杂 | `prep` 自动掩码公式、代码块与 `\cite/\ref` | `is_verbatim: true` 块逐字节保留；自然语言句内仅改非公式叙述文本 |
| 中英日混排或双语对照 | `language: bilingual` 检测 | 保留非目标语言专名、引文与双语结构，仅润色目标语段并保持双语术语对齐 |
| 术语表内部冲突 | `prep` 生成 `glossary_conflicts` | 选定一版在全篇保持一致，同时必须在 `manual_review_items` 标注 `terminology_conflict` 供作者确认 |
| 目标文体不明 | `genre_specified: false` | 默认按保守学术期刊语域最小编辑，并在 `manual_review_items` 标注 `genre_unspecified` |
| 空稿 / 严重乱码 / 纯问答 | `anomalies` 或 `refusal_reason` | 诚实输出 `status: "refused"`（动态映射契约枚举），绝不编造润色正文 |

## 7. 交付产物与最终自查清单

运行 `build --mode final` 后，确认 `/app/output/` 包含以下原子写入文件：
1. `result.json`：包含 `case_id`、全部动态映射的 `output_contract` 字段、逐句记录、`change_log`、术语与缩写表、`audit_summary`、`manual_review_items`、`uncertainties` 与 `sources`。
2. `polished_manuscript.md`：干净可直接使用的润色全文（无 diff 标记，保留原章节、LaTeX 与引用）。
3. `change_log.md`：逐句原文—改文对照、Inline Diff、受控修改类型、修改理由与人工确认清单。
4. `terminology_table.md`：术语全篇一致性审计表与缩写首次出现登记表。

**参考资源**：
- Draft JSON 规范与状态降级矩阵：[references/schema.md](references/schema.md)
- 五大文体语域与中英文润色规则：[references/style_rules.md](references/style_rules.md)
- 最小可运行调用示例：[examples/minimal_example/README.md](examples/minimal_example/README.md)
