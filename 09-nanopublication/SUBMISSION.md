# 作品提交说明：微型出版物（Nanopublication）（`09-nanopublication`）

## 好任务

在基于科研文献构建可机读科学声明（Nanopublication）的日常科研场景中，研究者和智能体常面临四类高发痛点：
1. **断言粒度失控**：将整段摘要或复合从句直接塞进单条结论，导致无法独立判定真假，且丢失实验剂量、样本量、统计显著性等成立条件。
2. **证据悬空与引文改写**：将模型的归纳改写句冒充原文引文，甚至填错段落 ID，无法回溯至逐字原文片段与精确字符区间。
3. **证据等级混同与捏造元数据**：将论文讨论部分的推测性假设（`speculate`/`may suggest`）标为直接实验证据，或在非 PDF 文本上编造页码、补充原文未提及的 DOI 或年份。
4. **语义网四图格式不严谨**：缺少标准 `Head`、`Assertion`、`Provenance`、`Pubinfo` 四个命名图及其内容哈希 URI 绑定，难以同时兼顾人类可读审查与 JSON-LD / RDF TriG 机读复用。

本 Skill 面向赛题「拆得细、对得上、追得回、读得懂」的核心目标，并针对 Harbor 评测沙箱契约（64 requests / 900s / 16384 tokens）设计为极速、低请求消耗的确定性两步闭环工作流。

## 好作品

### 核心架构与两步闭环

本 Skill 完全基于 Python 3.9+ 标准库实现，零外部重型依赖，支持 Markdown、TXT、JATS XML、JSON、TeX 及可选 PDF 降级解析。核心执行仅需两条主命令（详见 `SKILL.md`）：

1. **材料摄入与索引构建 (`prep`)**：`python3 "$SKILL_DIR/scripts/studio.py" prep --input-dir /input --work-dir /app/work`
   - 隔离提取原文来源元数据（DOI/标题/作者/年份/版本/许可）与全局段落索引（`source_id`、`paragraph_id`、`section`、`text`），显式标记 `has_pdf_page_numbers` 与缺失模态，并动态解析 `case.json` 中的 `output_contract`（支持 `required_fields`、JSON Schema 与自定义 `status` 枚举）；
   - 生成紧凑 `/app/work/ingest_brief.md`、`work_index.json` 与可编辑骨架 `/app/work/draft.template.json`，配套 `read` 子命令支持长文按段分页与关键词检索。
2. **确定性核验与四图序列化 (`build`)**：`python3 "$SKILL_DIR/scripts/studio.py" build --work-dir /app/work --out-dir /app/output --draft /app/work/draft.json --mode draft|final`
   - **原子断言粒度守卫**：强制校验单条断言可独立判真假，硬拦截整段摘要塞入（`ASSERTION_PARAGRAPH_DUMP`）与超宽复合主张（`ASSERTION_TOO_BROAD`），并映射至 `references/predicate_vocab.json` 定义的 22 个 RO/SIO/IAO 受控谓词；
   - **逐字最小充分证据核验**：支持科学 Unicode 规范化（如 `−` vs `-`、`µ` vs `μ`）自动校验 `quote` 在指定 `paragraph_id` 中逐字成立并回填精确 `char_span`；若错填段落号则全库反查并给出精确修正段落提示（`EVIDENCE_PARAGRAPH_MISMATCH`）；无真实 PDF 页码时硬拦截假页码（`FABRICATED_PAGE_NUMBER`）；
   - **证据分级与冲突透明**：严格区分 `direct_evidence`、`indirect_inference`、`conflicting_evidence`、`unsupported`，阻断把推测性语句标为直接证据（`OVERCONFIDENT_DIRECT_EVIDENCE`），检测重复断言合并与同主体反义冲突保留，并拦截原文未出现的虚假元数据（`METADATA_UNVERIFIED`）；
   - **标准四图输出与动态合同映射**：同步输出包含确定性内容哈希 URI 的 `nanopubs.jsonld`（JSON-LD）、通过大括号/引号/前缀平衡自检的标准 RDF TriG 文件 `nanopubs.trig`、人类可核查报告 `nanopubs_report.md` 及动态映射全部必填字段后原子落盘的 `/app/output/result.json`。

