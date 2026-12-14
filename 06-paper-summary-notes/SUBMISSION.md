# 赛题作品说明：阅读10｜文献总结与结构化笔记（`paper-summary-notes`）

> **作品仓库目录**：`https://github.com/17-xvii/bistu-ai4s-skills/tree/main/06-paper-summary-notes`  
> **Skill 入口文件**：`SKILL.md`  
> **运行环境依赖**：Python 3.9+ 标准库（零强外部依赖；对 PDF 输入优雅探测预装 `PyMuPDF`/`pypdf`/`pdftotext`，缺失或加密/扫描件时诚实降级）。

---

## 一、好任务：直击基础 Agent 科研笔记的四大真实失效模式

科研阅读不是压缩一段“通读摘要”，而是产出**可复核、可并排比较、可检索复用**的证据化知识资产。基础 Agent 直接读论文做笔记时，高频出现四类结构性失真：

1. **对不上（结构脱节）**：套用固定四段式摘要模板，丢弃论文原有章节骨架与递进论证承接，甚至把致谢、基金资助、利益冲突等行政尾注混入正文总结。
2. **留得住失效（前提条件缺失）**：记录了漂亮的结果数字，却漏记让结论成立的边界与前提条件（如温度/应变区间、样本筛选、稳定性假设），导致后续写作或跨篇比较时误用结论。
3. **找不回（锚点漂移与假页码）**：给出笼统的“见方法部分”，或者在纯 JSON/XML/Markdown 论文上凭空编造“第 3 页 / p. 5”，或摘录改写句并写错段落编号。
4. **用不上（重复碎片与责任不清）**：同一概念以缩写和全称重复建条目、缺少术语规范表；把可直接核对的原文数值与需要专家复核的外推结论、缺失图表数值混为一谈。

本 Skill 聚焦「**原生章节对齐 + 含前提条件的六字段卡片 + 术语规范化去重知识点 + 100% 逐字锚点硬核验**」这一闭环问题，使单篇与多篇真实论文笔记可重复运行、可机器核验、可人工精准接管。

---

## 二、好作品：精炼两阶段确定性流水线架构

本提交包采用低 token 消耗、高确定性的轻量工程结构，严格适配 Harbor / DeepSeek Harness（64 requests / 900s / 16384 tokens）：

- **`SKILL.md`**：定义 6 条硬红线、四阶段 900s 执行节奏与仅 2 条主命令（`prep` 与 `build --mode draft|final`，配长文分页检索 `read` 辅助），通过早落盘草稿（`--mode draft`）防止长文耗尽预算后无产出。
- **`scripts/studio.py`**（纯 Python 3.9+ 标准库确定性引擎）：
  1. **多格式解析与骨架索引（`prep`）**：统一支持 JSON、JATS XML/NXML、Markdown、TXT、LaTeX 及优雅降级 PDF；保留原生章节树与顺序，自动过滤 `back_matter`（致谢/基金/伦理/利益冲突/参考文献）；显式检测 `has_pdf_page_numbers`、`missing_modalities`（正文引用图表或补充材料但无对应图像素/表格附件）与异常文件（空文件、损坏/加密/扫描件/双栏风险 PDF），输出紧凑 `ingest_brief.md`、`case_brief.json`、`work_index.json` 与可编辑骨架 `draft.template.json`。
  2. **五重确定性核验与修复（`build`）**：
     - **章节对齐核验**：强制覆盖全部原生核心章节、严格单调递增顺序与非首章 `transition_from_prev` 论证承接。
     - **六字段卡片与前提条件核验**：强制齐备研究问题、数据/样本、方法与前提条件（独立校验 `preconditions` 列表）、主要发现、结论、局限与未报告，多篇论文自动生成 `cross_paper_comparison` 对比矩阵。
     - **术语规范化、去重与双层复核分流**：基于 `terminology_glossary` 自动将缩写/别名归并为规范全称（记录于 `change_log`），检测术语冲突与精确/近重复条目（词袋+中文二元组 Jaccard 与序列相似度），强制区分 `machine_verifiable` 与 `human_review_required`（含 `review_reason`）并生成 `human_review_queue`。
     - **100% 原文逐字锚点核验**：内置保留字符索引映射的科学 Unicode 规范化器（兼容 `−`/`–`/`≤`/`×`/希腊字母/智能引号/空白差异），自动回填原文精确 `char_span`；当模型错写 `paragraph_id` 时在同源全篇自动反查唯一匹配并修正记入 `change_log`；对无 PDF 文本硬阻断任何假页码（`FABRICATED_PAGE_NUMBER`），对杜撰引用硬阻断（`UNVERIFIED_QUOTE`）。
     - **动态 `output_contract` 对齐与原子落盘**：自动解析 `case.json` 中的 `required_fields`、JSON Schema `properties`/`required` 与 `status` 枚举映射，并支持 `--extra-fields` 透传；所有文件（`result.json`、`structured_notes.md`、`paper_card.json`、`knowledge_items.json`）通过临时文件 `os.replace` 原子写入。
