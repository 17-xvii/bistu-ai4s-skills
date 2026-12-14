# 作品提交说明：科研 PDF 文档解析（`research-pdf-parsing`）

## 一、好任务：解决什么真实科研痛点，为何值得做

科研文献绝大多数以面向排版的双栏/多栏 PDF 形式分发，而非面向机器的结构化文档。基础 Agent 或常规纯文本提取工具在直接处理真实科研 PDF 时，普遍面临四类高频失效：

1. **串栏与错行**：忽略坐标的线性文本提取会将双栏左右内容逐行混拼，导致跨栏句子语义断裂，后续翻译、问答与知识抽取全部连锁出错。
2. **页眉页脚与正文混杂**：每页重复出现的期刊眉题、卷期号与页码混入正文段落，破坏句法连续性。
3. **表格与公式结构坍塌**：跨页续表被割裂为残缺片段、重复表头冗余、合并单元格归属丢失；数学公式中的希腊字母与上下标被丢失或误转为普通拉丁字母。
4. **不可复核与幻觉补全**：缺乏 `page` + `bbox` 位置锚点，审稿人或下游程序无法回到原文复核；遇到加密 PDF、无文字层扫描件、乱码字体（CID/PUA）或图片型表格时，基础 Agent 往往基于标题“脑补”缺失内容，带来严重科研失真风险。

本 Skill 聚焦「**提得全、排得对、拆得清、核得回**」四个核心标准，构建可被 Agent 确定性调用、带硬门禁校验与诚实降级机制的科研 PDF 结构化解析工作流。

## 二、好作品：核心架构、调用方式与适用边界

### 1. 目录与资源清单（纯 UTF-8 文本，零外部强依赖）

- `SKILL.md`：Agent 触发规则、6 条硬红线、900s 四阶段执行节奏表及主命令规范。
- `scripts/studio.py`：纯 Python 3.9+ 标准库实现全部确定性版面算法、门禁校验与原生 PDF 诊断；运行时按优先级优雅调用预装后端（`fitz` → `pdfplumber` → `pdftotext` → `pypdf` → 原生标准库解析器；扫描页自动探测 `tesseract` OCR），缺包时诚实降级不报错。
- `references/schema.md`：`draft.json` 校对补丁规范、区块/异常受控枚举与状态降级矩阵。
- `examples/minimal_example/`：明确标注 `[ILLUSTRATIVE EXAMPLE ONLY]` 的最小双栏示例输入与校对补丁（纯文本格式，不夹带二进制 PDF）。
- `scripts/self_test.py`：全自动隔离环境自测脚本。

### 2. 核心确定性解析与校验链路（两条主命令 + 辅助分页检索）

1. **`prep`（多后端提取与确定性版面重建）**：
   - **PDF 健康与扫描诊断**：检测文件头、`%PDF-`、`/Encrypt` 加密保护、损坏流；对无文字层扫描页自动探测 `tesseract` TSV OCR 并记录置信度，无 OCR 时诚实标注 `scan_no_text_layer` 占位块。
   - **重复页眉页脚剥离**：归一化页码签名并检测跨页顶部/底部高频重复项，剥离至 `headers_footers` 存档，同时识别印刷页码跳号/倒序（`page_number_anomaly`）。
   - **通栏 + 多栏递归 XY-Cut 排栏**：先分离页底脚注，再以跨栏通栏块切分水平带，在各带内检测垂直留白槽（vertical gutter），支持单栏/双栏/三栏按正确阅读顺序重建，仅标注跨栏续接线索而不粗暴合并独立段落。
   - **结构树与跨页续表合并**：推断正文中位字号，构建 `section_tree`（标题、作者、单位、摘要、多级编号章节、图表题注、公式编号、参考文献）；对跨页续表自动识别 `continued/续表` 或同列宽延续，去重重复表头、合并行列并保留各页 `bboxes`，同时排查疑似图片型表格与乱码字体（PUA/`\ufffd`/`(cid:NNN)`）。
   - 输出紧凑 `ingest_brief.md`、`case_brief.json`、`work_index.json` 与可编辑 `draft.template.json`。