### 适用边界与异常降级

- **适用**：单篇或多篇科研论文的关键科学发现拆解、逐字证据溯源、直接/间接证据分级与标准 Nanopublication（JSON-LD / RDF TriG）交付。
- **边界与诚实降级**：空目录、损坏 XML/JSON 或全扫描无文本层 PDF 时，自动诚实输出 `refused` 状态、`limitations` 与具体 `human_takeover_points`；仅在图表中出现而无正文表格数据时禁止猜数，显式标记 `figure_or_table_ref` 与人工核查点。

## 好效果

### 与基础 Agent 的机制对照（客观设计分析）

| 核验维度 | 无 Skill 基础 Agent 常见风险 | 本 Skill (`09-nanopublication`) 确定性保障 |
|---|---|---|
| 断言粒度 | 常把整段摘要塞入单条结论或丢失条件 | `ASSERTION_TOO_BROAD` / `ASSERTION_PARAGRAPH_DUMP` 硬门禁 + 受控谓词词表 |
| 证据回溯 | LLM 改写句充当原文引文、段号张冠李戴 | 逐字子串 + 科学 Unicode 规范化校验、`char_span` 自动回填与跨段反查 |
| 诚信边界 | 推测当定论、无 PDF 编造页码或虚构 DOI | `OVERCONFIDENT_DIRECT_EVIDENCE`、`FABRICATED_PAGE_NUMBER`、`METADATA_UNVERIFIED` 三重阻断 |
| 语义网交付 | 四图结构缺失或 TriG 语法损坏 | 同源生成 `nanopubs.jsonld` + `nanopubs.trig`（含语法平衡自检）+ 幂等内容哈希 URI |

### 本地自动化实测验证结果（非平台正式测评分数）

> 注：平台 3 个固定正式案例的盲测与对照分数由评测平台独立计算，本文档不编造任何平台基准分；以下均为本目录 `scripts/self_test.py` 在隔离临时目录中的本地实测结果。

运行 `python scripts/self_test.py` 共 **5 组端到端与对抗测试全部通过（EXIT 0）**：
1. **正向端到端与幂等性验证 (`1_positive_minimal_example`)**：`prep -> read -> build draft -> build final` 全流程通过，4 条示例断言生成 16 个完整命名图（`#Head`/`#assertion`/`#provenance`/`#pubinfo`），双次构建 `np_uri` 100% 幂等且 `char_span` 逐字符对齐原文；
2. **JATS XML + 科学 Unicode + 页码回填 (`2_jats_xml_unicode_pages`)**：成功解析真实 JATS XML 来源 DOI（`doi:10.1234/biotest.2024.77`）、ASCII/Unicode 科学符号规范化匹配并自动回填有效页码；
3. **12 项对抗性负例门禁全拦截 (`3_adversarial_guardrails`)**：一次性精准触发并阻断 `ASSERTION_TOO_BROAD`、`FABRICATED_PAGE_NUMBER`、`EVIDENCE_PARAGRAPH_MISMATCH`（且反查定位 `S1:P001`）、`EVIDENCE_QUOTE_NOT_FOUND`、`INVALID_PREDICATE`、`OVERCONFIDENT_DIRECT_EVIDENCE`、`METADATA_UNVERIFIED`、`DUPLICATE_ASSERTION`、`POTENTIAL_CLAIM_CONFLICT`、`INFERENCE_CONFIDENCE_TOO_HIGH`、`MISSING_INFERENCE_RATIONALE` 等错误码；
4. **异常降级与动态合同映射 (`4_degradation_and_dynamic_contract`)**：空输入/残缺 XML 诚实返回 `refused` 与 `human_takeover_points`；自定义 JSON Schema 合同与 `--extra-fields` 精确映射 `status='success'`；
5. **提交包合规检查 (`5_submission_package_hygiene`)**：验证全包纯 UTF-8 文本、无二进制/symlink/凭据泄漏、文件数与体积均在限额内，且 `SKILL.md`、`schema.md`、`GITHUB_URL.txt` 与 `SUBMISSION.md` 规范齐全。
