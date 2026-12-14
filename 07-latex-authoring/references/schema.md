# `draft.json` 结构规范、受控标签与异常降级规则

本文档定义 `scripts/studio.py` 的输入草稿格式、受控诊断根因枚举、输出状态机与异常降级约定。

## 1. `draft.json` 字段定义

```json
{
  "case_id": "string (可选，默认继承 case_brief.json)",
  "main_tex": "string (主 .tex 相对路径，例如 main.tex 或 src/paper.tex)",
  "summary": "string (本次写作/修复、编译轮次与遗留风险的精炼总结)",
  "edited_files": {
    "main.tex": "string (可选；填入后会原子写入 /app/work/project/<rel>)"
  },
  "change_records": [
    {
      "file": "main.tex",
      "line": 42,
      "category": "table_column_mismatch",
      "before": "原代码片段",
      "after": "修改后片段",
      "reason": "修复原因说明",
      "source_anchor": "原始材料位置，如 task.md:10 或 table_raw.csv:3"
    }
  ],
  "source_anchors": ["task.md:1-25", "refs.bib:1-40"],
  "uncertainties": ["材料缺失、冲突或因环境缺失未验证项"],
  "manual_checks": ["需作者二次确认的版式/模板/公式事项"],
  "compile_log_path": "string (可选；无本地 TeX 时指定已有 .log 触发全量解析)",
  "extra_fields": {}
}
```

## 2. 受控诊断根因分类 (`diagnostics[].category`)

| 根因类别 | 严重度 | 含义 |
|-|-|-|
| `missing_package_or_cls` | `error` | 缺少 `.sty`/`.cls` 类文件或宏包文件 |
| `missing_package` | `error` | 正文使用了需特定宏包的命令但导言区未加载 |
| `undefined_control_sequence` | `error` | 未定义的控制序列或命令拼写错误 |
| `math_mode_error` | `error` | 数学定界符失配、缺少 `$` 或下标/上标冲突 |
| `table_column_mismatch` | `error` | 表格列规格与行内 `&` / `\multicolumn` 跨列不匹配 |
| `env_mismatch` / `brace_mismatch` | `error` | `\begin`/`\end` 错配、漏闭合或花括号不平衡 |
| `missing_font` / `engine_mismatch` | `error` | 字体不可用，或中文/`fontspec` 源码缺少对应引擎配置 |
| `missing_asset` / `missing_template_required` | `error` | 子文件/图片/bib 断链，或缺失模板必填结构项 |
| `undefined_ref` / `duplicate_label` | `error`/`warning` | 交叉引用无对应 `\label` 或标签重复定义 |
| `undefined_citation` / `orphan_bib_entry` | `error`/`warning` | 正文 `\cite` 缺 `.bib` 条目或 `.bib` 条目未被引用 |
| `overfull_hbox` / `package_order_warning` / `rerun_needed` | `warning` | 水平溢出、宏包加载顺序风险或交叉引用尚未收敛 |

## 3. 状态机映射与异常降级规则

| 内部状态 (`internal_status`) | 触发条件 | 动态枚举常见映射 |
|-|-|-|
| `completed` | `mode=final`、零阻断错误、且（未请求编译时静态与日志全通过，或 `--compile` 下真实编译成功且收敛） | `completed` / `ok` / `success` / `pass` |
| `partial` | `mode=draft`；或 `mode=final` 但存在阻断错误、编译未收敛、或 `--compile` 时无 TeX 工具链 (`tex_toolchain_unavailable`) | `partial` / `partial_result` / `incomplete` |
| `refused` | `/input` 为空目录、缺少任何工程材料或 `case.json` JSON 损坏无法解析 | `refused` / `aborted` / `invalid_input` |

- **严禁伪造**：`--compile` 遇到无 TeX 发行版时，`compilation.executed=false` 且 `degraded_reason="tex_toolchain_unavailable"`，自动阻断 `completed` 并完整保留静态检查、`.log` 解析结果与可继续编辑的源码。
- **动态合同补齐**：`studio.py` 自动从 `case.json` 读取 `required_fields`、`fields` 及 JSON Schema `properties`/`required`，自动将主源码、诊断、diff、复现清单等映射至合同字段，并支持 `--extra-fields` 精确补充。
