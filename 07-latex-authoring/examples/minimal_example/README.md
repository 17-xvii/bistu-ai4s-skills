# 最小调用示例 (`[ILLUSTRATIVE EXAMPLE ONLY]`)

> **[ILLUSTRATIVE EXAMPLE ONLY]** 本目录仅为接口与完整执行流程的最小教学示例，**不是**平台正式测试案例，也不代表正式测评答案或评分结果。

## 目录结构

- `input/case.json`：示例任务配置与动态 `output_contract` 定义；
- `input/task.md`：示例修复要求；
- `input/main.tex` 与 `input/refs.bib`：含典型 LaTeX 缺陷的最小可复现稿件（缺 `booktabs` 宏包、表格多出一列、`equation` 环境闭合错配、未定义 `\eqref`）；
- `draft.example.json`：完成修复并记录改动锚点后的示例草稿 JSON。

## 快速运行命令

```bash
# 1. 工程体检（识别主文件、静态语法/表格/引用错误与可用 TeX 工具链）
python3 scripts/studio.py prep \
  --input-dir examples/minimal_example/input \
  --work-dir /tmp/latex_demo_work

# 2. 迭代早落盘（静态核验 + 可选真实编译）
python3 scripts/studio.py build \
  --work-dir /tmp/latex_demo_work \
  --out-dir /tmp/latex_demo_out \
  --draft examples/minimal_example/draft.example.json \
  --mode draft

# 3. 终验交付（若有 TeX 发行版可追加 --compile 执行多遍收敛与 PNG 预览渲染）
python3 scripts/studio.py build \
  --work-dir /tmp/latex_demo_work \
  --out-dir /tmp/latex_demo_out \
  --draft examples/minimal_example/draft.example.json \
  --mode final
```

## 预期产物

运行结束后 `/tmp/latex_demo_out/` 将原子生成：
- `result.json`（含 `case_id`、`status`、`diagnostics`、`file_diffs`、`reproducibility` 及全部合同字段）；
- `build_report.md`（结构化审阅报告）；
- `repro_manifest.json`（引擎版本、宏包列表与复现命令）；
- `latex_project/`（修复后可继续编辑的完整工程源码）及 `main.tex` 副本；
- 若传入 `--compile` 且环境安装 TeXLive/`pdftoppm`，额外产出 `main.pdf` 与 `previews/page-1.png`。
