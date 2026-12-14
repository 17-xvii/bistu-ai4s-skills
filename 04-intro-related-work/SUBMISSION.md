# 赛题提交说明：写作08｜引言与相关工作写作（intro-related-work-studio）

- **赛题 ID**：`product-arena-04-4b82ad21`
- **Skill 名称**：`intro-related-work-studio`
- **公开仓库子目录**：`https://github.com/17-xvii/bistu-ai4s-skills/tree/main/04-intro-related-work`
- **运行依赖**：纯 Python 3.9+ 标准库（零第三方必选依赖）；若输入材料包含 `.pdf`，优雅尝试调用预装 `pdftotext` / `pypdf` / `fitz`，缺失时诚实降级记录到 `uncertainty`，绝不伪造文本。

---

## 一、好任务（问题定义与基础 Agent 痛点）

学术论文的「引言与相关工作」决定审稿人对论文定位、创新边界与学术严谨性的第一印象。相比通用对话式写作，固定科研材料下的引言写作存在四个高频失败点（直接对应赛题四大关注点）：

1. **背景立不住**：基础 Agent 习惯以“近年来受到广泛关注”“With the rapid development of...”开篇，缺乏对具体技术约束与研究脉络的切入。
2. **相关工作分不清**：面对多篇外部参考文献，基础 Agent 往往退化为按年份顺序逐篇摘要拼接，缺乏跨文献的技术路线分组、同一维度比较与适用条件剖析。
3. **研究空白说不实**：空白陈述与前文所引文献脱节，既不指明空白由哪些文献的共同局限或冲突推出，也不区分“文献可证缺口”与“作者推论判断”。
4. **贡献与引用对不上**：正文容易混入模型凭记忆编造的引用或错误年份/作者；本文贡献常脱离真实方法与实验数据而夸大适用范围，甚至误将外部文献结论写成本文成果。

---

## 二、好作品（Skill 核心架构与确定性机制）

`intro-related-work-studio` 采用**“写作与核验分离、双层证据隔离、确定性门禁收敛”**的极简两命令工作流（适配 Harbor 64 requests / 900s / 16384 tokens 预算）：

1. **双层证据入库（`scripts/studio.py prep`）**
   - 自动解析 `/input/case.json`、`task.md` 及多格式科研材料（`.md`/`.txt`/`.bib`/`.json`/`.jsonl`/`.csv`/`.tsv`/`.tex`/可选 `.pdf`），严格区分：
     - **本文自身底稿层（`SELF-*`）**：按节与段落切分并索引 `source_id`/`paragraph_id`、定量数值与图表编号（如 `Table 1`/`Figure 2`）；
     - **外部参考文献层（`LIT-*`）**：解析 `citation_key`、作者姓氏、年份、标题、期刊、DOI、结论与局限，构建标准化引用别名表。
   - 动态解析 `case.json` 中的 `output_contract`（兼容 `required_fields`、JSON Schema `required`/`properties` 与自定义 `status` 枚举），生成紧凑的 `ingest_brief.md`、`case_brief.json`、`work_index.json` 与 `draft.template.json`；配合分页只读命令 `read` 解决长材料上下文溢出问题。
2. **五大确定性核验门禁与原子产物构建（`scripts/studio.py build --mode draft|final`）**
   - **四大模块完备性核验**：校验研究背景、相关工作、研究空白、本文贡献均实质完整并彼此承接。
   - **引用真实性与元数据一致核验**：从正文与结构化矩阵中提取 `[@key]`、`[1]`、`(Author et al., Year)`、`Author (Year)` 及中文引用，硬拦截文献库外编造引用（`fabricated_citation`）与年份/作者错配（`citation_metadata_mismatch`）。
   - **本文贡献逐字回链核验**：校验每条贡献的 `evidence_anchors` 必须指向 `SELF-*` 层（拦截拿 `LIT-*` 冒充本文贡献的 `contribution_wrong_layer`），对其 `verbatim_quote` 做归一化逐字子串核验（`contribution_anchor_mismatch`），并校验贡献中的定量数值真实存在于本文底稿（`contribution_number_ungrounded`）。
   - **路线分组比较与去套话核验**：强制多文献场景具备 ≥2 个技术路线分组与 ≥2 个比较维度，显式输出技术路线比较矩阵；硬拦截按年份逐篇堆砌（`chronological_paper_dump`）及中英文空转套话（`generic_filler_cliche`）；强制研究空白绑定真实 `supporting_citations` 与本文填补机制（`gap_ungrounded` / `gap_unaddressed`），显式标注 `[Author Judgment]`。
   - **诚实降级与动态契约封装**：`--mode draft` 支持早落盘并输出紧凑 `actionable_fixes`；`--mode final` 在存在 `blocker` 时安全将 `completed` 降级为 `partial` 并以 exit code 2 强制收敛，同时对缺失材料的诚实 `partial`/`refused` 申报放行（但仍严禁夹带造假引用）。最终原子写出 `/app/output/introduction_and_related_work.md`、`evidence_and_grouping_matrix.json` 与动态对齐契约的 `result.json`。

