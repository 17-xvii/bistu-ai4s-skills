---
name: paper-translation
description: >-
  Evidence-anchored scientific paper translation with locked terminology, paragraph-level
  bilingual alignment, conservation checks (numbers, units, formulas, figure/table/citation IDs),
  and negation/hedging auditing.
  Use when: translating research papers, abstracts, multi-section manuscripts, figure/table
  captions, or scientific paragraphs requiring strict term consistency, verbatim source
  traceability, bilingual alignment, and deterministic QA verification.
  NOT for: casual chat translation, creative literary rewriting, summarization-only tasks
  without faithful translation, or OCR-only digitization of unreadable scans without text recovery.
---

# Paper Translation Skill（科研文献翻译与确定性核验）

围绕科研文献翻译四大核心要求——**术语稳、段落全、关系准、可核验**——提供「结构化预处理 → 术语锁定与上下文分段翻译 → 确定性核验精修 → 原子化双语与结构化交付」闭环，确保译文与术语表可复核、可回链、可复用。

## 六条硬红线

1. **实材优先，严禁编造**：必须读取 `/input/case.json`、`task.md` 及实际原文件；不得依据领域标签补造内容、数据或文献。
2. **术语全篇锁定**：标题、摘要、正文、图注/表头、结论中的同一核心术语必须严格执行已锁定术语表，严禁译名漂移。
3. **段落 100% 对齐**：所有原文段落必须一一对应保留 `paragraph_id` 与顺序，严禁漏段、重段、错位或用大意概括替代逐段翻译。
4. **数值公式引用守恒**：每段数字、物理单位、LaTeX 公式、图表编号（`Fig./Table/Eq.`）及文献引用标记（`[12]` / `(Author, 2024)`）必须与原文严格一致。
5. **关系准确且不确定性显式**：否定词、限定条件、因果与让步关系不可反转或丢失；译不准、原文残缺或歧义处必须写入 `uncertainties` 清单，不得含混带过或留 `TODO/[?]`。
6. **诚实降级与早落盘**：先跑 `build --mode draft` 尽早保存诚实可复核产物，再依 `actionable_fixes` 精修收口；遇到无文字层扫描件、空输入或损坏文件，诚实降级为 `partial` / `refused` 并标明人工接管位。

## 900s 四阶段执行节奏（64 requests / 16384 tokens）

| 阶段 | 时间窗 | 核心动作 | 产出/验收信号 |
|---|---|---|---|
| 1. 探测与术语锁定 | 0–180s | 定位 `$SKILL_DIR`，执行 `prep`，读 `ingest_brief.md` 与候选术语表，锁定全篇核心术语译名 | `/app/work/ingest_brief.md`、`draft.template.json` 就绪；术语表无冲突 |
| 2. 分段翻译与早落盘 | 180–540s | 逐段（长文结合 `read` 分页携带前段上下文）完成忠实翻译、译法依据与不确定项，执行 `build --mode draft` | `/app/output/result.json`、`bilingual_translation.md` 早期诚实落盘 |
| 3. 确定性核验精修 | 540–780s | 逐条清理 `qa_report.json` 中的 `actionable_fixes`（漏段、术语漂移、数字/公式/引用、否定线索） | 所有 `blocking` 项归零，`warning` 项人工核对说明 |
| 4. 终态收口复核 | 780–900s | 执行 `build --mode final`，确认退出码 `0`、`result.json` 覆盖全部 `output_contract` 字段 | 最终原子产物完整、可逐段回链原文 |

## 自动探测与两条主命令

先探测 Skill 目录（兼容 Harbor `/skills/weekly-skill` 与本地路径）：

```bash
SKILL_DIR="${SKILL_DIR:-$(dirname "$(find /skills . -maxdepth 4 -name studio.py -path '*/scripts/studio.py' 2>/dev/null | head -n 1)")/..}"
```

### 命令 1：结构化预处理与保护清单抽取（`prep`）

```bash
python3 "$SKILL_DIR/scripts/studio.py" prep --input-dir /input --work-dir /app/work
```

- 自动解析 `/input/case.json`、`task.md` 及实际文献（JSON/MD/TXT/XML/TEX/HTML/可选 PDF 双栏与无文字层优雅降级）。
- 生成 `ingest_brief.md`、`case_brief.json`、`work_index.json`（含精确 `paragraph_id`、章节、页码、句界、保护清单、关系线索、候选术语表）及可编辑骨架 `draft.template.json`。
- 长文跨页翻译时可用 `read` 辅助分页检索（自动携带上段末句上下文与本段保护清单）：
  `python3 "$SKILL_DIR/scripts/studio.py" read --work-dir /app/work --start 0 --limit 15 [--section Abstract] [--search "term"]`

### 命令 2：确定性核验与产物构建（`build`）

将 `/app/work/draft.template.json` 补全译文、锁定术语、译法依据与不确定项后保存为 `/app/work/draft.json`（格式见 `references/schema.md`），执行：

```bash
# 阶段 2 尽早落盘（始终返回 0 并输出 actionable_fixes）
python3 "$SKILL_DIR/scripts/studio.py" build --work-dir /app/work --out-dir /app/output --draft /app/work/draft.json --mode draft

# 阶段 4 终态门禁（存在 blocking 问题时返回 2 且仍原子写出降级 partial 产物）
python3 "$SKILL_DIR/scripts/studio.py" build --work-dir /app/work --out-dir /app/output --draft /app/work/draft.json --mode final
```

可选参数：`--extra-fields /app/work/extra.json`（或 JSON 字符串）用于补充题面自定义合约字段。

## 确定性核验门禁与修复速查

`build` 自动执行五类确定性检查并输出紧凑 `actionable_fixes`：

| 核验项 | 级别 | 触发条件与修复方式 |
|---|---|---|
| `paragraph_alignment` | `blocking` | 漏段、重段、错位、越界段号或空白译文 → 按 `work_index.json` 升序补齐全部 `paragraph_id` |
| `glossary_consistency` | `blocking` | 锁定术语在标题/摘要/正文/图注/结论漂移或术语表冲突 → 统一替换为锁定 `target_term` |
| `formula/ref/citation/number_unit_conservation` | `blocking` | LaTeX 公式、图表/式编号、`[1]`/`(Author, 2024)` 引用或数值/单位缺失篡改 → 逐项回填原文精确值 |
| `negation_audit` & `hedging_relation_audit` | `blocking` / `warning` | 原文强否定在译文丢失则阻断；限定词/缓和语气/转折线索缺失则提醒人工复核 |
| `verifiability` | `blocking` / `warning` | 译文残留 `TODO`/`[?]` 等含混标记，或不可译段未登记理由 → 清除占位符并在 `uncertainties` 显式登记 |

## 交付产物与异常降级

- `/app/output/result.json`：原子写入，包含 `case_id`、动态对齐的全部 `output_contract` 字段与 `status` 枚举、`sources`、`uncertainties`、`qa_summary` 与 `change_log`。
- `/app/output/bilingual_translation.md`：双语对照全文、锁定术语表、段号/章节/页码锚点、保护要素、译法依据与人工复核清单。
- `/app/output/glossary.json` & `/app/output/qa_report.json`：可复用术语资产与逐项核验明细。
- 详细字段格式、受控状态标签及空输入/扫描件/图片公式降级规则，见 `references/schema.md`。
