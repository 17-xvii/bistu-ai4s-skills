# 提交说明：写作02｜学术语言润色（`academic-polishing`）

- **赛题 ID**：`product-arena-02-7051d92d`（写作02｜学术语言润色）
- **Skill 名称**：`academic-polishing`
- **入口文件**：`SKILL.md`
- **运行环境依赖**：纯 Python 3.9+ 标准库（零第三方包依赖，离线即跑）

---

## 一、好任务：直击学术润色的四大高发失败场景

通用基础 Agent 直接润色学术稿件时，往往看似文采流畅，实则频繁制造科研审稿致命伤：
1. **悄悄改坏结论（没改坏）**：删去 `may`/`might`/`suggest`/`可能` 等限定词，把初步提示写成确凿证明（`proves`），把相关性（`associated with`）写成因果（`directly causes`），甚至顺手舍入有效数字、改动单位大小写或丢失引用编号与图表指向。
2. **整段重写导致不可复核（讲得清）**：交付一大段自由改写后的文字或泛泛写作建议，作者无法逐句核对改了什么、为何而改，把核对成本全部转嫁给人工。
3. **跨句术语漂移与缩写失序（说得像）**：同一概念在摘要与结果段混用多种写法或连字符，或先裸用缩写后展开定义，遇到输入术语表内部冲突时也未显式标注。
4. **边界与契约处理失稳（可靠体验）**：面对超长章节、LaTeX 公式混杂、目标文体不明或空稿/纯问答请求时，容易爆上下文、破坏公式或在缺材料时强行编造改稿。

本 Skill 将上述痛点收敛为可复核、可阻断、可自愈的工程任务：**分句级最小编辑 + 确定性不变量守恒审校 + 逐条可溯源修改日志**。

---

## 二、好作品：精炼双通道架构与确定性护栏

### 1. 精简紧凑的目录结构（10 个纯 UTF-8 文本文件）

- `SKILL.md`：包含触发边界（`Use when:` / `NOT for:`）、6 条硬红线、900s/64 requests 四阶段节奏表、`$SKILL_DIR` 自动探测、两条核心命令（`prep` 与 `build --mode draft|final`）、阻断错误码速修表与异常处置矩阵。
- `scripts/studio.py`：纯标准库确定性引擎，提供三个子命令：
  - `prep`：解析 `/input/case.json`、`task.md` 及实际材料（支持 JSON / Markdown / TXT / LaTeX / CSV 术语表），动态提取 `case_id`、`output_contract` 必填字段与 `status` 枚举；在保护公式/LaTeX/小数/缩写前提下分段落与分句编号（`p1-s1`）；扫描四类锁定不变量、限定词/因果/否定剖面、缩写首次出现情况与术语表冲突，生成 `ingest_brief.md` 与预填全句的 `draft.template.json`。
  - `read`：面向长文稿的分页、关键词与高风险句检索工具，保障在 16384 tokens/次预算下稳定逐段审校。
  - `build --mode draft|final`：执行六大确定性硬校验，原子写入 `/app/output/result.json`（动态映射全部 `output_contract` 字段）、`polished_manuscript.md`、`change_log.md` 与 `terminology_table.md`，并输出紧凑 `actionable_fixes` 形成改写—审校双通道闭环。
- `references/schema.md` & `references/style_rules.md`：跨学科可复用的 Draft Schema、12 类受控 `edit_type`、状态降级矩阵、五大文体语域速查与中式英语修正规则。
- `examples/minimal_example/`：明确标注 `[ILLUSTRATIVE EXAMPLE ONLY]` 的最小可运行示例输入与示例草稿（不冒充官方正式案例）。
- `scripts/self_test.py`：本地隔离自动化测试套件。

### 2. 相比基础 Agent 的关键机制增益

