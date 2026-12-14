---
name: nanopublication-studio
description: "Decompose scientific paper findings into atomic, falsifiable Nanopublications with verbatim minimal evidence spans, full provenance metadata, controlled predicates, and validated 4-graph JSON-LD + RDF TriG exports. Use when: extracting structured scientific assertions from papers, binding verbatim quotes and paragraph/character anchors, distinguishing direct evidence from indirect inference, auditing claim granularity/conflicts, or exporting machine-readable Nanopublications (result.json, nanopubs.jsonld, nanopubs.trig). NOT for: free-form essay summarization, general paper translation, manuscript polishing, bibliographic citation formatting, or fabricating claims without source text."
---

# Nanopublication Studio (`reading-14`)

将科研论文中的关键结论拆解为**拆得细、对得上、追得回、读得懂**的原子级微型出版物（Nanopublication），输出严格对齐 `output_contract` 的 `/app/output/result.json` 与四图语义网产物（`nanopubs.jsonld`、`nanopubs.trig`、`nanopubs_report.md`）。

## 6 Hard Red Lines (六条硬红线)

1. **原子断言粒度（禁止整段塞入）**：每条断言只表达一个可独立判真假的科学结论，保留成立条件（`conditions`），使用受控谓词（`references/predicate_vocab.json`）；多结论复合句必须拆分，绝不把整段摘要塞进单条 `statement`。
2. **逐字最小充分证据（禁止改写与错段）**：每条非 `unsupported` 断言必须绑定原文逐字最小充分子串（`source_id` + `paragraph_id` + `quote`），由脚本自动校验并回填精确 `char_span`；禁止把 LLM 改写句充当原文引文。
3. **证据分级诚实（直接证据 vs 间接推论）**：严格区分 `direct_evidence`、`indirect_inference`、`conflicting_evidence`、`unsupported`；推测性语句（`speculate` / `may suggest` / `可能暗示`）禁止冒充 `direct_evidence`，间接推论必须提供 `inference_rationale` 且置信度上限为 `medium`。
4. **禁止捏造页码与元数据**：仅当 `ingest_brief.md` 标明 `has_pdf_page_numbers: true` 或段落存在真实页码时填 `page`，否则必须为 `null`；绝不凭记忆补造原文未出现的 DOI、年份、作者或图表数值，缺失项诚实记入 `uncertainties`。
5. **去重与冲突透明**：相同 `(subject, predicate, object, conditions)` 必须合并为单条断言并挂接多条证据；同主体/宾语的相反结论必须保留冲突并说明条件差异，绝不私自抹平。
6. **必须通过四图校验与动态合同门禁**：最终交付前必须运行 `build --mode final` 且 `error_count == 0`（确认四图 `Head/Assertion/Provenance/Pubinfo`、TriG 语法平衡与全部 `output_contract` 必填字段齐全）；遇空输入或无文本层扫描 PDF，诚实降级为 `refused` / `partial` 并指明人工接管位置。

## Execution Rhythm (900s / 64-Request Harbor Budget)

| 阶段 | 时间目标 | 请求预算 | 核心动作与产出 |
|---|---:|---:|---|
| 1. 探测与摄入 | 0–120s | 2–5 | 定位 `$SKILL_DIR`，运行 `prep`，阅读 `/app/work/ingest_brief.md` 与 `case_brief.json`，确认 `output_contract`、来源元数据与缺失模态 |
| 2. 拆解与首版落盘 | 120–420s | 6–20 | 按需分页阅读核心段落，拆分原子断言与最小充分证据写入 `/app/work/draft.json`，立即跑 `build --mode draft` 落盘保底结果 |
| 3. 确定性纠错闭环 | 420–750s | 21–48 | 按 `actionable_fixes` 逐项修复超宽断言、错段/改写引文、受控谓词、页码越界、重复断言或缺失合同字段，重跑 `build --mode draft` 验证 |
| 4. 终检与原子交付 | 750–900s | 49–64 | 运行 `build --mode final` 验证 exit code 0，确认 `/app/output/result.json`、`nanopubs.jsonld`、`nanopubs.trig`、`nanopubs_report.md` 齐全且一致 |

## Locate `$SKILL_DIR`

```bash
SKILL_DIR=""
for cand in "/skills/weekly-skill" "/app/submission" "$(pwd)" "$(dirname "$0")"; do
  if [ -f "$cand/scripts/studio.py" ]; then SKILL_DIR="$cand"; break; fi
done
test -n "$SKILL_DIR" || { echo "ERROR: studio.py not found" >&2; exit 1; }
```

## Two Primary Commands

