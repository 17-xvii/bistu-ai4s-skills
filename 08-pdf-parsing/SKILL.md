---
name: research-pdf-parsing
description: "Structured parsing of academic and scientific PDFs into reading-order text, section hierarchy, merged multi-page tables, formula/symbol preservation, and page+bbox provenance anchors. Use when: extracting structured content from real single/multi-column research PDFs, stripping repeated headers/footers, reconstructing cross-page tables, auditing formulas/Greek symbols/subscripts, or diagnosing encrypted/scanned/garbled PDF pages under /input -> /app/work -> /app/output. NOT for: summarizing/interpreting scientific conclusions without parsing, generating new papers, or fabricating text for unreadable scanned pages."
---

# 科研 PDF 文档解析（Research PDF Parsing）

将真实科研 PDF 解析为可复核、可继续计算的结构化结果，围绕「提得全、排得对、拆得清、核得回」执行确定性解析与语义校对闭环。

## 硬红线（严禁违反）

1. **只读真实输入，绝不靠猜补齐**：必须解析 `/input` 下的真实 PDF 及 `case.json`/`task.md`；遇到加密 PDF、无文字层扫描页、图片型表格/公式或乱码字体时，如实记录页码、`bbox` 与原因并降级状态，绝不依据标题或领域标签编造内容。
2. **定位锚点强制回链**：所有输出的段落、章节、表格、公式、图表题注与参考文献，必须绑定合法的 1-indexed `page` 与 `bbox`（`[x0, y0, x1, y1]`）；文本回退模式无坐标时须显式写明 `bbox_unavailable_reason`，严禁伪造坐标。
3. **页眉页脚与正文严格隔离**：跨页重复页眉、页脚与页码须剥离到 `headers_footers` 独立存档，绝不混入正文阅读流；页底脚注分离至 `footnotes`。
4. **阅读顺序与跨页表完整还原**：双栏/多栏文档必须先按通栏带分割，再按从左到右分栏、栏内自上而下重建阅读顺序；跨页续表必须合并行列、去除重复表头并保留各页 `bboxes`。
5. **公式与特殊字符保真**：校对过程中严禁删失原文希腊字母、数学算符、公式编号或上下标数值；公式与图表按版面结构元素输出，不臆造未出现的科学推导。
6. **诚实状态与原子交付**：动态满足 `case.json` 中 `output_contract` 全部必填字段与 `case_id`；存在未解决异常页或局部缺失时，状态必须诚实降级为 `partial`/`refused`（依契约枚举）并在 `uncertainty` 写明可人工接管位置。

## 定位脚本目录

执行前先探测 `$SKILL_DIR`（适配 Harbor `/skills/weekly-skill` 与本地测试）：

```bash
SKILL_DIR="$(dirname "$(readlink -f "${BASH_SOURCE[0]:-/skills/weekly-skill/SKILL.md}" 2>/dev/null || echo /skills/weekly-skill/SKILL.md)")"
[ -f "$SKILL_DIR/scripts/studio.py" ] || SKILL_DIR="/skills/weekly-skill"
```

## 900s 四阶段执行节奏（64 requests 预算）

| 阶段 | 时间预算 | 核心动作 | 产出/检查点 |
|---|---|---|---|
| Stage 1：确定性解析 | 0–180s | 运行 `prep` 完成多后端提取、XY-Cut 排栏、页眉页脚剥离、表格与章节识别及异常扫描 | `/app/work/ingest_brief.md`、`work_index.json`、`draft.template.json` |
| Stage 2：定向核查 | 180–420s | 阅读 `ingest_brief.md`，仅用 `read` 分页抽查目录中标注的高风险区（表格、公式、跨栏边界、乱码/扫描页） | 确认需校对项与任务特定问题清单 |
| Stage 3：早出 Draft | 420–600s | 将校对补丁写入 `/app/work/draft.json` 并执行 `build --mode draft`，提前落盘可用产物并获取 `actionable_fixes` | `/app/output/result.json`（保底交付）及全部衍生文件 |
| Stage 4：增量精修与 Final | 600–860s | 按 `actionable_fixes` 修复阻断项（锚点、符号漂移、页眉泄露、状态降级），执行 `build --mode final` 直至 `passed=true` | 最终原子交付 `/app/output/result.json`、`parsed_document.md`、`structure.json`、`tables.json` |