---

## 三、好效果（机制对照与本地自测实测结果）

> 平台固定 3 案例的正式评测与对照分数由赛事平台统一运行生成，本说明不预设或编造任何平台分数，仅汇报本地可复现机制对照与 `scripts/self_test.py` 实测结果。

### 与基础 Agent 的机制对照

| 风险维度 | 无 Skill 基础 Agent 常见失效 | 加载 `intro-related-work-studio` 后的确定性保障 |
| --- | --- | --- |
| 背景立得住 | 易输出“近年来受到广泛关注”类空转开篇 | `generic_filler_cliche` 正则阻断中英文套话，强制直入问题与技术约束 |
| 相关工作分得清 | 易按年份逐篇摘抄，缺横向对比 | 强制 ≥2 分组与 ≥2 比较维度，生成比较矩阵并拦截 `chronological_paper_dump` |
| 研究空白说得实 | 空白与已引文献脱节，事实与推断混写 | 强制 `supporting_citations` 归因与 `how_our_work_addresses` 对应，显式标注 `author_judgment` |
| 贡献与引用对得上 | 易编造引用、篡改年份、夸大实验数值 | 文献库全量交叉核验 + `SELF-*` 逐字子串锚点与定量数值核验 + 跨层防冒充 |
| 异常与契约稳健性 | 缺材料时硬编或漏填动态契约字段 | `prep` 自动预警降级，`build` 动态映射 JSON Schema / 自定义 status 枚举并原子落盘 |

### 本地自动化回归与对抗自测实测（`scripts/self_test.py`）

通过独立临时目录（`tempfile.TemporaryDirectory`）对 `scripts/self_test.py` 执行 7 组端到端与对抗用例：

1. **正向完整链路（`1_positive_end_to_end`）**：示例输入完成 `prep -> read -> build(draft) -> build(final)`，双层索引准确识别 `SELF-01`（5 段落）与 `LIT-01`（4 文献），终稿 exit code 0，4/4 引用核验通过，3/3 本文贡献逐字锚点通过，动态契约必填字段 100% 齐备。
2. **对抗负例—编造引用与年份篡改（`2_adversarial_citations`）**：成功拦截 `[@phantom2024]`、`[99]`、`Ghost et al., 2025`（`fabricated_citation`）及 `Chen et al., 2025` 年份错误（`citation_metadata_mismatch`），exit code 2 且自动降级 `status` 至 `partial`。
3. **对抗负例—假贡献锚点与数值夸大（`3_adversarial_contributions`）**：成功拦截指向 `LIT-01` 的跨层冒充（`contribution_wrong_layer`）、篡改逐字引言（`contribution_anchor_mismatch`）与夸大数值 `99.9%`（`contribution_number_ungrounded`）。
4. **对抗负例—按年逐篇堆砌与空转套话（`4_adversarial_chrono_cliches`）**：成功拦截中英文套话（`generic_filler_cliche`）、纯年份流水账（`chronological_paper_dump`）及单维度分组（`missing_comparison_dimensions`）。
5. **对抗负例—缺失模块与无依据空白（`5_adversarial_sections_gaps`）**：成功拦截背景缺失（`missing_required_section`）与研究空白无引用/无对应填补（`gap_ungrounded`、`gap_unaddressed`）。
6. **异常降级与动态契约映射（`6_degradation_and_contract`）**：空目录/损坏二进制输入触发 `refused` 推荐；强行 `completed` 被拦截，诚实 `refused` 映射至契约枚举 `declined` 并放行（exit code 0），但拒收内夹带编造引用仍被拦截；嵌套 JSON Schema 与 `--extra-fields` 全部精准映射。
7. **提交包合规检查（`7_package_compliance`）**：全包纯 UTF-8 文本、零二进制、零 symlink、零密钥泄露、文件数与总大小远低于 Harbor 50 文件 / 2MB 上限。