### Command 1: `prep` — 解析材料、隔离元数据与段落索引

```bash
python3 "$SKILL_DIR/scripts/studio.py" prep \
  --input-dir /input \
  --work-dir /app/work
```

- 自动解析 `/input/case.json`、`task.md` 及论文材料（Markdown / TXT / JATS XML / JSON / TeX / 可选 PDF 优雅降级）。
- 输出 `/app/work/ingest_brief.md`（紧凑元数据、段落索引与合同字段摘要）、`case_brief.json`、`work_index.json`、`draft.template.json`。
- 长文按需分页/检索阅读（不占主流程）：`python3 "$SKILL_DIR/scripts/studio.py" read --work-dir /app/work --source S1 --start 0 --limit 25`（支持 `--paragraph`、`--search`）。

### Command 2: `build` — 确定性核验与四图 Nanopublication 导出

```bash
# 首版草稿（落盘保底产物并输出 actionable_fixes）
python3 "$SKILL_DIR/scripts/studio.py" build \
  --work-dir /app/work \
  --out-dir /app/output \
  --draft /app/work/draft.json \
  --mode draft

# 终版门禁（全校验通过后 exit code 0 原子写出最终产物）
python3 "$SKILL_DIR/scripts/studio.py" build \
  --work-dir /app/work \
  --out-dir /app/output \
  --draft /app/work/draft.json \
  --mode final
```

- **可选参数**：`--extra-fields /app/work/extra.json` 用于补充 `output_contract` 中自定义的非标准顶层字段。
- **确定性核验与四图输出**：
  1. 原子断言粒度守卫 + 受控谓词映射（RO/SIO/IAO URI）；
  2. 逐字最小充分证据校验（科学 Unicode 规范化 + 自动回填 `char_span` + 错段反查 + 防捏造页码）；
  3. 证据分级（直接/间接/冲突/未支持）、元数据防虚构核验与去重/反义冲突检测；
  4. 标准 Nanopublication 四图序列化（`Head` / `Assertion` / `Provenance` / `Pubinfo` + 确定性内容哈希 URI），同时产出 `nanopubs.jsonld`、`nanopubs.trig`（含语法平衡自检）与 `nanopubs_report.md`；
  5. 动态映射 `output_contract` 必填字段与状态枚举，原子写入 `/app/output/result.json`。

## Actionable Fix Codes Quick Guide

| 错误码 | 触发原因 | 修复方式 |
|---|---|---|
| `ASSERTION_TOO_BROAD` / `ASSERTION_PARAGRAPH_DUMP` | 单条断言塞入多句摘要或照抄整段 | 拆分为多条各自可独立判真假的原子断言 |
| `EVIDENCE_PARAGRAPH_MISMATCH` | 引文真实存在但填错 `paragraph_id` | 按 `actionable_fixes` 提示的正确 `paragraph_id` 替换 |
| `EVIDENCE_QUOTE_NOT_FOUND` | 引文经过改写或原文不存在 | 用 `studio.py read` 复制原文逐字最小充分子串 |
| `FABRICATED_PAGE_NUMBER` | 无 PDF 分页时填写了数字页码 | 将 `page` 改为 `null`（不可编造页码） |
| `OVERCONFIDENT_DIRECT_EVIDENCE` | 推测/假设句误标为 `direct_evidence` | 改标 `indirect_inference` 并补 `inference_rationale` |
| `METADATA_UNVERIFIED` | 填入原文与 `case.json` 不存在的 DOI/年份 | 删除虚构元数据并设为 `null`，记入 `uncertainties` |
| `DUPLICATE_ASSERTION` | 多条断言三元组与条件重复 | 合并为单条断言并挂接全部支撑证据 |
| `MISSING_CONTRACT_FIELD` | `output_contract` 含自定义必填字段 | 在 `draft.json["extra_fields"]` 或 `--extra-fields` 补齐 |

## References, Degradation & Scope

- **Draft 结构、枚举与降级规则**：见 `references/schema.md`。
- **22 个受控谓词与 URI 词表**：见 `references/predicate_vocab.json`。
- **最小调用示意（非正式案例）**：见 `examples/minimal_example/`（标注 `[ILLUSTRATIVE EXAMPLE ONLY]`）。
- **异常降级边界**：遇到空目录、损坏文件或全扫描无文本层 PDF 时，直接运行 `build --mode final` 自动诚实输出 `refused` 状态、`limitations` 与 `human_takeover_points`；遇到仅提及图表而无原始表格数据的断言，禁止脑补图中数值，在 `figure_or_table_ref` 标注并记录人工复核点。