| 能力维度 | 基础 Agent（无 Skill 约束） | `academic-polishing` Skill 双通道机制 |
|---|---|---|
| 数据/公式/引用/图表保护 | 依赖模型注意力，易舍入数字、漏引用或改坏 `Fig.` 编号 | `prep` 层次掩码提取四类锁定不变量，`build` 做精确多重集比对，漂移即硬阻断（`NUM_UNIT_DRIFT` 等） |
| 限定词与逻辑极性守恒 | 润色追求流畅时常把 `may suggest` 升级为 `proves` 或把相关改因果 | 中英双语限定词梯度 + 相关/因果 + 否定奇偶性审计；精准拦截漂移，同时对合法 `tone` 去宣传化免误杀 |
| 最小编辑与可核验日志 | 易整段重写，修改理由常与实际改文脱节 | `difflib` Token 级最小编辑率审计（防 `OVER_REWRITE`）+ 静默改动拦截（`UNLOGGED_EDIT`）+ 原/改子串实证校验（`PHANTOM_EDIT`） |
| 术语与缩写全篇一致性 | 跨段易回退到旧变体，或先裸用缩写后展开 | 全篇禁用变体回扫（`TERMINOLOGY_INCONSISTENCY`）+ 术语表冲突检测 + 缩写首次出现顺序审计（`ABBR_USED_BEFORE_DEFINITION`） |
| 异常降级与契约适配 | 缺材料或硬错误未清零时仍易输出伪完成态 | 空稿/非润色诚实输出 `refused`，未清零错误诚实降级 `partial`，并动态适配任意 `output_contract` 必填字段与 `status` 枚举 |

---

## 三、好效果：本地自动化实测结果（不含虚构平台分）

> 声明：正式评测案例、白板与平台基准分由评测平台统一运行生成，本文档不编造任何平台分数，仅报告本仓库 `scripts/self_test.py` 的实际本地验证结果。

执行命令：

```bash
python3 scripts/self_test.py
```

本地 6 组隔离自动化测试全部通过（Exit Code `0`）：
1. **正向全链路（`prep -> read -> build draft -> build final`）**：在示例学术摘要/结果稿上精准切分 6 句并提取数值/单位、LaTeX 公式、数字及 `\cite` 引用、`Fig./Table` 指向与限定词剖面；`draft` 模式诚实产出 `partial`，`final` 模式达到 `0 errors`、`status: "completed"`，输出干净无 diff 污染的 `polished_manuscript.md`、完整 `change_log.md` 与 `terminology_table.md`。
2. **对抗负例 1（不变量漂移阻断）**：同时篡改数值精度、单位、公式、引用编号与图表编号，`build --mode final` 返回退出码 `2` 并降级为 `partial`，准确检出 `NUM_UNIT_DRIFT`、`FORMULA_LATEX_DRIFT`、`CITATION_DRIFT`、`CROSSREF_DRIFT`。
3. **对抗负例 2（限定词/因果/否定漂移阻断 + 合法去宣传化放行）**：准确阻断 `HEDGING_STRENGTHENED`、`CORRELATION_TO_CAUSATION`、`NEGATION_DRIFT`、`HEDGING_WEAKENED`，同时验证合规将 `revolutionary` 标为 `edit_type: "tone"` 降噪为 `substantial` 时 `0` 误报。
4. **对抗负例 3（最小编辑与术语/缩写护栏）**：准确拦截 `UNLOGGED_EDIT`、`PHANTOM_EDIT`、`OVER_REWRITE`、`TERMINOLOGY_INCONSISTENCY` 与 `ABBR_USED_BEFORE_DEFINITION`。
5. **异常降级与动态契约映射**：空底稿 + 自定义 JSON Schema 契约自动映射为 `status: "declined"` 并补齐全部必填字段；中英双语 + 术语表内部冲突 + `--extra-fields` 透传场景成功检出冲突并输出契约映射状态 `"ok"`。
6. **Harbor 提交包合规校验**：全部文件为纯 UTF-8 文本、无二进制、无 symlink、无 `__pycache__`、无敏感凭据，文件数与体积均远低于平台上限（50 文件 / 500KB 单文件 / 2MB 总量）。
