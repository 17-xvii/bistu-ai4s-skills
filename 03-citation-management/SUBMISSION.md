# 赛题提交说明：写作04｜参考文献与引用管理 (`citation-management`)

## 一、好任务：直击学术写作引用管理的四类高频失误

在科研稿件修改、跨期刊投稿与多数据库文献整合中，基础 Agent 或通用文本改写流程极易在四个环节翻车：

1. **挂得对**：习惯把引用一股脑堆在整段末尾，或漏掉含具体量化结论的论断句，缺少“论断—位置—文献依据”的逐句对应。
2. **编得顺**：增删、调序段落或合并章节后，正文顺序编码、图表注/附录交叉引用与文末参考文献表容易脱节，出现跳号、孤立引用或未引文献混入编号表。
3. **收得净**：同一篇论文同时以 BibTeX 预印本、RIS 正式期刊版、CNKI 导出或纯文本参考文献形式出现时，要么去重遗漏，要么把同名作者不同年份/不同题名的论文误合并。
4. **对得上**：面对缺失 DOI/卷期页的文献库条目时，基础模型可能脑补假 DOI、编造不存在的引用 key，或未核查论断与所引文献内容是否匹配。

本 Skill 聚焦上述真实痛点，构建“LLM 语义判断 + Python 确定性引擎 + 硬门禁核验”的闭环工作流，面向 Bohrium Harbor 运行约束（64 requests / 900s / 16384 tokens）稳定产出可继续编辑、可逐条回溯的交付件。

---

## 二、好作品：双命令架构与核心确定性能力

整包仅含纯 Python 3.9+ 标准库脚本与轻量 UTF-8 文本规范（零第三方强依赖、无二进制文件），核心架构由 `SKILL.md` + `scripts/studio.py` + `references/schema.md` 组成：

1. **两步主流程 + 分页辅助阅读**：
   - `prep`：自动扫描 `/input` 中的 `case.json`、`task.md`、稿件（`.md`/`.txt`/`.tex`/`.docx`/`.pdf` 优雅降级）及多格式文献库（BibTeX `.bib`、RIS `.ris`、EndNote `.enw`、CNKI 导出、JSON、纯文本编号列表），动态解析 `case_id` 与 `output_contract`（兼容 `required_fields`、JSON Schema `properties`/`required` 及自定义 `status` 枚举），自动生成 `ingest_brief.md`、`case_brief.json`、`work_index.json` 与可编辑骨架 `draft.template.json`。
   - `read`：面向长稿件与大文献库的行号分页与正则检索工具，避免撑爆上下文窗口。
   - `build --mode draft|final`：先用 `draft` 早落盘阶段产物并暴露紧凑 `actionable_fixes`，收敛后再通过 `final` 严格门禁原子落盘 `/app/output/result.json` 与 5 份可继续编辑/审计文件。
2. **可解释多维去重与 `do_not_merge` 防误合并护栏**：
   - 规则分层：规范化 DOI 精确匹配 → 预印本与正式出版版匹配（自动保留正式版元数据、安全回填非主条目的缺失字段并保留 `preprint_ids` 溯源）→ 规范化题名相似度 + 作者/年份匹配。
   - 反误合并保护：对共享第一作者或高作者重合但题名差异明显或 DOI 互异的条目对，显式写入 `do_not_merge` 清单；若编辑草稿在 `manual_merges` 中误将受保护条目合并，确定性门禁直接阻断（`erroneous_merge_detected`）。
3. **正文—图表注—附录—文末列表双向同步与多规范格式化**：
   - 支持 `insert_citation` / `move_citation` / `replace_citation` / `remove_citation` 精准挂靠修改；
   - 按修订后正文首次出现顺序确定性重排 `1..N`，同步更新正文、图表注与附录标记，支持方括号 `[1-3]`、上标 `^[1-3]^`、脚注 `[^1]` 与 APA 著者—出版年制 `(Smith, 2024a; Smith, 2024b)`；未引用条目独立归入 `uncited_entries` 不混入编号表；
   - 内置确定性 **GB/T 7714—2015**（自动区分中英文 `等` / `et al`、文献类型标识 `[J]/[C]/[M]/[D]/[EB/OL]`、规范半角标点）与 **APA 7th**（自动 `a/b` 同作者同年消歧、字母排序、规范 DOI URL）格式化器及清洗版 `references_clean.bib` 导出。
