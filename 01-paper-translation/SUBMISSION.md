# 作品说明 · 阅读03｜文献翻译（`paper-translation`）

## 一、好任务：解决什么真实问题，为什么值得做

科研人员在精读外文文献、复用实验结论或编写综述时，最怕的不是译文“不够华丽”，而是**看起来通顺却暗藏致命事实偏移**。基础 Agent 在直接翻译长篇科研论文时普遍暴露四类高频失效：

1. **术语漂移**：同一核心术语（如 `band gap`）在标题译作“带隙”，到图注或结论漂移成“能隙”“禁带宽度”，即使在提示词中口头要求统一也难以跨长上下文稳定执行。
2. **长文漏段与错位**：面对跨页、跨栏、含图注/表注/公式块的多章节文献，基础 Agent 容易漏译图注表头、重复译段或擅自概括为大意，导致译文无法与原文逐段对齐复核。
3. **关键数值、公式、编号与逻辑关系失真**：小数位错位（如 `0.042 eV` 误作 `0.42 eV`）、单位丢失、LaTeX 公式被改写、`Fig. 1`/`Eq. (1)`/`[1, 2]`/`(Author, 2023)` 编号漏掉或错号，以及将原文否定/限定关系（如 `did not significantly improve`、`only under ambient pressure`）误译为肯定或过度断言。
4. **不可核验且含混敷衍**：译文缺乏原文段落与句界锚点、不说明译法依据，遇到歧义或扫描件残缺时含混带过甚至补造内容。

围绕赛题核心关切——**术语稳、段落全、关系准、可核验**——本 Skill 将“模型语义翻译能力”与“纯标准库确定性核验引擎”解耦协作，把原本依赖人工逐字逐段肉眼校对的高风险环节变成可自动阻断、可定位修复、可复用的工程闭环。

## 二、好作品：核心架构、使用方式与适用边界

### 核心组成（纯 UTF-8 文本，零外部强制依赖）

- `SKILL.md`：精简指令规范、6 条硬红线、900s 四阶段节奏表（适配 64 requests / 16384 tokens 预算）与仅 2 条主命令。
- `scripts/studio.py`：纯 Python 3.9+ 标准库实现的确定性预处理、分页阅读与质量核验引擎（遇到 `.pdf` 时优雅探测预装 `pymupdf`/`pdfplumber`/`pypdf`/`pdftotext`，缺失或遇无文字层扫描件时诚实记录警告并降级，绝不编造）。
- `references/schema.md`：`draft.json` 结构规范、受控状态标签与异常降级规则。
- `examples/minimal_example/`：明确标注 `[ILLUSTRATIVE EXAMPLE ONLY]` 的合成最小输入与示意草稿，演示完整端到端接口。
- `scripts/self_test.py`：独立临时目录自动化验证脚本。

### 两条主命令闭环

1. **结构化预处理（`prep`）**：
   `python3 "$SKILL_DIR/scripts/studio.py" prep --input-dir /input --work-dir /app/work`
   - 解析 `/input/case.json`、`task.md` 及实际文献（支持 JSON/MD/TXT/XML/TEX/HTML/可选 PDF 优雅降级），输出带精确 `paragraph_id`、章节、页码、句界与跨页衔接提示的 `work_index.json`。
   - 自动抽取每段的保护清单（数字与单位、LaTeX 公式、图表/公式编号、数字与作者-年份引用、否定/限定/缓和/转折线索）与高频/缩写候选术语表，并生成预填段号与骨架的 `draft.template.json`。
   - 长文可配合 `studio.py read --start 0 --limit 15` 分页阅读并自动携带前段末句上下文。
2. **确定性核验与原子交付（`build`）**：
   `python3 "$SKILL_DIR/scripts/studio.py" build --work-dir /app/work --out-dir /app/output --draft /app/work/draft.json --mode draft|final`
   - 阶段 2 先执行 `--mode draft` 尽早保存诚实可复核产物并获取紧凑 `actionable_fixes` 清单；逐项精修后执行 `--mode final` 过门禁。
   - 原子写入 `/app/output/result.json`（自动对齐任意 `output_contract` 必填字段与 `status` 枚举）、`bilingual_translation.md`、`glossary.json` 与 `qa_report.json`。

### 适用条件与异常处理

- **适用**：任意学科科研论文、摘要、多章节手稿、图注/表注及指定段落区间的忠实双语翻译与质量核验（支持英译中/中译英自动检测）。
- **异常降级**：遇到空输入、损坏 JSON、无文字层 PDF 扫描件或纯图片公式时，拒绝编造，诚实返回 `refused` 或 `partial`，并在 `limits` 与 `uncertainties` 中写明缺失原因及人工接管位置。

## 三、好效果：机制对照与本地实测验证

> 说明：平台正式案例成绩与基础 Agent/白板对比由评审平台在统一固定案例上运行产生，本文件**不编造任何平台基准分**，以下仅报告本 Skill 的确定性机制对照与本地 `scripts/self_test.py` 实测结果。

### 与无确定性核验的基础翻译流程的机制对照

| 质量维度 | 基础纯提示翻译常见风险 | 本 Skill（`studio.py`）确定性保障机制 |
|---|---|---|
| 术语稳 | 提示词约束易在长文/图注/结论漂移 | 预抽缩写与跨节高频词生成锁定表；`build` 跨节全篇扫描，漂移或冲突即 `blocking` 阻断并定位段号 |
| 段落全 | 易漏译图注/表头、重复段号或错位 | `prep` 固化稳定 `paragraph_id` 与骨架；`build` 精确校验漏段、重段、越界与顺序错位 |
| 关系准 | 数值错位、单位/公式/引用丢失、否定反转 | 逐段对比规范化数值+单位、LaTeX 公式、`Fig./Table/Eq.`、`[n]`/`(Author, Year)` 及强否定线索 |
| 可核验与降级 | 含混带过、留 `TODO` 或对坏输入强行编造 | 强制段级 `evidence_anchor` 与 `uncertainties` 登记；残留占位符阻断；空/坏/扫描件诚实降级 `refused`/`partial` |

### 本地自动化自测实测结果（`py scripts/self_test.py`）

1. **正向端到端闭环（`1_positive_pipeline`）**：在合成 9 段含标题/摘要/公式/图注/表注/结论示例上，`prep -> read -> build --mode draft -> build --mode final` 全链路退出码 `0`；段落完整率 `100%`、锁定术语一致率 `100%`、数值/公式/图表/引用守恒率 `100%`、否定核验通过率 `100%`，动态 `output_contract` 8 项必填字段全部映射到位。
2. **四类对抗性负例阻断（`2_adversarial_guardrails`）**：人为注入漏段+重段+错位、图注与结论跨节术语漂移、数值篡改+单位/公式/图表编号/文献引用丢失、否定命题反转+正文残留 `[?]` 等四组负例，`build --mode final` 全部以退出码 `2` 精准阻断、输出定位到段号的 `actionable_fixes`，同时原子写出诚实降级为 `partial` 的 `result.json`。
3. **异常降级与动态契约（`3_degradation_and_contract`）**：空输入配合自定义 `status` 枚举 `["ok","partial","rejected"]` 及 JSON Schema 自定义字段精确映射为 `rejected`；损坏 `case.json` 不崩溃并输出 `refused`；JATS XML 混入无文字层伪 PDF 与显式 `untranslatable` 图片公式段准确降级为 `partial` 并记录人工接管位。
4. **提交包合规（`4_submission_package_hygiene`）**：全包纯 UTF-8 文本、无二进制与 `__pycache__`、无 symlink、无凭据泄露，文件数与体积均远低于 Harbor 上限。