2. **`read`（长文档分页检索）**：按 `--page`/`--section`/`--type`/`--search`/`--tables`/`--anomalies` 精准抽查高风险区域，节省 64 次调用与上下文 token 预算。
3. **`build --mode draft|final`（增量校对、六大硬门禁与原子交付）**：
   - 合并可选 `draft.json` 增量校对，运行六大确定性门禁校验：`INVALID_BBOX_OR_PAGE`（页码/坐标越界）、`UNGROUNDED_CONTENT`（禁止无来源加块或编造扫描页）、`HEADER_FOOTER_LEAK`（阻断页眉页脚回流正文）、`FORMULA_SYMBOL_DRIFT`（检测希腊字母/数学算符/公式编号/数值漂移）、`TABLE_INTEGRITY`（行列宽一致性）与 `HONEST_STATUS_GATE`（存在未解决异常时严禁虚报 `success`）。
   - 动态对齐 `case.json` 中 `output_contract` 的所有必填字段与 `status` 枚举，原子写入 `/app/output/result.json`、`parsed_document.md`、`structure.json`、`tables.json`。

### 3. 适用条件与局限

- **适用**：单栏/双栏/三栏科研论文、技术报告、含跨页表格与编号公式的文字型或可 OCR 扫描型 PDF。
- **诚实边界**：图表与公式按版面结构元素提取，不自动解释科学结论；对高度模糊手写体、无 OCR 工具的纯图片扫描件及未提供密码的加密 PDF，Skill 诚实输出 `partial`/`refused` 并标明可人工接管的页码与 `bbox`。

## 三、好效果：机制对照与本地自动化自测验证

> 注：平台正式评测成绩与三案例白板对比由评测平台统一运行生成，本说明不编造任何平台分数，仅报告实测机制差异与本地可复现自动化测试结果。

### 1. 与基础 Agent / 原始纯文本提取的机制对照

| 关键维度 | 基础 Agent / 原始线性提取 | 本 Skill（`research-pdf-parsing`） |
|---|---|---|
| 多栏阅读顺序 | 易按水平行扫描导致左右栏串行、错行 | 通栏带切分 + 垂直留白槽递归 XY-Cut 排栏 |
| 页眉页脚与脚注 | 混入正文段落、截断语义 | 跨页签名自动剥离存档 + `HEADER_FOOTER_LEAK` 门禁拦截 |
| 跨页表格 | 拆裂为多张残表、表头重复、缺失页码 | 跨页续表自动合并、重复表头去重、保留多页 `bboxes` 与 Markdown |
| 公式与符号保真 | 校对改写易丢失希腊字母/上下标/公式编号 | Span 基线上下标还原 + Symbol 映射 + `FORMULA_SYMBOL_DRIFT` 硬门禁 |
| 异常与溯源 | 无 `bbox` 锚点，缺页/乱码易凭空补造 | 逐块强制 `page+bbox` 锚点 + 加密/损坏/扫描/乱码自动诊断与 `HONEST_STATUS_GATE` |

### 2. 本地隔离自测结果（`scripts/self_test.py`）

在 `tempfile.TemporaryDirectory` 隔离环境中执行全套 5 组本地验证，结果全部通过（`5/5 PASS`，exit code `0`）：

1. **完整正向链路（双栏+跨页续表+公式+章节树+动态契约）**：`prep -> read -> build --mode draft -> build --mode final` 全绿；验证左栏全早于右栏、4 条页眉页脚 100% 剥离、1 条脚注独立分离、跨页表合并且重复表头去重、章节父子层级 `1 -> 1.1` 准确、公式 `(1)` 及 LaTeX 对照与 8 个契约必填字段全部通过。
2. **真实二进制 `%PDF-1.4` 多页双栏解析**：纯标准库动态生成真实多页双栏 PDF 并端到端解析，正确重建双栏阅读顺序、剥离重复页眉页脚并精准捕获印刷页码跳号（`Page 1 -> Page 3` -> `page_number_anomaly`）。
3. **对抗性负例门禁阻断**：实测注入页眉泄露（`HEADER_FOOTER_LEAK`）、逆序/越界坐标（`INVALID_BBOX_OR_PAGE`）、无来源新增块（`UNGROUNDED_CONTENT`）与公式符号篡改（`FORMULA_SYMBOL_DRIFT`），`--mode final` 全部精准阻断（exit code `2`）并输出 `actionable_fixes`。
4. **异常降级与动态枚举映射**：实测空输入（映射至自定义枚举 `failed`）、加密 PDF（`encrypted_pdf` -> `refused`）、损坏 PDF（`corrupted_pdf` -> `refused`）、混合乱码+图片表+无文字层扫描页文档（自动降级 `partial`，并阻断强行填造扫描页与虚报 `success` 的 `HONEST_STATUS_GATE`）。
5. **提交包合规检查**：确认目标目录全为合法 UTF-8 文本、无二进制文件、无 symlink、`SKILL.md` 行数与 YAML frontmatter 合法、无敏感凭据且远低于 50 文件 / 2MB 上限。
