# Schema 与异常降级规范（references/schema.md）

## 1. `draft.json` 校对补丁结构

`prep` 自动生成 `/app/work/draft.template.json`。Agent 仅需对确定性解析结果进行**增量校对**或补充任务定向字段，不可凭空新增无 `source_block_id` 锚点的正文。

```json
{
  "status_override": null,
  "summary": "简述解析覆盖范围、主要结构与发现的异常边界",
  "metadata_overrides": {
    "title": null,
    "authors": null,
    "affiliations": null,
    "abstract": null,
    "keywords": null
  },
  "block_edits": [
    {
      "block_id": "p1_b004",
      "text": "修正后的逐字文本（须保留原有希腊字母/数学符号/上下标）",
      "type": "paragraph",
      "section_id": "sec_1",
      "reason": "修复连字符断词或 OCR 单字误识"
    }
  ],
  "table_edits": [
    {
      "table_id": "tbl_1",
      "caption": "Table 1. ...",
      "headers": [["Method", "Acc (%)", "F1"]],
      "rows": [["Ours", "94.2", "93.8"]],
      "reason": "修正合并单元格归属"
    }
  ],
  "equation_edits": [
    {
      "equation_id": "eq_1",
      "latex": "\\alpha_i = \\beta^2 + 0.05",
      "equation_number": "(1)",
      "reason": "补充 LaTeX 对照表示（不改动原始提取文本）"
    }
  ],
  "extra_fields": {},
  "uncertainty_notes": [],
  "change_records": []
}
```

## 2. 受控标签枚举

- **区块类型 `block.type`**：`title`, `author`, `affiliation`, `abstract`, `keywords`, `section_heading`, `paragraph`, `figure_caption`, `table_caption`, `equation`, `footnote`, `reference`, `header`, `footer`, `unreadable`。
- **异常代码 `anomaly.code`**：
  - `missing_input_pdf`：输入目录缺少 PDF 或版面材料。
  - `encrypted_pdf`：PDF 存在 `/Encrypt` 加密保护且未提供密码。
  - `corrupted_pdf`：文件为空、无 `%PDF-` 文件头或结构损坏。
  - `scan_no_text_layer`：页面缺少可提取文字层（疑似扫描件），且未配置 OCR 或 OCR 输出为空。
  - `ocr_low_confidence`：页面经 OCR 识别但平均置信度偏低，建议人工复核。
  - `garbled_font_encoding`：检测到高比例 `\ufffd`、PUA 私用区字符或 `(cid:NNN)` 字体映射缺失。
  - `image_table_or_equation_suspected`：存在表/公式题注但邻近仅有图像区块、无结构化文本或表格。
  - `page_number_anomaly`：页眉页脚检测到的印刷页码存在跳号、重复或倒序。
  - `backend_fallback`：缺少坐标级解析库，退化为纯文本提取（须写明 `bbox_unavailable_reason`）。

## 3. 状态判定与降级矩阵

| 运行情形 | 推荐 `status`（自动对齐 `output_contract` 枚举） | 硬门禁要求 |
|---|---|---|
| 全部页面提取完整、无阻断级异常 | `success`（或 `completed`/`ok`） | 全部区块具合法 `page`+`bbox`，无页眉泄露与符号漂移 |
| 存在个别扫描页/乱码块/图片表/无 bbox 退化 | `partial`（禁止虚报 `success`） | `uncertainty` 与 `anomalies` 逐页列出受影响位置与人工接管点 |
| 无法确认任务目标或全部页不可读但输入结构存在 | `unverifiable` / `refused` | 如实输出诊断与 `anomalies`，严禁伪造文本 |
| 缺失 PDF、文件损坏或加密无法打开 | `refused`（或契约中 `failed`/`error`） | 写明错误原因、文件校验状态与人工接管步骤 |
