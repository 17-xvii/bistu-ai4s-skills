---
name: latex-authoring
description: >
  End-to-end deterministic LaTeX authoring, multi-error log diagnosis, template adaptation,
  and reproducible multi-pass compilation workflow.
  Use when: fixing LaTeX compile errors or cascading log failures, adapting manuscripts
  to journal/conference/thesis templates, repairing math/table/citation/cross-ref issues,
  or building reproducible editable .tex + PDF deliverables under Harbor (/input -> /app/output).
  NOT for: pure plain-text prose translation/polishing without LaTeX source, OCR-only PDF
  extraction without .tex deliverables, or generating PowerPoint/Word-only office slides.
---

# LaTeX 写作与编译工作流 (`latex-authoring`)

本 Skill 聚焦「编译得通、改得对、交得可用、复现得了」四大核心目标，结合确定性静态预检、全量 `.log` 根因解析与多遍编译收敛，输出可继续编辑的 `.tex` 源码工程、可重复构建清单与原子 `result.json`。

## 1. 六条硬红线（违反即视为失格）

1. **事实与来源守恒**：一切公式符号、实验数值、图表标题与参考文献字段必须忠实于 `/input` 原始材料；缺失或冲突处写入 `uncertainties` 与 `manual_checks`，严禁编造数据、页码、DOI 或虚拟文献。
2. **全量根因诊断，绝不停在首错**：编译固定启用 `-interaction=nonstopmode -file-line-error`，由 `studio.py` 一次性解析整份 `.log` 提取全部错误与关键警告（精确到文件、行号与根因分类）。
3. **可继续编辑源码优先**：交付物必须保留结构清楚、可直接维护的 `/app/output/latex_project/` 完整工程与主文件副本，严禁用截图、单份 PDF 或残缺片段代替源码。
4. **严禁伪造编译状态**：遇到缺少 TeX 引擎、缺失模板 `.cls`/宏包或字体，必须诚实降级为 `partial` 或 `refused` 并记录 `degraded_reason`，严禁虚假标注 `completed` 或虚构 PDF。
5. **多遍收敛与可重复构建**：含交叉引用或 `.bib` 时必须跑完 `engine -> bibtex/biber -> engine -> engine` 多遍收敛，并在 `repro_manifest.json` 完整记录引擎版本、宏包依赖与复现命令。
6. **动态契约对齐与早落盘**：严格满足 `case.json` 声明的全部 `output_contract` 必填字段与状态枚举；先落盘 `--mode draft` 保底，再收敛升级为 `--mode final`，关键 JSON 全部原子写入。

## 2. 900s 四阶段执行节奏表（64 Requests 预算）

| 阶段 | 时间窗 | 请求预算 | 核心动作与里程碑产物 |
|-|-|-|-|
| Stage 1：探测与体检 | 0–120s | 2–5 次 | 探测 `$SKILL_DIR` 并执行 `prep`，阅读 `/app/work/ingest_brief.md` 与 `task.md`，掌握主文件、子文件依赖树、静态报错与沙箱工具链。 |
| Stage 2：最小修复与早落盘 | 120–420s | 8–20 次 | 按优先级修复导言区宏包、模板必填项、环境/公式/表格列数与引用映射，编写 `/app/work/draft.json` 并运行 `build --mode draft` 保底。 |
| Stage 3：多遍编译与版式复核 | 420–760s | 10–24 次 | 加 `--compile` 运行真实多遍收敛；逐轮消化全量 `.log` 诊断，清理未解析 `\ref`/`\cite` 与 `Overfull \hbox`，检查渲染出的 `previews/page*.png`。 |
| Stage 4：终验与原子交付 | 760–900s | 2–5 次 | 运行 `build --mode final --compile`，核验 `/app/output/result.json`、`build_report.md`、`repro_manifest.json` 与 `/app/output/latex_project/` 齐全准确。 |

## 3. 两条核心主命令（先自动探测 `$SKILL_DIR`）

在首个 Shell 步骤中一次探测 Skill 目录（同时兼容 Harbor `/skills/weekly-skill` 与本地调试路径）：

```bash
SKILL_DIR="${SKILL_DIR:-$(dirname "$(ls /skills/weekly-skill/scripts/studio.py ./scripts/studio.py 2>/dev/null | head -n 1)")/..}"
```

### 命令 1：工程体检与工作区初始化 (`prep`)

```bash
python3 "$SKILL_DIR/scripts/studio.py" prep \
  --input-dir /input \
  --work-dir /app/work
```

- **核心产出**：`/app/work/ingest_brief.md`（优先阅读）、`case_brief.json`、`work_index.json`、`draft.template.json`、`orig_project/`（原始只读快照）与 `project/`（可编辑工作副本）。
- **长文分页辅助**：对长 `.tex`/`.bib`/`.log` 使用 `read` 子命令按行分页或正则检索，避免上下文溢出：
  ```bash
  python3 "$SKILL_DIR/scripts/studio.py" read --work-dir /app/work --source main.tex --start 0 --limit 80
  python3 "$SKILL_DIR/scripts/studio.py" read --work-dir /app/work --search "\\\\cite|\\\\ref"
  ```

### 命令 2：确定性核验、多遍编译与原子落盘 (`build`)

```bash
python3 "$SKILL_DIR/scripts/studio.py" build \
  --work-dir /app/work \
  --out-dir /app/output \
  --draft /app/work/draft.json \
  --mode draft \
  --compile
```

