# 最小调用示例（[ILLUSTRATIVE EXAMPLE ONLY]）

> **[ILLUSTRATIVE EXAMPLE ONLY]** 本目录所有输入与输出文件均为合成接口示例，仅用于演示 `research-pdf-parsing` Skill 的输入输出格式与完整调用链路，不代表平台正式评测案例或白板答案。
> 为严格遵守提交包「仅允许纯 UTF-8 文本、禁止提交 `.pdf` 二进制文件」规范，本示例以 `.layout.json` 展示版面输入；正式运行时 `studio.py prep` 会直接读取 `/input/*.pdf` 真实 PDF 文件。

## 包含文件

- `case.json`：示例任务元信息与自定义 `output_contract`（含必填字段与 `status` 枚举）。
- `task.md`：示例解析任务说明。
- `sample_paper.layout.json`：含通栏标题摘要、双栏正文、重复页眉页脚、跨页续表、含希腊字母公式、脚注与参考文献的最小版面数据。
- `draft_example.json`：演示增量校对公式 LaTeX 与补充 `extra_fields` 的补丁示例。
- `expected_result_snippet.json`：示意输出关键字段结构（仅作接口示意）。

## 运行方式

```bash
python3 ../../scripts/studio.py prep \
  --input-dir . \
  --work-dir /tmp/pdf_demo_work

python3 ../../scripts/studio.py build \
  --work-dir /tmp/pdf_demo_work \
  --out-dir /tmp/pdf_demo_out \
  --draft ./draft_example.json \
  --mode final
```