## 两条主命令

### 1. 解析与建索引（`prep`）

```bash
python3 "$SKILL_DIR/scripts/studio.py" prep \
  --input-dir /input \
  --work-dir /app/work
```

- 自动读取 `/input/case.json`、`task.md` 与真实 PDF 文件，动态解析 `case_id` 与 `output_contract`。
- 自动按优先级调用预装工具（`fitz` -> `pdfplumber` -> `pdftotext` -> `pypdf` -> 原生诊断器；无文字层扫描页自动探测 `tesseract` OCR），无工具时诚实降级。
- 输出 `ingest_brief.md`（优先阅读）、`case_brief.json`、`work_index.json` 与 `draft.template.json`。

（长文档按需使用分页检索，避免整篇塞入上下文：）

```bash
python3 "$SKILL_DIR/scripts/studio.py" read \
  --work-dir /app/work --page 1 --type paragraph --start 0 --limit 25
```

支持按 `--page`、`--section`、`--type`、`--search` 或 `--anomalies` 过滤。

### 2. 校验与原子构建（`build`）

```bash
python3 "$SKILL_DIR/scripts/studio.py" build \
  --work-dir /app/work \
  --out-dir /app/output \
  --draft /app/work/draft.json \
  --mode draft
```

校对完成后切换 `--mode final` 执行全量硬门禁校验（`MISSING_OR_INVALID_BBOX`、`UNGROUNDED_CONTENT`、`HEADER_FOOTER_LEAK`、`FORMULA_SYMBOL_DRIFT`、`TABLE_INTEGRITY`、`HONEST_STATUS_GATE`）。若 `final` 返回非零退出码，严格依据输出的 `actionable_fixes` 修正 `/app/work/draft.json` 后重跑。

## 校对补丁与降级约定

- 完整 `draft.json` 字段格式、区块类型枚举、异常代码与状态降级矩阵见 `references/schema.md`。
- 若任务无须人工改写（确定性解析已无高风险项），可直接复制 `draft.template.json` 为 `draft.json` 并补充任务定向字段（若有）后运行 `build --mode final`。
- 若输入为空、PDF 损坏、加密无法打开或全扫描且无 OCR 能力，不要编造正文，直接运行 `build --mode final` 诚实输出 `refused`/`partial` 及人工接管建议。
- 最小可运行示意输入与补丁格式见 `examples/minimal_example/`（仅作接口示意，不代表正式评测案例）。

## 交付产物（原子写入 `/app/output/`）

| 文件 | 用途 | 关键保证 |
|---|---|---|
| `result.json` | 机器评测主结果，动态包含 `case_id` 及 `output_contract` 全部必填字段 | 含合法 `status`、`sources`、`uncertainty`、`change_records`、`validation_report` |
| `parsed_document.md` | 人类可读结构化全文（按正确阅读顺序与章节树编排） | 每段/图表/公式均带 `[p.X \| bbox:...]` 锚点，绝无重复页眉页脚污染 |
| `structure.json` | 完整结构树（标题/作者/摘要/章节/段落/图表/公式/脚注/参考文献/页眉页脚/异常） | 逐区块保留 `block_id`、`page`、`bbox`、`reading_order` 与置信度 |
| `tables.json` | 全部结构化表格（含合并后的跨页续表、多层表头、合并单元格与 Markdown 视图） | 跨页表完整保留各页 `pages` 与 `bboxes`，列数与行列归属自洽 |

## 常见异常处置速查

- **双栏串行风险**：`prep` 自动运行通栏带分割 + 垂直留白槽 XY-Cut 排栏；如遇极不规则三栏或图文混排，用 `read --page N` 核验后在 `draft.json` 的 `block_edits` 调整 `reading_order` 或 `section_id`。
- **公式符号失真**：检查 `ingest_brief.md` 标出的公式块；在 `equation_edits` 补充 `latex` 对照时保持原文 `raw_text` 与希腊字母/上下标一致，切勿擅自删改数字与公式编号。
- **扫描件/乱码页**：优先依赖 `prep` 自动探测 `tesseract` OCR；若环境无 OCR 或置信度过低，保留 `unreadable` 标记并诚实说明人工复核页码与区域坐标。