- **模式与选项**：早落盘用 `--mode draft`，清零阻断项后改 `--mode final`；可选 `--engine auto|pdflatex|xelatex|lualatex`、`--max-passes 4`、`--extra-fields '<json_or_path>'` 与离线日志诊断 `--log-file <path>`。
- **源码同步**：可直接编辑 `/app/work/project/` 文件，或在 `draft.json` 的 `edited_files` 中提供覆盖文本；`build` 自动与 `orig_project` 对比产出逐文件 unified diff。
- **多遍收敛机制**：`--compile` 自动依据源码选择最优引擎，按 `engine -> bibtex/biber -> engine -> engine` 多轮构建，直至 `.aux`/`.toc`/`.bbl` 哈希稳定且 `.log` 零 `Rerun` 警告；成功生成 PDF 后若环境有 `pdftoppm` 与 `pdfinfo`，自动输出前 5 页 150 DPI 预览图至 `/app/output/previews/`。
- **核心输出产物**：
  - `/app/output/result.json`（原子写入，动态映射全部 `output_contract` 字段）
  - `/app/output/latex_project/` + 主 `.tex` 副本（可继续编辑与维护的源码工程）
  - `/app/output/build_report.md`（人类审阅报告：错误表、diff、复现命令、不确定性）
  - `/app/output/repro_manifest.json`（环境版本、宏包清单、编译轮次与预览路径）

## 4. 高频报错根因分类与修复决策表

| `studio.py` 根因类别 | 典型诱因 | 推荐确定性处置动作 |
|-|-|-|
| `missing_package_or_cls` / `missing_package` | 缺 `.sty`/`.cls`，或用 `\toprule`/`\eqref`/`\includegraphics` 未导包 | 先用 `kpsewhich` 核查发行版；补 `\usepackage{...}` 或在 `uncertainties` 标注缺类降级。 |
| `package_order_warning` | `hyperref` 早于 `amsmath`/`geometry`，或 `cleveref` 早于 `hyperref` | 调整导言区顺序：`geometry`/`amsmath`/`booktabs` -> `hyperref` -> `cleveref`。 |
| `env_mismatch` / `brace_mismatch` | `\begin{...}` 与 `\end{...}` 错配或花括号漏闭合 | 结合文件与行号补齐成对标签，严禁通过大段注释掩盖语法错误。 |
| `math_mode_error` | 未闭合 `$`/`\[`/`\(`，正文未转义 `_`/`^` | 统一多行公式到 `amsmath` 的 `align`/`split`，正文特殊字符转义 `\_`。 |
| `table_column_mismatch` | `tabular`/`tabularx` 列规格与 `&` / `\multicolumn` 跨列数不符 | 按列数重对齐表头与数据行，宽表用 `tabularx` 或 `p{...}`，忌粗暴 `\resizebox`。 |
| `undefined_ref` / `undefined_citation` | `\label` 拼写不一致、`.bib` 缺键或未跑 `bibtex`/`biber` | 核对标签与 `.bib` 键值（不编造文献），重跑多遍编译直至 `.aux` 收敛。 |
| `engine_mismatch` / `missing_font` | 中文稿件误用 `pdflatex` 或字体名系统不存在 | 切换 `xelatex` + `xeCJK`/`ctex`，并用 `fc-list` 核实可用字体后记录变更。 |
| `overfull_hbox` / `missing_template_required` | 宽表/长公式超出页宽，或漏 `\title`/`\author`/`\maketitle`/`abstract` | 调整折行/列宽并补齐目标模板必填字段，再复核渲染出的 `previews/page*.png`。 |

## 5. `draft.json` 最小填写约定与异常降级

```json
{
  "case_id": "<from case_brief.json>",
  "main_tex": "main.tex",
  "summary": "概括修复内容、编译轮次与收敛结论",
  "edited_files": { "main.tex": "...可选：也可直接修改 /app/work/project/main.tex..." },
  "change_records": [
    { "file": "main.tex", "line": 42, "category": "table_column_mismatch", "before": "...", "after": "...", "reason": "...", "source_anchor": "task.md:12" }
  ],
  "source_anchors": ["task.md:1-20", "refs.bib:1-15"],
  "uncertainties": [],
  "manual_checks": []
}
```

- **异常降级**：`/input` 为空或 `case.json` 损坏 -> `refused`；无 TeX 引擎（`tex_toolchain_unavailable`）、缺私有 `.cls`/字体或仍有阻断错误 -> `final` 模式自动阻断伪 `completed` 并降级为 `partial`。
- **完整规范与示例**：受控枚举与合同映射详见 `references/schema.md`；最小演示工程见 `examples/minimal_example/`（仅作接口示意，绝不冒充正式案例）。

## 6. 终验清单（交付前逐项核对）

1. `/app/output/result.json` 为合法 UTF-8 JSON，包含 `case_id` 与动态 `output_contract` 全部必填字段。
2. `/app/output/latex_project/` 保存完整可继续编辑源码，`file_diffs` 与 `change_records` 均可回溯原始材料。
3. `/app/output/build_report.md` 与 `/app/output/repro_manifest.json` 准确记录引擎版本、宏包与多遍复现命令。
4. 编译成功时已产出 `<stem>.pdf` 与 `previews/page*.png`，且无未解析 `??` 引用或严重版式溢出。
