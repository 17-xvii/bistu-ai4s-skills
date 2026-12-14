# 作品提交说明：LaTeX 写作与编译 (`07-latex-authoring`)

## 好任务

科研人员在期刊投稿、学位论文排版与返修阶段，高频面对“改一处公式/表格/宏包就引发连锁编译失败”的痛点：
1. **报错级联难定位**：默认编译常在第一处报错中断，或日志中文件栈嵌套复杂，人工逐轮排错成本极高。
2. **源码与版式脱节**：表格列数超限、`\begin`/`\end` 错配、`hyperref` 宏包加载顺序冲突、中文字体/引擎不匹配、未解析 `\ref`/`\cite` 与宽表 `Overfull \hbox` 往往导致 PDF 出现 `??` 问号或严重溢出，而粗暴 `\resizebox` 或仅交 PDF 无法支持后续编辑。
3. **跨环境不可复现**：缺失引擎版本、宏包列表与多遍编译轮次记录，导致审稿人或合作者无法重建同一份文档。

本 Skill 围绕赛题「编译得通、改得对、交得可用、复现得了」四大核心目标，打造面向 Harbor 执行契约（64 requests / 900s / 16384 tokens）的确定性 LaTeX 写作、诊断与可重复构建工作流。

## 好作品

### 核心架构与调用方式

本 Skill 仅依赖 Python 3.9+ 标准库，并在运行时优雅探测系统预装的 TeX/PDF/字体工具链（`xelatex`、`pdflatex`、`lualatex`、`latexmk`、`bibtex`、`biber`、`kpsewhich`、`pdftoppm`、`pdfinfo`、`fc-list`），工具缺失时诚实降级、绝不伪造编译成功。

核心执行仅需两条主命令（详见 `SKILL.md`）：
1. **工程体检 (`prep`)**：`python3 "$SKILL_DIR/scripts/studio.py" prep --input-dir /input --work-dir /app/work`
   - 递归扫描 `.tex`/`.bib`/`.cls`/`.sty`/图片与历史 `.log`，识别主文件（`\documentclass`）与 `\input`/`\include`/`\subfile` 依赖树；
   - 自动抽取宏包清单、模板必填项、`\label`–`\ref`/`\eqref` 映射与 `\cite`–`.bib` 映射，执行环境栈/花括号/数学定界符/表格列数（兼容 `\multicolumn` 跨列与 `*{N}{spec}` 展开）/宏包顺序静态预检；
   - 动态解析 `case.json` 中的 `output_contract`（支持 `required_fields`、`fields`、JSON Schema 与自定义 `status` 枚举），生成紧凑 `ingest_brief.md`、`case_brief.json`、`work_index.json`、`draft.template.json`，并保留只读 `orig_project/` 快照。
   - 配套 `read` 子命令支持长 `.tex`/`.bib`/`.log` 分页阅读与正则检索，避免上下文截断。
2. **核验、多遍编译与落盘 (`build`)**：`python3 "$SKILL_DIR/scripts/studio.py" build --work-dir /app/work --out-dir /app/output --draft /app/work/draft.json --mode draft|final [--compile]`
   - **全量 `.log` 根因解析器**：强制 `-interaction=nonstopmode -file-line-error` 并维护日志括号文件栈，一次性捕获全量错误与警告（缺宏包/类文件、未定义控制序列、数学模式错误、表格列数超限、环境错配、缺字体、未解析 `\ref`/`\cite`、`Overfull \hbox`），绝不停在第一条报错；
   - **多遍收敛闭环**：自动按 `engine -> bibtex/biber -> engine -> engine` 执行多轮编译，监控 `.aux`/`.toc`/`.bbl` 哈希与 `Rerun` 警告直至收敛；成功后调用 `pdfinfo` 与 `pdftoppm` 输出前 5 页 150 DPI PNG 预览；
   - **可编辑与可复现交付**：输出 `/app/output/latex_project/` 完整可编辑源码、逐文件 unified diff、`build_report.md`、`repro_manifest.json` 以及动态对齐合同并原子写入的 `/app/output/result.json`。

### 适用条件与边界

- **适用**：LaTeX 报错诊断修复、公式/三线表/宽表/引用与 `.bib` 校对、期刊/会议/学位论文模板适配及可重复编译构建。
- **边界与降级**：空输入或损坏 `case.json` 自动降级 `refused`；无 TeX 发行版或缺失私有 `.cls`/字体时，`final` 模式自动阻断伪 `completed`，诚实降级为 `partial` 并记录 `degraded_reason` 与可执行修复清单 `actionable_fixes`。

## 好效果

### 与基础 Agent 的机制对照（客观设计分析）

| 考察环节 | 无 Skill 基础 Agent 常见失误 | 本 Skill (`07-latex-authoring`) 确定性保障 |
|-|-|-|
| 错误定位 | 仅看编译首条报错反复试错，消耗大量请求 | 单次 `nonstopmode` + 文件栈日志解析，全量归因并排序输出 `actionable_fixes` |
| 表格与引用校验 | 靠肉眼数 `&` 列数和 `\label`/`\cite`，易遗漏隐蔽错配 | 静态语法器精确解析列规格与 `\multicolumn` 跨列，全工程核对未定义引用与孤立 `.bib` |
| 多遍编译收敛 | 只编 1 轮导致 PDF 残留 `??` 或旧页码 | 自动编排 `engine -> bibtex/biber -> engine` 并校验 `.aux` 哈希收敛，附 PNG 视觉预览 |
| 交付与复现 | 漏填动态合同字段、丢失原始改动记录或伪造编译成功 | 原子写入动态对齐 `result.json`、保留源码 diff 与 `repro_manifest.json`，无工具链诚实降级 |

### 本地自动化实测验证结果（非平台正式测评分数）

> 注：平台 3 个固定正式案例的盲测与对照结果由评测平台独立运行并记录，本文档不编造任何平台基准分，以下均为本仓库 `scripts/self_test.py` 在隔离临时目录中的本地实测结果。

执行 `python scripts/self_test.py` 共运行 **9 组端到端与对抗性测试用例**，实测覆盖：
1. 最小示例 `prep -> read -> build --mode draft -> build --mode final` 全链路正向通过；
2. 隔离模拟多遍 TeX/BibTeX/pdfinfo/pdftoppm 子进程编译：验证 4 轮收敛（`pass_1 -> bibtex -> pass_2 -> pass_3`）、`.aux` 哈希稳定与 `previews/page-1.png` 自动输出；
3. 负例 A：单份复合 `.log` 内 7 类级联错误与警告 100% 全部定位（不停在首错）并阻断伪 `completed`；
4. 负例 B：环境错配、表格 4 列溢出（且合法 `\multicolumn` 不误报）、重复 `\label`、未定义 `\ref`/`\cite`、孤立 `.bib` 与断链 `\input` 全量拦截；
5. 负例 C：模板必填项缺失、`hyperref` 加载顺序冲突、缺 `graphicx`/断链图片、中文稿件缺 `xeCJK`/`ctex` 全部拦截；
6. 负例 D：清空 TeX `PATH` 强制 `--compile`，验证诚实降级 `partial` + `tex_toolchain_unavailable`，绝不伪造成功；
7. 空目录与损坏 `case.json` 安全降级 `refused`；
8. 动态 JSON Schema `output_contract` + 自定义状态枚举 (`ok`/`partial_result`/`aborted`) + `--extra-fields` 100% 精准映射；
9. 提交包合规审计（全 UTF-8 纯文本、无二进制/symlink/凭据、文件数与体积合规、`SKILL.md` 与 `schema.md` 规范达标）。