- **`references/schema.md` & `examples/minimal_example/`**：提供受控词表、异常降级对照表与明确标注 `[ILLUSTRATIVE EXAMPLE ONLY]` 的可运行最小示例（不冒充正式案例）。

---

## 三、好效果：机制对照与本地实测验证

> **说明**：正式 3 案例的基础 Agent / Skill Agent 平台基准分数与原生 trace 均由 Harbor 评测平台统一运行生成，本说明不编造任何平台分数；下表仅呈现机制级差异及本仓库 `scripts/self_test.py` 的本地可复现自动化实测结果。

### 1. 基础 Agent 常见失效 vs. 本 Skill 确定性护栏对照

| 考察维度 | 基础 Agent 常见失真 | 本 Skill 确定性机制 |
|---|---|---|
| 对得上（章节结构） | 套用通用模板、遗漏或打乱原生章节、混入致谢/基金 | `prep` 提取原生章节树并分离 `back_matter`；`build` 强制校验顺序与 `transition_from_prev` |
| 留得住（要素与前提） | 忽略方法适用前提与未报告项，难以跨篇比较 | 强制 6 字段卡片 + 独立 `preconditions` 校验 + 多篇 `cross_paper_comparison` |
| 找得回（逐字溯源） | 改写式伪引用、错写段号、纯文本编造 PDF 页码 | 科学 Unicode 逐字匹配回填 `char_span` + 错段号自动反查修正 + 无 PDF 假页码硬拦截 |
| 用得上（检索与复核） | 缩写与全称重复建条目、机器/人工复核边界模糊 | 术语表自动归并 + 重复项阻断 + `machine_verifiable` / `human_review_required` 分流队列 |
| 异常与契约稳定 | 空/加密 PDF 强行编造或输出缺失 `output_contract` 字段 | 诚实降级映射至契约允许的 `refused`/`partial` 枚举 + 明确 `manual_takeover_points` |

### 2. 本地自动化测试实测结果（`scripts/self_test.py`）

执行命令：`py "scripts/self_test.py"`（使用 `tempfile.TemporaryDirectory` 隔离实测）：

1. **Test 1 · 正向全链路（`prep -> read -> build draft -> build final`）**：通过。准确识别 5 个核心章节、过滤 1 个行政尾注、检出 2 类缺失模态；`draft` 诚实落盘 `partial`，`final` 达成 `status="success"`、100% 逐字锚点与 `char_span` 切片一致、2 条缩写术语自动规范化并写入 `change_log`，完整原子输出 4 类交付物。
2. **Test 2 · 科学 Unicode 规范化与错写段号自动反查**：通过。将 `−`/`≤`/`ε` 替换为 ASCII 与多余空格并故意错写 2 个 `paragraph_id` 后，`build` 自动精准反查至真实段落与原始 Unicode 子串并记录 2 条 `reanchored_paragraph_id` 变更日志。
3. **Test 3 · 多源 JATS XML + JSON 与动态契约映射**：通过。同时解析 JATS XML 与 JSON 论文，构建双篇对比矩阵，并自动将内部 `success` 状态映射到自定义 JSON Schema 枚举 `"completed"` 且完整透传 `--extra-fields`。
4. **Test 4 · 5 项对抗性负例硬护栏阻断**：5/5 全部命中阻断（返回退出码 `2` 并强制降级 `partial`，附精准 `actionable_fixes`）：
   - 非 PDF 假页码 -> 阻断 `FABRICATED_PAGE_NUMBER`
   - 杜撰/幻觉引用 -> 阻断 `UNVERIFIED_QUOTE`
   - 章节乱序与缺少论证承接 -> 阻断 `SECTION_ORDER_MISMATCH` + `MISSING_SECTION_TRANSITION`
   - 论文卡片缺失方法前提条件 -> 阻断 `MISSING_METHOD_PRECONDITIONS`
   - 缩写伪装的重复知识点 -> 归并后阻断 `DUPLICATE_KNOWLEDGE_ITEM`
5. **Test 5 · 加密 PDF + 空文件异常降级**：通过。准确检出 `encrypted_pdf` 与 `empty_file`，直接运行 `build --mode final` 诚实输出映射到契约枚举的 `rejected` 状态及人工接管说明。
6. **Test 6 · 提交包合规与体量检查**：通过。全部纯 UTF-8 文本、无二进制文件、无符号链接、无缓存垃圾、文件数与体积及 `SKILL.md`/`schema.md` 行数均在预算内。