4. **零编造与论断核验硬门禁**：
   - 严禁引用文献库外 `canonical_id`、严禁通过 `metadata_overrides` 编造缺失 DOI 或篡改年份；
   - 缺失关键字段（DOI/年份/卷期页）统一输出到 `missing_fields_audit` 与 `manual_review_items`；
   - 每条论断-引用核查须给出受控 `alignment_status` 与真实 `evidence_basis`；异常/空/损坏输入诚实降级为 `refused` 或 `partial`。

---

## 三、好效果：机制对照与本地自测实证

*(说明：本节仅报告机制对照与本地 `scripts/self_test.py` 实测结果，不编造任何平台评测基准分；正式三案例对照与评分由平台统一执行。)*

### 与无 Skill 基础 Agent 的机制对照

| 风险维度 | 无 Skill 基础 Agent 常见失败模式 | 加载本 Skill 后的确定性保障 |
|---|---|---|
| **挂得对** | 引用笼统附于段尾，漏标定量论断 | `prep` 自动检出未引论断候选句；`edit_operations` 锚点级精准插/移并保留 Unified Diff |
| **编得顺** | 改稿后正文与文末序号错位、图表注漏改、未引条目残留编号 | 首次出现序确定性重排 `1..N` + 范围压缩 + 图表注/附录全同步 + 孤立引用阻断 |
| **收得净** | 预印本与正式版重复计数，或误合同名作者不同论文 | 多源统一解析 + 可解释合并依据 + `do_not_merge` 硬护栏阻断误合并 |
| **对得上** | 编造缺失 DOI/虚假引用 key、输出字段漏项 | 零编造/防篡改门禁 + 缺失字段待核查清单 + 动态 `output_contract` 原子落盘 |

### 本地自动化自测验证 (`scripts/self_test.py`)

执行 `py "scripts/self_test.py"`（全部基于 `tempfile.TemporaryDirectory` 隔离运行），7 项测试覆盖正向全链路、3 类对抗负例、异常降级与合规审计：

1. `test_1_positive_minimal_example`：验证 BibTeX + RIS + 稿件文末多源解析（7 条原始记录 → 5 条规范条目，自动合并预印本与正式版 + 生成 `do_not_merge`）、`read` 分页与搜索、`draft -> final` 流程、GB/T 7714—2015 输出、图 1 引用 `[1] -> [4]` 同步更新及未引用条目隔离。
2. `test_2_apa7_disambiguation_and_range_compression`：验证 JSON + CNKI 文献库解析、上标范围压缩 `^[1-3]^`、中文 4 作者 `等` 规范，以及 APA 7th 同作者同年 `2024a`/`2024b` 消歧与排序。
3. `test_3_adversarial_fabrication_blocked`：对抗负例 —— 注入不存在的引用 key 与编造的缺失 DOI，验证 `build --mode final` 以 exit code `2` 阻断并降级为 `partial`。
4. `test_4_adversarial_false_merge_blocked`：对抗负例 —— 强行合并受 `do_not_merge` 保护的同名作者不同论文，验证触发 `erroneous_merge_detected` 阻断且保持两条独立条目。
5. `test_5_adversarial_dangling_and_todo_blocked`：对抗负例 —— 注入孤立引用 `\cite{ghost_key_404}` 与未核验 `TODO` 论断记录，验证准确阻断并生成紧凑 `actionable_fixes`。
6. `test_6_exception_degradation_and_dynamic_contract`：验证空输入自动映射自定义 JSON Schema 状态枚举（`REJECTED`）、`--extra-fields` 注入及损坏截断 BibTeX 优雅降级为 `partial`。
7. `test_7_package_compliance`：验证提交包纯 UTF-8 文本、无二进制/软链接、文件数 ≤ 50、体积 ≤ 2MB、`SKILL.md`/`schema.md` 行数与 frontmatter 合规、无凭据泄露。
